"""test_s_tables_guard.py: no password from a table gets any further (readers/tables_guard.py).

    scripts/run-tests.sh test_s_tables_guard

Every value here is invented. A failure names the place of a value that came through, never the value.
"""
from __future__ import annotations

import io
import os
import random
import re
import subprocess
import sys
import time
import tracemalloc
import unicodedata
import unittest
from unittest import mock

from _harness import require_temp_home, temp_tree
_T = temp_tree("ls-tables-")
require_temp_home("test_s_tables_guard")

from hayfind.readers import child, tables_guard as G  # noqa: E402

M = G.MARK
PW = ["Zebra-Kettle-41!", "moonlitTeapot77", "Q!uiet9Harbour", "plainwillow", "7 green lamps"]
OTP = ["otpauth://totp/x?%s=INVENTED%d" % ("secret", i) for i in range(5)]
NOTE = ["secretnote%d" % i for i in range(5)]

# The first line of each program's export. Chrome's, Firefox's and KeePassXC's from their source, Bitwarden's two from
# its help pages; Apple Passwords' and 1Password's from what people report, their makers name only the fields.
EXPORTS = {
    "chrome": "name,url,username,password,note",
    "firefox": "url,username,password,httpRealm,formActionOrigin,guid,timeCreated,timeLastUsed,timePasswordChanged",
    "apple": "Title,URL,Username,Password,Notes,OTPAuth",
    "1password": "Title,Url,Username,Password,OTPAuth,Favorite,Archived,Tags,Notes",
    "1password as its help names them": "Title,Website,Username,Password,One-time password,Favorite status,"
                                        "Archived status,Tags,Notes",
    "bitwarden": "folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp",
    "bitwarden, shared": "collections,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp",
    "keepassxc": "Group,Title,Username,Password,URL,Notes,TOTP,Icon,Last Modified,Created",
}
# A service, a user name and a password in each language
HEADS = {
    "en": ("Service", "User name", "Password"), "de": ("Dienst", "Benutzername", "Passwort"),
    "de, Kennwort": ("Dienst", "Benutzer", "Kennwort"), "th": ("\u0e1a\u0e23\u0e34\u0e01\u0e32\u0e23", "\u0e0a\u0e37\u0e48\u0e2d\u0e1c\u0e39\u0e49\u0e43\u0e0a\u0e49", "\u0e23\u0e2b\u0e31\u0e2a\u0e1c\u0e48\u0e32\u0e19"),
    "th, weak": ("\u0e1a\u0e23\u0e34\u0e01\u0e32\u0e23", "\u0e0a\u0e37\u0e48\u0e2d\u0e1c\u0e39\u0e49\u0e43\u0e0a\u0e49", "\u0e23\u0e2b\u0e31\u0e2a"), "hu": ("Szolgáltatás", "Felhasználónév", "Jelszó"),
    "es": ("Servicio", "Usuario", "Contraseña"), "es, weak": ("Servicio", "Usuario", "Clave"),
    "fr": ("Service", "Identifiant", "Mot de passe"), "fr, short": ("Service", "Nom d’utilisateur", "MDP"),
    "nb": ("Tjeneste", "Brukernavn", "Epostpassord"), "nn": ("Teneste", "Brukarnamn", "Hovudpassord"),
}


def rows(*cells):
    """Rows as a reader gives them, numbered from 1; None leaves a row out, as a reader does with an empty one."""
    return [(i, list(c)) for i, c in enumerate(cells, 1) if c is not None]


def cleaned(*cells, **kw):
    """One table's rows as they're kept, without their numbers; None when it's left out whole."""
    got = G.clean(kw.get("name", ""), [child.Table(kw.get("label", ""), rows(*cells))])[0]
    return None if got is None else [c for _no, c in got.rows]


class Case(unittest.TestCase):
    def same(self, got, want, what=""):
        """Compares two tables and names the first cell that differs, never what's in it."""
        if got == want:
            return
        where = "left out" if got is None else "%d rows, not %d" % (len(got), len(want)) if len(got) != len(want) else (
            "at %r" % (next((i, k) for i, (a, b) in enumerate(zip(got, want)) for k in range(max(len(a), len(b)))
                            if a[k:k + 1] != b[k:k + 1]),))
        self.fail("%s: differs, %s" % (what, where))


def came_through(values, text):
    return [i for i, v in enumerate(values) if v in text]


def value(head, i):
    k = head.lower().replace("-", "")
    return (OTP[i] if "otp" in k or "onetime" in k else PW[i] if k.endswith("password") else
            "user%d@example.com" % i if "username" in k else NOTE[i] if "note" in k else
            "https://site%d.example.com" % i if "ur" in k else "thing%d" % i)


def export(name, n=5):
    head = EXPORTS[name].split(",")
    return [head] + [[value(h, i) for h in head] for i in range(n)]


class TestExports(Case):
    def test_every_export_is_left_out_whole(self):
        for name in EXPORTS:
            for n in (1, 5):
                self.assertTrue(cleaned(*export(name, n)) is None, name)

    def test_with_a_title_line_or_nine_on_top(self):
        for name in EXPORTS:
            self.assertTrue(cleaned(["Accounts of the house"], *export(name)) is None, name)
            self.assertTrue(cleaned(["The house"], None, None, *export(name)) is None, name)
            self.assertTrue(cleaned(*([["a line"]] * 9 + export(name))) is None, name)

    def test_no_value_is_in_the_record(self):
        """The whole way a reader's cells take: nothing of the list is in the line, and the other sheets are."""
        for name in EXPORTS:
            parts = [child.Part("sheet", 1, "Garden", rows=rows(["Plant"], ["tellingfern"])),
                     child.Part("sheet", 2, "tellingname", rows=rows(["Of the house"], *export(name))),
                     child.Part("sheet", 3, "Safe", rows=rows(["Thing", "PIN"], ["tellingsafe", "4837"]))]
            out = io.BytesIO()
            child.write(out, child.Record("", parts), "list.xlsx")
            line = out.getvalue().decode("utf-8")
            self.assertEqual(came_through(PW + OTP + NOTE + ["tellingname", "4837"], line), [], name)
            self.assertEqual(came_through(["tellingfern", "tellingsafe", M], line), [0, 1, 2], name)
            self.assertEqual(child.read_record(out.getvalue()).left_out, 1)

    def test_a_table_on_a_slide(self):
        out = io.BytesIO()
        child.write(out, child.Record("", [child.Part("slide", 1, "Plan", lines=[
            "before", child.Table("", rows(*export("chrome"))), "after"])]), "plan.pptx")
        self.assertEqual(child.read_record(out.getvalue()).parts[0].lines, ("before", "after"))

    def test_every_language(self):
        for name, head in HEADS.items():
            for form in ("NFC", "NFD"):
                for change in (str, str.upper, lambda s: s.replace(" ", "_"), lambda s: "\ufeff%s:" % s):
                    h = [change(unicodedata.normalize(form, x)) for x in head]
                    self.assertTrue(cleaned(h, ["thing", "user", PW[3]]) is None, (name, form, h))

    def test_accents_lost_on_the_way(self):
        for user, word in (("Usuario", "Contrasena"), ("Usuario", "Contrase\ufffda"), ("Usuario", "Contrase?a"),
                           ("Felhasznalonev", "Jelszo"), ("Felhaszn?l?n?v", "Jelsz?"), ("Benutzer", "Passwoerter"),
                           ("Paaloggingsnavn", "Passord"), ("palogging", "Passord")):
            got = cleaned(["x", user, word], ["thing", "user", PW[3]])
            self.assertTrue(got is None or got[1][2] == M, word)

    def test_an_address_counts_as_a_user_name(self):
        for word in ("E-mail", "Website", "URL", "Address", "Account", "Adresse", "\u0e2d\u0e35\u0e40\u0e21\u0e25", "Webcím", "Correo electrónico"):
            self.assertTrue(cleaned(["Thing", word, "Password"], ["a", "b", PW[3]]) is None, word)

    def test_both_in_one_heading(self):
        for word in ("Login/Password", "User name and password", "Benutzername und Passwort", "\u0e0a\u0e37\u0e48\u0e2d\u0e1c\u0e39\u0e49\u0e43\u0e0a\u0e49\u0e41\u0e25\u0e30\u0e23\u0e2b\u0e31\u0e2a\u0e1c\u0e48\u0e32\u0e19",
                     "Usuario y contraseña", "Username (password)"):
            self.assertTrue(cleaned(["Thing", word], ["a", "ann " + PW[3]]) is None, word)

    def test_a_list_on_its_side_and_one_going_down(self):
        self.assertTrue(cleaned(["Router", "attic"], ["User", "admin"], ["Password", PW[3]]) is None)
        self.assertTrue(cleaned(["User"], ["admin"], None, ["Password"], [PW[3]]) is None)

    def test_a_title_or_a_name_that_says_passwords(self):
        table = [["Site", "User", "Word"], ["a", "b", PW[3]]]
        self.same(cleaned(*table), table)
        self.assertTrue(cleaned(["Passwords"], *table) is None)
        self.assertTrue(cleaned(*table, label="Passwörter") is None)
        self.assertTrue(cleaned(*table, name="My passwords 2026.csv") is None)
        self.same(cleaned(*table, name="Password policy.csv"), table)
        self.same(cleaned(["Site", "Code"], ["a", "x9"], name="passord.csv")[1], ["a", M])

    def test_a_second_table_further_down(self):
        garden = [["Plant", "Bed"]] + [["fern%d" % i, "north"] for i in range(30)]
        self.assertTrue(cleaned(*(garden + [None] + export("chrome"))) is None)
        got = cleaned(*(garden + [None, ["Thing", "PIN"], ["safe", "4837"], ["gate", "1192"]]))
        self.same(got[-3:], [["Thing", "PIN"], ["safe", M], ["gate", M]])
        self.same(got[:31], garden)
        got = cleaned(*(garden + export("chrome")))      # without a gap: the column goes, from there on
        self.assertEqual(came_through(PW, repr(got)), [])


class TestElsewhere(Case):
    def test_a_column(self):
        for word in ("PIN", "Password", "CVV", "CVC2", "OTP", "one-time code", "Security Code", "API key", "Door code",
                     "Security question", "PIN-Code", "SIM PIN", "PUK", "WLAN-Passwort", "WiFi password", "Türcode",
                     "Tuercode", "Kartenprüfnummer", "\u0e23\u0e2b\u0e31\u0e2a PIN", "\u0e23\u0e2b\u0e31\u0e2aPIN", "\u0e23\u0e2b\u0e31\u0e2a\u0e1b\u0e23\u0e30\u0e15\u0e39", "\u0e23\u0e2b\u0e31\u0e2a OTP", "PIN-kód",
                     "Kapukód", "Riasztó kód", "Código PIN", "Código de seguridad", "Clave wifi", "Code PIN",
                     "Code d’accès", "Digicode", "Cryptogramme", "Passwort (geändert 2024)", "Old password",
                     "Password 2", "userPassword", "userPwd", "cardPin", "Clave WPA2",
                     "Security codes", "API keys", "Códigos de acceso", "Codes d’accès",
                     "Biztonsági kódok", "Clés privées", "Pass-\nword", "PIN / PUK"):
            got = cleaned(["Thing", "Place", word], *[["safe%d" % i, "cellar", "48%d7" % i] for i in range(12)])
            self.same(got, [["Thing", "Place", word]] + [["safe%d" % i, "cellar", M] for i in range(12)], word)

    def test_the_norwegian_words(self):
        """The list a contributor gave with the spellings exports use."""
        for word in ("passord", "passordet", "hovedpassord", "masterpassord", "hovudpassord", "passordfrase", "passfrase",
                     "engangskode", "engangskoder", "engangspassord", "eingongskode", "eingongskodar", "eingongspassord",
                     "pinkode", "PIN-kode", "pukkode", "PUK-kode", "sikkerhetskode", "tryggleikskode", "tilgangskode",
                     "adgangskode", "gjenopprettingskode", "gjenopprettingsnøkkel", "reservekode", "backupkode",
                     "sikkerhetsspørsmål", "hemmelig spørsmål", "tryggleiksspørsmål", "API-nøkkel", "tilgangsnøkkel",
                     "krypteringsnøkkel", "privat nøkkel", "sikkerhetsnøkkel", "API-nykel", "nettverksnøkkel", "wifi-kode",
                     "klienthemmelighet", "nettverksnykel", "dørkode", "portkode", "alarmkode", "låsekode", "safekode",
                     "nøkkelbokskode", "wifi-passord", "epostpassord", "api_nokkel", "API noekkel", "doerkode",
                     "laasekode", "sikkerhetssporsmal", "api-nøkler"):
            self.same(cleaned(["Ting", word], ["skap", PW[3]])[1], ["skap", M], word)

    def test_weak_words_only_beside_another(self):
        for word in ("kode", "nøkkel", "nykel", "hemmelighet", "løyndom", "Code", "Key", "Schlüssel", "kód", "código", "clé"):
            table = [["Ting", word], ["skap", "x41"]]
            self.same(cleaned(*table), table, word)
            self.same(cleaned(["Bruker", word], ["skap", "x41"])[1], ["skap", M], word)
        self.same(cleaned(["Security question", "Svar"], ["Pet", "Rex"])[1], [M, M])
        table = [["Bruker", "Svar"], ["a", "ja"]]
        self.same(cleaned(*table), table)
        for word in ("Pass", "PW", "Clave"):
            got = cleaned(["E-mail", word], ["a", PW[3]])      # PW in capitals is a password's label of its own
            self.assertTrue(got is None if word == "PW" else got[1] == ["a", M], word)

    def test_a_value_beside_or_under_its_label(self):
        """The two sample tables: a form with a label above its value, and one with labels at the left."""
        got = cleaned(["Router", "tellingrouter"], ["Password", PW[0]], None, ["PIN"], ["739164"])
        self.same(got, [["Router", "tellingrouter"], ["Password", M], ["PIN"], [M]])
        got = cleaned(["Router", "attic"], ["PIN", "4837", "4838"], ["Place", "cellar"], ["Colour", "blue"])
        self.same(got, [["Router", "attic"], ["PIN", M, M], ["Place", "cellar"], ["Colour", "blue"]])
        got = cleaned(["Router", "attic", "Password", PW[3], "Colour", "blue"])
        self.same(got, [["Router", "attic", "Password", M, "Colour", "blue"]])
        self.same(cleaned(["Password", "", "", PW[3]]), [["Password", "", "", M]])

    def test_in_a_row_far_down(self):
        rest = [["fern%d" % i, "north", "x"] for i in range(20)]
        got = cleaned(*(rest + [["", "Password:", PW[3]], ["", PW[4], "y"]] + rest))
        self.same(got, rest + [["", "Password:", M], ["", M, "y"]] + rest)
        got = cleaned(*(rest + [["", "PIN", ""], None, ["", "739164", "y"]]))
        self.same(got[-1], ["", M, "y"])

    def test_two_that_could_be_the_header(self):
        got = cleaned(["Thing", "Password", "Place"], ["Password", "Thing", "Place"], [PW[0], PW[1], "attic"])
        self.same(got[2], [M, M, "attic"])

    def test_the_other_headings_stay_where_the_cells_settle_it(self):
        got = cleaned(["Thing", "PIN", "Place"], ["safe", "4837", "attic"])
        self.same(got, [["Thing", "PIN", "Place"], ["safe", M, "attic"]])
        got = cleaned(["Thing", "Password", "Place"], ["safe", PW[1], "attic"], ["gate", PW[2], "yard"])
        self.same(got, [["Thing", "Password", "Place"], ["safe", M, "attic"], ["gate", M, "yard"]])

    def test_in_doubt_more_goes(self):
        """Side by side in a row of labels and values: the value goes, though it could be a heading."""
        got = cleaned(["Router", "attic", "Password", PW[3]], ["Place", "cellar", "Colour", "blue"])
        self.same(got[0], ["Router", "attic", "Password", M])
        got = cleaned(["Password", PW[3]], ["Address 1", "a"], ["Address 2", "b"])
        self.assertTrue(got is None or got[0][1] == M)

    def test_a_password_that_looks_like_a_label(self):
        got = cleaned(["Thing", "Password"], ["safe", "Password1"], ["gate", "password!"], ["door", "Pass"])
        self.same([r[1] for r in got[1:]], [M, M, M])

    def test_a_title_over_a_table_with_its_own_label(self):
        got = cleaned(["PINs of the house"], ["Thing", "PIN"], ["safe", "4837"])
        self.same(got, [["PINs of the house"], ["Thing", "PIN"], ["safe", M]])

    def test_a_sheets_name(self):
        table = [["Thing"], ["safe"]]
        for label, kept in (("PIN 4837", "PIN " + M), ("Password: " + PW[3], "Password: " + M), ("WiFi password", None),
                            ("Passwords 2026", None), ("Passwords (2)", None), ("Order 4837", None), ("Bank 4837 PIN", "Bank %s PIN" % M),
                            ("Passwort zebra41", "Passwort " + M)):
            got = G.clean("", [child.Table(label, rows(*table))])[0]
            self.same(got.label, kept or label)
            self.same(got.rows, rows(*table))


class TestInOneCell(Case):
    """A password or a code in the same cell as its label."""

    def gone(self, *pairs, **kw):
        """Each text comes back with its secret as the mark, `%s` in its pattern; alone in a table of its own."""
        for pattern, value in pairs:
            text = pattern.replace("%s", value)
            self.same(cleaned(*(kw.get("over", []) + [[text]])), kw.get("over", []) + [[pattern.replace("%s", M)]])

    def test_behind_a_colon_or_an_equals_sign(self):
        self.gone(*[(p, v) for v in PW + ["a:b=c d", "one, two; three", "4837"] for p in (
            "Password: %s", "Password:%s", "Password = %s", "Password\uff1a%s", "Password\uff1d %s", "PIN: %s",
            "WLAN password (attic): %s", "For the router in the attic use this password: %s", "Password 2: %s")])

    def test_every_language(self):
        words = [h[2] for name, h in HEADS.items() if "weak" not in name]
        self.assertEqual(len(words), 10)
        self.gone(*[(w + ": %s", PW[3]) for w in words])
        self.gone(*[(w + " %s", PW[2]) for w in words])

    def test_without_a_sign_only_what_looks_like_a_value(self):
        self.gone(("PIN %s", "4837"), ("PIN code %s", "1987"), ("PIN (%s)", "4837"), ("PIN - %s", "4837"), ("PIN%s", "4837"),
                  ("PIN-%s", "4837"), ("PIN card %s, phone 55512", "4837"), ("My PIN is %s", "4837."),
                  ("Password %s", PW[2]), ("Password %s", "moon!lit"), ("the password for the gate is %s", PW[1]),
                  ("https://x.test/?user=a&password=%s", "abc123"))
        self.same(cleaned(["PUK 1234 5678"]), [["PUK %s %s" % (M, M)]])
        self.kept("Password moonlit", "the password list is in the old room 4711", "Order 48371 needs no PIN", "PIN 12",
                  "Password 2026", "PIN at the gate 12:30", "Password page https://x.test/a", "PIN since 12.03.2026", "PIN, room 4711", "No PIN. Room 4711")

    def kept(self, *texts):
        for text in texts:
            self.same(cleaned([text]), [[text]])

    def test_several_in_one_cell(self):
        for text, want in (
                ("User: ann Password: %s PIN: %s URL: x" % (PW[4], "4837"),
                 "User: ann Password: %s PIN: %s URL: x" % (M, M)),
                ("User: ann\nPassword: %s\nPlace: attic" % PW[4], "User: ann\nPassword: %s\nPlace: attic" % M),
                ("Password: %s\r\nPIN 4837\nattic" % PW[3], "Password: %s\r\nPIN %s\nattic" % (M, M)),
                ("Password: %s / User: ann" % PW[3], "Password: %s User: ann" % M),
                ("Password:\n%s\nattic" % PW[3], "Password:\n%s\nattic" % M),
                ("Password\n%s\nattic" % PW[3], "Password\n%s\nattic" % M),
                # A label with nothing behind it, and the next one
                ("Password:\nPlace: attic", "Password:\nPlace: attic"), ("PIN:\nUser:ann", "PIN:\nUser:ann"),
                # A label's word inside a value is a part of it
                ("Password: user:%s" % PW[3], "Password: %s" % M), ("Password: a=user:%s" % PW[3], "Password: %s" % M),
                ("Security question: pet Answer: %s" % PW[3], "Security question: %s Answer: %s" % (M, M))):
            self.same(cleaned([text]), [[want]])

    def test_a_weak_word_needs_a_sign_and_company(self):
        self.kept("Pass: " + PW[3], "Code: 4837", "Key: red", "the pass 4837")
        for text in ("User: ann Pass: %s", "User: ann\nKey: %s", "PIN: 4837\nCode: %s"):
            got = cleaned([text % PW[3]])[0][0]
            self.assertTrue(got.endswith(": " + M), "a weak word's value came through")
        self.same(cleaned(["User\uff1a ann Key\uff1a red"]), [["User\uff1a ann Key\uff1a " + M]])
        self.same(cleaned(["a", "b"], ["User: ann", "Pass: " + PW[3]]), [["a", "b"], ["User: ann", "Pass: " + M]])
        self.same(cleaned(["a", "b"], ["Colour: red", "Pass: " + PW[3]]), [["a", "b"], ["Colour: red", "Pass: " + PW[3]]])
        self.same(cleaned(["a", "b"], ["User: ann", "Pass\uff1a" + PW[3]]), [["a", "b"], ["User: ann", "Pass\uff1a" + M]])
        self.same(cleaned(["Pass: " + PW[3]], label="Passwords"), [["Pass: " + M]])

    def test_no_hit(self):
        self.kept("Password protected: yes", "Password changed: 2026-01-05", "Password changed 2026-01-05 by Ann",
                  "PIN code required", "PIN code required: yes", "Date of password change: Monday",
                  "Forgot your password? Write to room 4711", "Forgot your password? Write to: ann", "Pinned: 3",
                  "Passport number: X4711", "Shipping: 4711", "Password:", "Password: *", "Password: ____", "Password: ...",
                  "Password: " + M, "https://x.test/reset/password", "Ann asked for a new password on Monday")

    def test_in_any_row_and_a_long_text_stays_otherwise(self):
        many = [["a%d" % i, "b"] for i in range(30)]
        self.same(cleaned(*(many + [["x", "PIN 4837"]] + many)), many + [["x", "PIN " + M]] + many)
        text = "We talked about  the garden,\tthe fence; and the car. " * 60
        self.same(cleaned([text + "Password: " + PW[4] + "\n" + text]), [[text + "Password: " + M + "\n" + text]])
        self.same(cleaned([text + "PIN 4837, " + text]), [[text + "PIN " + M + ", " + text]])

    def test_it_is_no_label_any_more(self):
        self.same(cleaned(["PIN 4837", "Door"], ["attic", "yard"]), [["PIN " + M, "Door"], ["attic", "yard"]])
        self.same(cleaned(["Password: " + PW[3], "Door"]), [["Password: " + M, "Door"]])
        self.same(cleaned(["User: ann"], ["Password: " + PW[3]], ["Place: attic"], ["Garden"]),
                  [["User: ann"], ["Password: " + M], ["Place: attic"], ["Garden"]])
        for table, want in (([["Place", "PIN 4837"], ["attic", "green"], ["yard", "blue"]], "PIN " + M),
                            ([["PIN 4837"], ["attic", "green"], ["yard", "blue"]], "PIN " + M),
                            ([["Place", "Note"], ["attic", "Password: teapot"], ["yard", "green"], ["gate", "blue"]],
                             "Password: " + M)):
            got = cleaned(*table)
            self.same(got, [[want if "4837" in x or "teapot" in x else x for x in r] for r in table])
        for label in ("Password:", "Password", "PIN:"):
            self.same(cleaned([label, PW[3]], ["Colour", "red"])[0], [label, M])

    def test_a_heading_stays_one(self):
        """In doubt a cell with a value of its own is a heading too, and what's under or beside it goes."""
        self.same(cleaned(["Card", "PIN card 4837"], ["a", "1192"], ["b", "5521"]),
                  [["Card", "PIN card " + M], ["a", M], ["b", M]])
        self.same(cleaned(["Place", "Password: WiFi"], ["attic", PW[3]], ["yard", "teapot"]),
                  [["Place", "Password: " + M], ["attic", M], ["yard", M]])
        self.same(cleaned(["PIN card 4837", "1192"]), [["PIN card " + M, M]])
        self.same(cleaned(["Thing", "Password\n(monthly)"], ["a", PW[3]]), [["Thing", "Password\n" + M], ["a", M]])
        self.assertIsNone(cleaned(["Passwords: the house"], ["Site", "User", "Word"], ["a", "ann", PW[3]]))
        # An address or a sentence beside or under it is no value
        self.same(cleaned(["PIN 4837", "ann1@example.com"], ["room 12b", "x"]),
                  [["PIN " + M, "ann1@example.com"], ["room 12b", "x"]])

    def test_a_long_cell_ends_in_time(self):
        n = 1_000_000
        for name, text in (
                ("text", "the garden and the 4711 fence " * (n // 30) + "password"), ("labels", "password: x " * (n // 12)),
                ("other labels", " ".join("password%d: x%d" % (i, i) for i in range(n // 22))),
                ("codes", " ".join("PIN %d" % i for i in range(1000, 1000 + n // 10))), ("signs", "password" + ":" * n),
                ("lines", "password\n" * (n // 9)), ("blanks", "password:" + " " * n + "x"), ("blanks, weak", "code" + " " * n),
                ("one word", "PIN" + "1" * n + "a"), ("a value", "password: " + "a" * n), ("closed", "password: x" + "-user:" * (n // 6)),
                ("open", "password:" + " user:" * (n // 6)), ("inner signs", "password a" + "!" * n)):
            start = time.process_time()
            cleaned([text])
            self.assertLess(time.process_time() - start, 20, name)


class TestLayouts(Case):
    """What a list looks like when nobody made it for a program."""

    def test_a_title_or_a_name_without_a_label(self):
        """Something says that secrets are in here and nothing says where: the table goes whole."""
        table = [["Netflix", "moonlit"], ["Bank", "teapot"]]
        self.same(cleaned(*table), table)
        for word in ("Passwords", "PINs", "Security codes", "Security questions"):
            self.assertIsNone(cleaned([word], *table), word)
            self.assertIsNone(cleaned([word], None, *table), word)
            self.assertIsNone(cleaned([word, "May 2026"], *table), word)
            self.assertIsNone(cleaned([word, "1.5.2026"], *table), word)
            self.assertIsNone(cleaned(*table, label=word), word)
            self.assertIsNone(cleaned(*table, name="the house/" + word + ".xlsx"), word)
        # A label says where after all, or there is only one cell in each row
        self.same(cleaned(["PINs"], ["Thing", "PIN"], ["safe", "4837"], label="PINs"),
                  [["PINs"], ["Thing", "PIN"], ["safe", M]])
        self.same(cleaned(["fern"], ["willow"], name="passwords.csv"), [["fern"], ["willow"]])
        # An account's label under a title is enough, whatever other label there is
        self.assertIsNone(cleaned(["Passwords"], ["Site", "User", "Word"], ["a", "ann", "moonlit"], ["PIN", "", "4837"]))
        # A label in the next table says nothing about the one under the title, near it or far down
        safe = [None, ["Thing", "PIN"], ["safe", "4837"]]
        self.assertEqual(came_through(["moonlit", "teapot", "4837"], repr(cleaned(["Passwords"], *(table + safe)))), [])
        self.assertIsNone(cleaned(["Passwords"], *(table * 6 + safe)))

    def test_a_title_inside_a_longer_list(self):
        """It takes the rows under it, up to the next cell alone in its row or the next gap, and nothing else."""
        table, gone = [["Netflix", "moonlit"], ["Bank", "teapot"]], [[M, M]] * 2
        safe = [["Thing", "PIN"], ["safe", "4837"]]
        self.same(cleaned(*(safe + [None, ["Passwords"]] + table)), [["Thing", "PIN"], ["safe", M], ["Passwords"]] + gone)
        far, more = [["fern%d" % i, "north"] for i in range(12)], [["yew%d" % i, "south"] for i in range(9)]
        for end in ([None], [["Cables"]], [["", ""]]):
            got = cleaned(*(far + [None, ["Passwords"]] + table + end + more))
            self.same(got, far + [["Passwords"]] + gone + [r for r in end if r] + more, end)
        got = cleaned(*(far + [None, ["Passwords"]] + table + [None] + safe))
        self.same(got, far + [["Passwords"]] + gone + [["Thing", "PIN"], ["safe", M]])
        self.same(cleaned(*(far[:3] + [["Security keys"]] + table + [["Cables"]] + more)),
                  far[:3] + [["Security keys"]] + gone + [["Cables"]] + more)
        # An account's label among them is enough, whatever other label there is
        inside = [["Site", "User", "Word"], ["a", "ann", "moonlit"], ["PIN", "", "4837"]]
        got = cleaned(*(far + [None, ["Passwords"]] + inside + [None, ["Thing", "Bed"]] + [["yew", "south"]] * 9))
        self.same(got[:-10], far + [["Passwords"], [M, "User", M], [M] * 3, ["PIN", "", M]])
        self.same(got[-9:], [["yew", "south"]] * 9)
        # With a label among them, that one says where; without a wider row above, the title is the whole table's
        got = cleaned(*(far + [None, ["PINs"]] + safe + [["gate", "1192"]]))
        self.same(got, far + [["PINs"], ["Thing", "PIN"], ["safe", M], ["gate", M]])
        self.assertIsNone(cleaned(*([["fern"], ["Passwords"]] + table + [None] + more)))

    def test_headings_under_a_title(self):
        """A heading whose row shares a text with the first row under it is one all the same, with a title above it."""
        for title in (["Our rooms"], ["", "Our rooms"]):
            got = cleaned(title, ["Wi-Fi", "Password"], ["Wi-Fi", "moonlit"], ["Mail", "teapot"])
            self.same(got, [title, ["Wi-Fi", "Password"], ["Wi-Fi", M], ["Mail", M]])

    def test_the_key_box_in_french(self):
        for word in ("Code boîte à clés", "Code de la boîte à clés", "code boite a cles"):
            self.same(cleaned(["Heure", "11 h"], [word, "4837"], ["Lieu", "jardin"])[:2], [["Heure", "11 h"], [word, M]],
                      word)

    def test_a_sheet_of_logins(self):
        self.assertIsNone(cleaned(["Netflix", "ann", PW[1]], ["Bank", "ann", PW[0]], label="Logins"))
        for table in ([["May", "1204"], ["June", "1377"]], [["Ann", "ann1@example.com"], ["Bo", "bo2@example.com"]]):
            self.same(cleaned(*table, label="Logins"), table)

    def test_a_digit_in_a_label(self):
        words = ("WiFi password 5GHz", "Password (WPA2)", "Password Office365", "Password account 4711")
        for word in words:
            got = cleaned(["Place", word], ["attic", "moonlit"], ["yard", "teapot"])
            self.same([r[1] for r in got[1:]], [M, M], word)
            self.same(cleaned(["Place", "attic"], [word, "moonlit"])[1][1:], [M], word)
        self.same(cleaned([words[0], "moonlit"]), [[words[0], M]])
        for word in ("WiFi password: case sensitive", "Password: see the note"):
            self.same(cleaned(["Place", "attic"], [word, "moonlit"])[1][1:], [M], word)

    def test_a_long_label(self):
        for word in ("Password for the wifi in the guest room upstairs", "Old PIN of the card that Ann had from the bank",
                     "What we use in the attic for the router is this password",
                     "Passwort für das WLAN im Keller ganz hinten links bei der Lampe"):
            self.assertGreater(len(word.split()), G.MAX_WORDS)
            self.same(cleaned([word, "moonlit"]), [[word, M]], word)
        for text in ("Ann and Bo talked about a password while they were in the garden", " ".join(["Password"] + ["fern"] * 14)):
            self.same(cleaned([text, "moonlit"]), [[text, "moonlit"]], text)

    def test_merged_cells(self):
        self.same(cleaned(["Card", "attic"], ["PIN", "4837"], ["", "1192"], ["", "5521"], ["Place", "cellar"], ["", "17"]),
                  [["Card", "attic"], ["PIN", M], ["", M], ["", M], ["Place", "cellar"], ["", "17"]])
        self.same(cleaned(["fern"], None, ["Password", "moonlit"], None, ["", "teapot"])[3 - 1], ["", "teapot"])
        got = cleaned(["Thing", "Passwords", "", "Place"], ["safe", PW[1], "teapot", "attic"], ["gate", PW[2], "b", "yard"])
        self.same(got, [["Thing", "Passwords", "", "Place"], ["safe", M, M, "attic"], ["gate", M, M, "yard"]])
        got = cleaned(["Thing", "Passwords"], ["safe", "moonlit", "teapot"])
        self.same(got[1], ["safe", M, M])

    def test_a_merged_label_ends(self):
        """A list with a first column that is nearly empty isn't one merged label to its end."""
        rows = [["", "teapot%d" % i, "shed"] for i in range(3 * G.LOOK)]
        got = cleaned(["Kind", "What", "Where"], *([["", "fern", "shed"]] * 12 + [["New PIN", "moonlit", "shed"]] + rows))
        self.same(got[13][:2], ["New PIN", M])
        self.same([r[1] for r in got[14:14 + G.LOOK]], [M] * G.LOOK)
        self.same(got[14 + G.LOOK:], rows[G.LOOK:])

    def test_words_that_only_begin_like_a_change(self):
        for word in ("Password Anders", "Passwort anderes Konto", "Password do not change", "Passwort bitte nicht ändern",
                     "Password status page", "Password manager account"):
            self.same(cleaned([word, "moonlit"]), [[word, M]], word)
        for word in ("Password status", "Password manager", "Passwort ändern", "Passwortänderungen", "Password change"):
            self.same(cleaned([word, "moonlit"]), [[word, "moonlit"]], word)

    def test_a_table_far_down(self):
        far = [["fern%d" % i, "north", "x"] for i in range(20)]
        got = cleaned(*(far + [["Thing", "Place", "Password"], ["safe", "attic", "moonlit"], ["gate", "yard", "teapot"]]))
        self.same(got[-2:], [["safe", "attic", M], ["gate", "yard", M]])
        got = cleaned(*(far + [["Password", "Thing", "x"], [PW[1], "safe", "x"], [PW[2], "gate", "x"], ["fern", "oak", "x"]]))
        self.same([r[0] for r in got[-3:]], [M, M, "fern"])
        got = cleaned(*(far + [["Thing", "User", "Pass"], ["safe", "ann", "moonlit"], ["gate", "bo", "teapot"]]))
        self.same(got[-2:], [["safe", "ann", M], ["gate", "bo", M]])
        got = cleaned(*(far + [["Thing", "User", "Key"], ["safe", "ann", "moonlit"]]))
        self.same(got[-1], ["safe", "ann", M])
        self.same(cleaned(*(far + [["User", "ann"], ["Pass", "moonlit"]]))[-1], ["Pass", M])

    def test_pw_and_the_words_for_wireless(self):
        for word in ("PW", "Pw", "Router PW", "router pw"):
            self.same(cleaned(["Thing", word], ["attic", "moonlit"]), [["Thing", word], ["attic", M]], word)
        self.same(cleaned(["attic pw", "moonlit"]), [["attic pw", M]])
        table = [["Thing", "pw"], ["attic", "moonlit"]]
        self.same(cleaned(*table), table)
        for word in ("SSID", "WLAN", "WiFi", "Wi-Fi"):
            for weak in ("Key", "Pass", "Code"):
                self.same(cleaned([word, weak], ["Kessel", "moonlit"])[1], ["Kessel", M], word)
                self.same(cleaned(["%s: Kessel %s: moonlit" % (word, weak)]), [["%s: Kessel %s: %s" % (word, weak, M)]])
        self.same(cleaned(["WiFi pass", "moonlit"]), [["WiFi pass", M]])

    def test_several_codes_in_one_cell(self):
        self.same(cleaned(["Recovery codes:\n4837-aa\n1192-bb\n5521-cc\nattic"]),
                  [["Recovery codes:\n%s\n%s\n%s\nattic" % (M, M, M)]])
        self.same(cleaned(["Backup codes\n48371192\n55214837"]), [["Backup codes\n%s\n%s" % (M, M)]])
        self.same(cleaned(["Password: moonlit\nroom 12b"]), [["Password: %s\nroom 12b" % M]])

    def test_the_words_that_were_missing(self):
        for word in ("Building code", "Entrance code", "Lockbox code", "Key box code", "Padlock code", "Lock combination",
                     "Safe combination", "Memorable word", "Codeword", "Pasword", "Access data", "Geheimnummer",
                     "Prüfziffer", "Zahlenkombination", "NIP", "TAN", "TAN-Liste", "Code immeuble", "Code du portail",
                     "Code du coffre", "Combinación de la caja fuerte", "Front door code", "Code Haustür"):
            self.same(cleaned([word, "4837"], ["Place", "attic"])[0], [word, M], word)
        for table in ([["Colour", "Tan"], ["chair", "4837"]], [["Colour", "TAN"], ["chair", "x"]]):
            self.same(cleaned(*table), table)

    def test_every_thai_word(self):
        """Every word of the module's Thai lists is a label: with its value beside it, or for a user name with a
        password's column. How many there are is part of it, or a word could go missing unseen."""
        for words, n in ((G._TH_PASSWORD, 8), (G._TH_SECRET, 35), (G._TH_NUMBER, 7)):
            words = words.split(", ")
            self.assertEqual((len(words), len(set(words))), (n, n))
            for i, w in enumerate(words):
                self.same(cleaned(["fern", "oak"], [w, "4837"]), [["fern", "oak"], [w, M]], "word %d of %d" % (i, n))
        words = G._TH_USER_ALONE.split(", ")
        self.assertEqual((len(words), len(set(words))), (4, 4))
        for i, w in enumerate(words):
            self.assertTrue(cleaned([w, "Password"], ["ann", "moonlit"]) is None, i)

    def test_a_code_beside_what_it_opens(self):
        got = cleaned(["Thing", "Code"], ["Front door", "4837"], ["Alarm", "#1192*"], ["Bike", "5521"])
        self.same(got, [["Thing", "Code"], ["Front door", M], ["Alarm", M], ["Bike", M]])
        self.same(cleaned(["Thing", "Combination"], ["Padlock", "12-34-56"])[1], ["Padlock", M])
        self.same(cleaned(["Garage", "code", "4837"]), [["Garage", "code", M]])
        thai = [w for w in G._TH_SECRET.split(", ") if w.startswith(G._TH_PASSWORD_WEAK)][12][len(G._TH_PASSWORD_WEAK):]
        self.same(cleaned(["Thing", G._TH_PASSWORD_WEAK], [thai, "4837"])[1], [thai, M])
        for table in ([["Item", "Code"], ["Door hinge", "4837"]], [["Item", "Code"], ["Lock", "L-44"]],
                      [["Item", "Key"], ["Door", "4837"]], [["Country", "Code"], ["Norway", "4837"]]):
            self.same(cleaned(*table), table)

    def test_an_address_in_a_label(self):
        for word in ("Password for http://192.0.2.1", "Password http://attic.example.com/a1", "ann1@example.com password"):
            self.same(cleaned([word, "moonlit"]), [[word, M]], word)
            self.same(cleaned(["x", word], ["fern", "moonlit"])[1], ["fern", M], word)
        table = [["/reset-password", "moonlit"], ["https://example.com/password", "120"], ["ann1@example.com", "a"]]
        self.same(cleaned(*table), table)

    def test_more_values_in_one_row(self):
        self.same(cleaned(["Bank", "PIN", "4837", "1192", "5521", "attic"]), [["Bank", "PIN", M, M, M, "attic"]])
        self.same(cleaned(["Password", "the", "moonlit"]), [["Password", M, M]])
        self.same(cleaned(["Bank", "PIN", "4837", "attic", "5521"]), [["Bank", "PIN", M, "attic", "5521"]])

    def test_a_form_of_pairs(self):
        """Labels at the left, and the one value is surely beside its label: the labels under it stay."""
        table = [["Place", "attic"], ["WiFi password", PW[1]], ["Bins", "Monday"], ["Parking", "behind the house"]]
        self.same(cleaned(*table), [table[0], ["WiFi password", M]] + table[2:])
        got = cleaned(["Password", PW[1]], [PW[2], "Netflix"], ["teapot", "Bank"])
        self.same([r[0] for r in got], ["Password", M, M])
        got = cleaned(["Password", "Place"], ["moonlit", "attic"], ["teapot", "yard"])
        self.same([r[0] for r in got], ["Password", M, M])

    def test_a_label_in_a_column_of_texts(self):
        texts = ["Turn it off, then on.", "Ask Ann about it, she knows.", "Wait an hour, then call."]
        table = [["Topic", "Answer"], ["Router", "Password"]] + [["t%d" % i, t] for i, t in enumerate(texts)]
        self.same(cleaned(*table), table)
        # A password of several words under a second header still goes
        for words in ("correct kettle willow lamp", "Seven green lamps at noon"):
            got = cleaned(["Thing", "What"], ["(name)", "Password"], *[["t%d" % i, words] for i in range(4)])
            self.same([r[1] for r in got[2:]], [M] * 4)

    def test_a_weak_word_beside_an_address(self):
        """A pass may be a ticket: only its column goes. Beside a user's name the whole table does."""
        self.same(cleaned(["Name", "E-mail", "Pass"], ["Ann", "ann@example.com", "Day"]),
                  [["Name", "E-mail", "Pass"], ["Ann", "ann@example.com", M]])
        self.assertIsNone(cleaned(["Name", "User", "Pass"], ["Ann", "ann", "moonlit"]))
        self.assertIsNone(cleaned(["Name", "E-mail", "Password"], ["Ann", "ann@example.com", "moonlit"]))

    def test_a_long_foreign_cell_takes_little_room(self):
        """Each character becomes three when it's spelled out, and there is no blank."""
        text = "\ud55c\uae00" * 200_000
        tracemalloc.start()
        try:
            cleaned([text])
            self.assertLess(tracemalloc.get_traced_memory()[1], 12_000_000)
        finally:
            tracemalloc.stop()
        # What the regular expressions take isn't in that count: a process of its own
        code = ("import resource, sys; sys.path.insert(0, sys.argv[1]); from hayfind.readers import tables_guard as G\n"
                "def peak(): return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
                "text = chr(0xd55c) * 1_000_000; before = peak(); G._may_hold(text); print(peak() - before)")
        src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(G.__file__))))
        out = subprocess.run([sys.executable, "-B", "-c", code, src], stdout=subprocess.PIPE, timeout=60, check=True).stdout
        self.assertLess(int(out), 100_000_000)


class TestRowsOfData(Case):
    """A label in a row of data takes no column: there it's a payment, a task or a song."""
    BANK = [["Date", "Text", "Amount"]] + [["2026-0%d-1%d" % (i % 9 + 1, i % 9), "OAK SHOP %d" % i, "-%d.50" % i]
                                           for i in range(60)]

    def at(self, table, places, column, text):
        table = [list(r) for r in table]
        for i in places:
            table[i][column] = text
        return table

    def test_a_bank_export_stays_whole(self):
        for text in ("CARD PIN PURCHASE ELM STREET", "KARTENZAHLUNG MIT PIN BAECKEREI", "Password manager plan"):
            for places in ((1,), (3,), (8,), (3, 4), (40,), (60,)):
                bank = self.at(self.BANK, places, 1, text)
                self.same(cleaned(*bank), bank, "%s in %r" % (text, places))
        bank = self.at(self.BANK, (1,), 1, "POS PIN 4837 SHOP")[1:]
        self.same(cleaned(*bank), self.at(bank, (0,), 1, "POS PIN %s SHOP" % M))
        # The text first, or last, and two columns only
        for order in ((1, 0, 2), (0, 2, 1), (1, 2)):
            bank = [[r[c] for c in order] for r in self.at(self.BANK, (3,), 1, "CARD PIN PURCHASE")]
            self.same(cleaned(*bank), bank, order)

    def test_how_dates_and_amounts_are_written(self):
        def stays(a, b):
            table = [[a, "OAK SHOP"], [b, "CARD PIN PURCHASE"], [a, "ELM SHOP"], [a, "FERN SHOP"]]
            return cleaned(*table) == table

        dates = ("2026-01-02", "2026/1/2", "01.02.2026", "1. 2. 2026", "24.12.", "01/02/2569", "01-02-2026", "3 Mar 2026",
                 "2026-01-02 14:22:01", "2026-01-02T14:22+01:00", "Mon, 01.02.2026", "3. M\u00e4rz 2026", "March 3, 2026",
                 "03-Jan-26")
        amounts = ("-3,20", "1.234,56", "1,234.50", "-39.50", "\u20ac 3.20", "3,20 \u20ac", "$1,234.50", "(39.50)", "39.50-",
                   "1 234,56", "1'234.50", "+500", "-500", "THB 40.00", "3,20 EUR", "kr 45,50", "\u20ac 500", "\u22123,20",
                   "EUR -39,50", "39.50 CR")
        for some in (dates, amounts):
            for one in some:
                self.assertTrue(stays(some[0], one) and stays(one, some[0]), one)
        for one in ("2024", "4837", "192.0.2.10", "555 012 3456", "123 456", "12-34-56", "99.99.2026", "14:30", "2024/25"):
            self.assertFalse(stays(one[:-1] + "1", one), one)
        self.assertFalse(stays("2026-01-02", "-3.20"))

    def test_a_task_and_a_song(self):
        tasks = [["Task", "Who", "State"]] + [["Clean the shelf %d" % i, "Ann", "open"] for i in range(30)]
        for i in (3, 9, 25):
            got = cleaned(*self.at(tasks, (i,), 0, "Change the wifi password"))
            self.same(got, tasks[:i] + [["Change the wifi password", M, M]] + tasks[i + 1:], i)
        self.same(cleaned(*self.at(tasks, (1,), 0, "Change the wifi password")[1:])[1:], tasks[2:])
        songs = [["Song", "Artist"], ["Password", "Band"]] + [["Song %d" % i, "Band"] for i in range(20)]
        self.same(cleaned(*songs), songs[:1] + [["Password", M]] + songs[2:])
        # The same text only in the row above: "Ann" ends there
        two = [["Task", "Who"], ["Paint it", "Ann"], ["Change the wifi password", "Ann"], ["Wash it", "Bob"], ["Mow it", "Bob"]]
        self.same(cleaned(*two), two[:2] + [["Change the wifi password", M]] + two[3:])
        # Two tasks in a row, and rows at the end
        got = cleaned(*self.at(tasks, (3, 4), 0, "Change the wifi password"))
        self.same(got[5:], tasks[5:])

    def test_what_stands_beside_the_label(self):
        near = ["OAK", "2026-01-01", "-1.50"], ["ELM SHOP", "2026-01-03", "-2.50"]
        for label, day, sum_ in (("CARD PIN PURCHASE", "2026-01-02", "-3.50"), ("PIN", M, M), ("Password", M, M)):
            got = cleaned(near[0], [label, "2026-01-02", "-3.50"], near[1])
            self.same(got, [near[0], [label, day, sum_], near[1]], label)
        self.same(cleaned(near[0], ["Wifi password", "moonlit", "-3.50"], ["ELM", "x", "-2.50"])[1], ["Wifi password", M, "-3.50"])
        # A day may be the password, so it stays only beside something else that says the row is one of data
        for more in ([], ["01.02.2025"]):
            got = cleaned(["Wifi password", "24.12.1980"] + more, ["Alarm PIN", "01.02.1999"] + more)
            self.same([r[1] for r in got], [M, M], len(more))

    def test_what_stands_under_the_label(self):
        flat = [["Flat 3", "WiFi password"], ["Flat 3", "moonlit"], ["Flat 4", "WiFi password"], ["Flat 4", "teapot"]]
        self.same([r[1] for r in cleaned(["Flat", "Note"], *flat)][2::2], [M, M])
        several = cleaned(["Flat", "Note"], flat[0], ["Flat 3", PW[4]], flat[2], ["Flat 4", "teapot"])
        self.same([r[1] for r in several][2::2], [M, M])
        flat = [r + ["yes"] for r in flat]
        self.same([r[1] for r in cleaned(["Flat", "Note", "Paid"], *flat)][2::2], [M, M])
        got = cleaned(["Date", "Note"], ["2026-01-01", "Password"], ["2026-01-02", "moonlit"], ["2026-01-03", "oak tree"])
        self.same(got[2:], [["2026-01-02", M], ["2026-01-03", "oak tree"]])

        # A label merged over several rows
        got = cleaned(["Login password", "moonlit", "-3.50"], ["", "teapot", "-4.50"], ["OAK", "x", "-5.50"])
        self.same([r[1] for r in got], [M, M, "x"])

    def test_a_heading_beside_a_date_or_a_year(self):
        for head in (["Site", "Password", "01.03.2025"], ["Site", "Password", "2024", "2025"], ["Site", "PIN code", "1.5"]):
            for more in (["old", "x"], ["2024", "2025"]):
                got = cleaned(head, ["Shop", PW[1]] + more, ["Bank", PW[2]] + more)
                self.same([r[1] for r in got[1:]], [M, M], head[2])
        # Not even over more dates, where a plain word begins the table or stands after a gap
        dated = [["Site", "Password", "01.03.2025"], ["Shop", "moonlit", "02.03.2025"], ["Bank", "teapot", "03.03.2025"]]
        for top in ([], [["The house", "a", "b"], None], [["The house", "a", "b"], [""]]):
            self.same([r[1] for r in cleaned(*(top + dated))[-2:]], [M, M], len(top))
        self.assertTrue(cleaned(["Passwords", "12.03.2025"], ["Shop", "moonlit"], ["Bank", "teapot"]) is None)
        self.assertFalse(cleaned(["CARD PIN PURCHASE", "12.03.2025"], ["OAK", "13.03.2025"], ["ELM", "14.03.2025"]) is None)

    def test_headings_that_share_a_text(self):
        def under(*table):
            return [r[-1] for r in cleaned(*table)[-2:]]

        values = [["Shop", "north", "moonlit"], ["Bank", "south", "teapot"]]
        self.same(under(["Place", "WiFi", "WiFi"], ["Place", "Name", "Password"], *values), [M, M])
        self.same(under(["Place", "WiFi", "WiFi"], ["Place", "Name", "WiFi password"], *values), [M, M], "a level")
        self.same(under(["House"], ["Place", "WiFi", "WiFi"], ["Place", "Name", "WiFi password"], *values), [M, M], "a title")
        self.same(under(["Place", "a", "a"], ["Place", "WiFi", "WiFi"], ["Place", "Name", "Password"], *values), [M, M], "three")
        self.same(under(["Bank", "x", "Passwort"], ["Bank", "x", "Password"], *values), [M, M], "in two languages")
        self.same(under(["Site", "Active", "Login password"], ["Shop", "Active", "moonlit"], ["Bank", "Active", "teapot"]),
                  [M, M], "a value like its heading")
        again = [["Site", "Login password"], ["Shop", "moonlit"], ["Site", "Login password"], ["Bank", "teapot"], ["Site", "fern"]]
        self.same([r[1] for r in cleaned(*again)], ["Login password", M, M, M, M], "again")
        got = cleaned(["oak", "a"], ["Site", "Login password"], ["Site", "Login password"], ["Bank", "teapot"], ["Shop", "fern"])
        self.same([r[1] for r in got[-2:]], [M, M], "twice")
        self.same([r[1] for r in cleaned(["Site", "PIN 1.5"], ["Shop", "4.2837"], ["Bank", "5.1192"])[1:]], [M, M], "own")
        ticks = [["oak", "a", "x"]] * 3 + [["Site", "Login password", "x"], ["Shop", "moonlit", "x"], ["Bank", "teapot", "x"]]
        self.same([r[1] for r in cleaned(*ticks)[-2:]], [M, M], "ticks")
        years = [["oak", "a", "2024"]] * 3 + [["Site", "Login password", "2024"], ["Shop", "moonlit", "2024"], ["Bank", "fern", "2024"]]
        self.same([r[1] for r in cleaned(*years)[-2:]], [M, M], "years")

    def test_an_entry_in_a_list_of_things_to_do(self):
        todo = [["Paint the fence %s" % w] for w in ("red", "blue", "green", "white")]
        for word in ("Set new wifi password", "Change the alarm PIN"):
            self.same(cleaned(*(todo + [[word]] + todo)), todo + [[word]] + todo, word)
            two = [[r[0], "Ann"] for r in todo]
            self.same(cleaned(*(two + [[word, "Bo"]] + two)), two + [[word, M]] + two, word)
        # Three words or fewer could be a heading: the cell under it goes. Nor is it an entry where a value is under it,
        # where it is short with others beside it, where only one cell is above it, or for a plain "Password"
        self.same(cleaned(*(todo + [["New wifi password"]] + todo)), todo + [["New wifi password"], [M]] + todo[1:])
        got = cleaned(*(todo + [["Set new wifi password"], ["moonlit-41"]] + todo))
        self.same(got[5], [M])
        got = cleaned(*(todo + [["Set new wifi password"], ["moonlit"], ["teapot"], ["willow"]]))
        self.same(got[5:], [[M]] * 3)
        got = cleaned(*(two + [["Wifi password", "Who"], ["moon lit", "Ann"], ["tea pot", "Bo"], ["wil low", "Cy"]]))
        self.same([r[0] for r in got[5:]], [M] * 3)
        got = cleaned(["Our house"], ["The new wifi password"], ["moon lit"], ["tea pot"], ["wil low"])
        self.same(got[2:], [[M]] * 3)
        self.same(cleaned(*(todo + [["Password"]] + todo))[5:], [[M]] * 4)

    def test_amounts_with_blanks_and_a_currency_behind(self):
        for x in ("-2 200", "-2 200 Ft", "2 200 Ft", "-12 200", "-2\u00a0200 HUF", "2200 Ft", "-1 200 kr", "12 500 Kč",
                  "kr 1 200", "-2 200 USD"):
            got = cleaned(["2026.01.02.", "PIN FERN SHOP", x], ["2026.01.03.", "PIN YEW SHOP", x])
            self.same(got, [["2026.01.02.", "PIN FERN SHOP", x], ["2026.01.03.", "PIN YEW SHOP", x]], x)
        for x in ("555 012 3456", "123 456", "4837 ABC", "4837", "12 34 Ft", "Ft"):
            self.same(cleaned(["2026.01.02.", "PIN FERN SHOP", x])[0][2:], [M], x)

    def test_shapes_whose_work_could_grow_with_its_square(self):
        """Each at a size where work for every pair of cells or rows takes minutes."""
        wide = 16_000
        for name, label, table in (
                ("values that are labels too", "S", [["PIN-4837"] * wide]),
                ("labels far apart", "S", [["Door code", "fern"], None, ["PIN: attic", "yew"], None] * 30_000),
                ("a long word in a sheet of logins", "Logins", [["Netflix", "a1" * 500_000], ["b", "c"]]),
                ("rows like stairs", "S", [[""] * i + ["Door code", "moonlit"] for i in range(1_400)]),
                ("labels over wide rows", "S", ([(["Door code"] + ["x"] * 21) * (wide // 22)] + [[""] * wide + ["x"]] * G.LOOK) * 3)):
            start = time.process_time()
            cleaned(*table, label=label)
            self.assertLess(time.process_time() - start, 8, name)

    def test_wide_rows_of_labels_end_in_time(self):
        for table in ([["PIN note"] * 6000 + ["2026-01-02"]] * 8,
                      [["PIN note" if (a + b) % 21 else "fern" for a in range(3000)] + ["-3,20"] for b in range(24)]):
            start = time.monotonic()
            cleaned(*table)
            self.assertLess(time.monotonic() - start, 15)


class TestNotAHit(Case):
    def test_words_that_only_look_like_one(self):
        words = ["Pinned", "Shipping", "Secretary", "Passport number", "Password protected", "Password protected: yes",
                 "Password changed", "Password policy", "Password last changed", "timePasswordChanged", "Spinning", "Shopping",
                 "passordbeskyttet", "passord endret", "passord sist endret", "passordpolicy", "nøkkeltall",
                 "Passwortänderung", "Passwort geändert am", "Passwortrichtlinie", "Passwort-Manager", "Reisepass",
                 "Jelszó módosítva", "Jelszóval védett", "jelszómódosítás", "Kulcsszó", "Fecha de cambio de contraseña",
                 "Protegido con contraseña", "Palabra clave", "Date de changement du mot de passe", "Mot-clé",
                 "Protégé par mot de passe", "\u0e27\u0e31\u0e19\u0e17\u0e35\u0e48\u0e40\u0e1b\u0e25\u0e35\u0e48\u0e22\u0e19\u0e23\u0e2b\u0e31\u0e2a\u0e1c\u0e48\u0e32\u0e19", "\u0e23\u0e2b\u0e31\u0e2a\u0e2a\u0e34\u0e19\u0e04\u0e49\u0e32", "\u0e23\u0e2b\u0e31\u0e2a\u0e44\u0e1b\u0e23\u0e29\u0e13\u0e35\u0e22\u0e4c", "Postcode",
                 "Transportkode", "Produktkode", "Source code", "Keyboard", "Pin colour", "Boarding pass order", "Compass"]
        table = [words] + [["v%d-%d" % (i, k) for k in range(len(words))] for i in range(12)]
        got = cleaned(*table)
        self.assertEqual([w for k, w in enumerate(words) if got[0][k] != w or got[1][k] == M], [])
        self.same(got, table)
        self.same(cleaned(["User name"] + words, ["a"] * (len(words) + 1)), [["User name"] + words,
                                                                                   ["a"] * (len(words) + 1)])

    def test_a_table_of_words_stays_as_it_is(self):
        for table in ([["Item", "Pieces"], ["Chair", "40"]], [["Name", "E-mail", "Phone"], ["a", "b@example.com", "1"]],
                      [["Country", "Code"], ["Norway", "NO"]], [["Key", "Value"], ["a", "1"]], [], [[""]],
                      [["Producto", "Clave", "Precio"], ["silla", "A4", "3"]], [["Name", "Pass"], ["Ann", "Day"]],
                      [["Student", "Email", "Pass/Fail"], ["Ann", "a@example.com", "Pass"]],
                      [["see https://example.com/reset/password", "x"], ["y", "z"]]):
            self.same(cleaned(*table), table)

    def test_topics_that_name_both_are_no_list(self):
        got = cleaned(["Who", "Topic"], ["Ann", "Forgot password"], ["Bo", "Email is down"], ["Cy", "Printer"])
        self.same(got, [["Who", "Topic"], ["Ann", "Forgot password"], ["Bo", M], ["Cy", M]])

    def test_a_long_text_is_no_label(self):
        text = "We talked about the garden, the fence and the password for the gate, then about the car and the summer"
        for text in (text, "Ann left the spare password list with a neighbour"):
            table = [["Day", "What", "Who"], ["1", text, "Ann"], ["2", "rain", "Bo"]]
            self.same(cleaned(*table), table)


BANKS = ("OTP Bank", "OTP Bank Nyrt.", "OTP BANK", "otp-bank", "OTP_Bank", "OtpBank", "OTP\u00a0Bank", "OTP Bank 2024-05",
         "Transfer to OTP Bank Oslo", "OTP Bank (Oslo), OTP Bank", "OTP Bank: 12345678", "OTP Bank 4711",
         "OTP Bank Bankcode", "OTP Bank Passbook")
NUMBERS = ("525-000-11-22", "525-00-01-122", "5250001122", "525 000 11 22", "525 00 01 122", "525\u00a0000\u00a011\u00a022",
           "PL5250001122", "PL 525-000-11-22", "PL 525 00 01 122", "pl5250001122", "525_000_11_22")
TAX = tuple(w + n for n in NUMBERS for w in ("NIP ", "NIP: ", "NIP:", "NIP : ", "nip_", "NIP-")) + (
    "NIP5250001122", "Example Ltd, NIP 525-000-11-22, 00-950 Warsaw", "NIP: 5250001122.", "NIP 525-000-11-22_may",
    "NIP 525-000-11-22, NIP: PL5250001122", "NIP 5250001122 2024-05", "NIP 525-000-11-22 2024-05-31",
    "NIP_5250001122_2024_05", "NIP 525 000 11 22 31.05.2024", "NIP 5250001122-2024-05", "NIP 525 000 11 22 -9.00",
    "NIP 5250001122 2024", "NIP 525-000-11-22 (2)", "NIP 525-000-11-22 -9.00 90412")
# As labels: of more than a word, of another order, with a sign between, with a short number or one that goes on
LABELS = ("OTP", "otp", "OTP code", "Bank OTP", "OTP for the bank", "OTP: bank", "OTP (Bank)", "OTP / Bank", "OTP - Bank",
          "OTP, Bank", "OTP\nBank", "OTP. Bank", "OTP1 Bank", "OTP Banka", "OTP Banking", "TOTP Bank", "HOTP Bank",
          "OTP ann@example.com Bank", "OTP http://example.com Bank", "OTP Bank OTP", "OTP Bank password", "OTP Bank PIN",
          "otp bank pin", "OTP Bank security code", "OTP Bank, password", "OTP Bank: PIN",
          "OTP Bank code", "OTP Bank Kód", "code OTP Bank", "otp-bank-codes", "OTP_Bank_Kode2", "OTP Bank 2code", "OTP Bank (code)", "OTP Bank\ncode",
          "SWIFT code OTP Bank", "OTP Bank %sx" % G._TH_PASSWORD_WEAK, "OTP Bank " + 2 * G._TH_PASSWORD_WEAK,
          "NIP", "nip", "NIP:", "NIP code", "NIP, 5250001122", "NIP (5250001122)", "NIP\n5250001122", "NIP code 5250001122",
          "NIP GB5250001122", "NIP 123-456-7890", "NIP 525-000 11-22", "NIP 525.000.11.22", "5250001122 NIP",
          "NIP 525-000-11-2", "NIP 525000112", "NIP 52500011223", "NIP 525-000-11-223", "NIP 525-000-11-22-3",
          "NIP 5250001122.50", "NIP 5250001122a", "NIP 5250001122:", "NIP 525 000 11 22 33",
          "NIP 5250001122-2024-13", "NIP 5250001122-2024-05b", "NIP 5250001122-2024-05.4837", "NIP 5250001122 PIN", "nip 5250001122 pin", "NIP PL5250001122 pin",
          "NIP 5250001122, NIP", "NIP 5250001122 code", "Kode NIP: PL525-000-11-22", "code\nNIP 525 000 11 22",
          "NIP_5250001122_codes", "NIP 5250001122 2code", "NIP 5250001122 SWIFT code", "NIP 5250001122 (Kód)")


class TestTwoWordsThatAreNone(Case):
    """OTP in a bank's name, and NIP before a tax number of ten digits."""
    HEAD = ["Date", "Payee", "Amount", "Reference"]
    ROWS = [["2024-05-01", "Rent May", "-850.00", "4711"], ["2024-05-03", "Corner shop", "-12.50", "88231"],
            ["2024-05-04", "Salary", "2100.00", "INV-204"], ["2024-05-06", "Water works", "-31.20", "77120"]]

    def layouts(self, name):
        """A bank's tables with the name in every place it can have in one."""
        yield "one payee", [self.HEAD, *self.ROWS[:2], ["2024-05-05", name, "-9.00", "90412"], *self.ROWS[2:]]
        yield "first payee", [self.HEAD, ["2024-05-01", name, "-9.00", "90412"], *self.ROWS]
        yield "every payee", [self.HEAD] + [[a, name, b, c] for a, _x, b, c in self.ROWS]
        yield "the last column", [["Date", "Amount", "Payee"]] + [[a, b, name] for a, _x, b, _c in self.ROWS]
        yield "before a town", [["Date", "Payee", "Town"]] + [[a, name, "Oslo"] for a, _x, _b, _c in self.ROWS]
        yield "a title", [[name], self.HEAD, *self.ROWS]
        yield "a title and a gap", [[name], None, self.HEAD, *self.ROWS]
        yield "a title over a part", [self.HEAD, *self.ROWS, None, [name], *self.ROWS]
        yield "a title with its account", [[name, "12345678-12345678"], ["Statement", "May"], self.HEAD, *self.ROWS]
        yield "a form", [["Bank", name], ["Account", "12345678-12345678"], ["Balance", "2100.00"]]
        yield "a form's first line", [[name, "12345678-12345678"], ["Balance", "2100.00"]]
        yield "a heading", [["Month", name, "Cash"], ["May", "2100.00", "150"], ["June", "1980.00", "90"]]
        yield "two headings", [["Month", name, name], ["May", "2100", "zebra-41"], ["June", "1980", "moonlit"]]
        yield "by itself", [[name]]

    def test_every_table_stays_as_it_is(self):
        for name in BANKS + TAX:
            for what, table in self.layouts(name):
                self.same(cleaned(*table), [r for r in table if r is not None], (what, name))

    def test_in_a_sheets_and_a_files_name(self):
        table = [self.HEAD, *self.ROWS]
        for name in BANKS + TAX:
            for file, label in (("a.xlsx", name), ("d/%s.csv" % name, "S"), ("%s.xls" % name, name)):
                got = G.clean(file, [child.Table(label, rows(*table))])
                self.assertEqual(got, [child.Table(label, rows(*table))], (file, label))
                self.assertFalse(G.labelled(file, label, ["a", "4837"]), (file, label))
            self.assertFalse(G.labelled("a.xls", "S", ["a", name, "4837"]), name)

    def test_everything_else_is_a_label(self):
        """The word alone, another label beside the name or the number, and a number that isn't one of ten digits."""
        for name in LABELS + tuple("OTP Bank " + w for w in sorted(G._CODES)):
            self.assertTrue(G.labelled("a.xls", "S", ["a", name]), name)
            self.assertTrue(G.labelled("a.xls", name, ["a"]), name)
            self.assertTrue(cleaned(["Shop", "Place"], ["moonlit", "attic"], label=name) is None, name)
            if cleaned([name]) == [[name]]:              # else its value is in the cell, and it's no title
                self.assertTrue(cleaned([name], ["Shop", "Place"], ["moonlit", "attic"]) is None, name)
            got = cleaned([name, "zebra-41"])
            self.assertEqual(got[0][1], M, name)
            if "/" not in name:
                self.assertTrue(G.labelled(name + ".xls", "S", ["a"]), name)

    def test_a_value_behind_a_label_in_one_cell(self):
        for text in ("OTP Bank password: %s", "OTP Bank PIN %s", "OTP Bank PIN: %s", "OTP Bank code: %s", "OTP Bank code %s",
                     "OTP Bank Kód: %s", "Code OTP Bank %s", "OTP Bank\n%s\ncode", "OTP Bank %s " + "word " * 9_000 + "code", "OTP - Bank: %s", "OTP (Bank) %s", "OTP Bank OTP %s",
                     "NIP %s", "NIP: %s", "NIP 525 000 11 22 %s", "NIP 5250001122: %s", "NIP: 525-000-11-22 = %s",
                     "NIP 5250001122-%s", "NIP 5250001122/%s",
                     "NIP 525-000-11-22 code: %s", "NIP 5250001122 code %s", "NIP: PL5250001122, code %s", "code NIP 5250001122 %s",
                     "NIP: 5250001122\ncode: %s", "NIP: 5250001122\n%s\nKode", "Code\nNIP 525 000 11 22\n%s",
                     "NIP 5250001122, NIP %s", "NIP 5250001122 password: %s", "PIN %s, NIP 5250001122"):
            got = cleaned([text % "4837"])
            self.assertNotIn("4837", got[0][0], text)
        for text, want in (("NIP 5250001122, NIP 4837", "NIP 5250001122, NIP %s"), ("NIP: PL5250001122 password: zebra-41", "NIP: PL5250001122 password: %s"),
                           ("PIN 4837, NIP: 525-000-11-22", "PIN %s, NIP: 525-000-11-22"), ("OTP Bank PIN: 4837", "OTP Bank PIN: %s"),
                           ("NIP 525-000-11-22 code: 4837", "NIP 525-000-11-22 code: %s"), ("NIP: PL 5250001122, Kod: 4837", "NIP: PL 5250001122, Kod: %s"),
                           ("code: NIP 5250001122, 4837 NIP: 525 000 11 22", "code: NIP 5250001122, %s NIP: 525 000 11 22"),
                           ("4711 code, NIP: PL5250001122 zebra-41 / 12", "4711 code, NIP: PL5250001122 %s")):
            self.same(cleaned([text]), [[want % M]], text)
        self.same(cleaned(["Old Bank code: 4837", "Old Bank code"]), [["Old Bank code: 4837", "Old Bank code"]])
        for title in ("NIP: 5250001122 code", "NIP: PL525-000-11-22 code"):     # the number isn't the title's value
            self.assertIsNone(cleaned([title], ["Shop", "Place"], ["moonlit", "attic"]), title)
        for text in ("NIP 525000112", "NIP 52500011223", "NIP: 525-000-11-223"):
            self.assertNotIn("525", cleaned([text])[0][0], text)

    def test_beside_a_word_for_a_code_only_the_tax_number_stays(self):
        """Any cell loses what it would lose with NIP a label everywhere, and nothing of the number."""
        dice, lost = random.Random(12), 0
        words = ["code", "Kode", "code:", "4837", "x7Kq9", "NIP", "PIN:", "May", "\n", "NIP: 525-000-11-22", "NIP PL5250001122", "Password"]
        for n in range(20_000):
            cell = "code " + dice.choice((" ", ", ")).join(dice.choice(words) for _ in range(dice.randint(2, 7)))
            got = G._own(cell)[0]
            with mock.patch.object(G, "_NO_LABEL", re.compile("(?!)")):
                want = G._own(cell)[0]
            for short in ("4837", "x7Kq9"):              # nothing more stays, and nothing more goes
                self.assertEqual(got.count(short), want.count(short), (cell, got, want))
            for number in ("525-000-11-22", "5250001122"):
                self.assertEqual(got.count(number), cell.count(number), (cell, got))
            lost += got != cell
        self.assertGreater(lost, 5_000)

    def test_many_numbers_in_a_long_cell(self):
        cell = "code: " + "NIP 5250001122 4837, " * 20_000
        got = G._own(cell)[0]
        self.assertEqual((got.count("5250001122"), got.count("4837")), (20_000, 0))

    def test_any_table_is_as_with_an_ordinary_name(self):
        """Among labels and values, in any row, a sheet's name and a file's: what goes and what stays is the same as with
        a name that no list has. And with the two names never looked for, a table without them comes out the same, and
        one where a word for a code is beside every "OTP Bank"."""
        dice, lost, whole, plain_ones = random.Random(8), 0, 0, []
        words = ("Password PIN Code Key Pass Token OTP NIP TAN User Name E-mail WLAN Account Item 4837 12 zebra-41 moonlit "
                 "attic x7Kq9 2025-01-02 -12.50 Bank bank").split() + ["Front door", "Safe code", "OTP code", "NIP 4837"]
        said = ("%s", "%s", "%s", "%s", "%s (home)", "%s, attic", "%s password", "%s PIN: x7Kq9", "my %s", "%s, 4837",
                "PIN %s", "%s\nmoonlit")
        names = (("OTP Bank", "Old Bank"), ("OTP_Bank", "Old_Bank"), ("NIP 525-000-11-22", "Tom 525-000-11-22"),
                 ("NIP: 5250001122", "Tom: 5250001122"))
        for n in range(8_000):
            name, plain = dice.choice(names)
            some = [dice.choice(words) for _ in range(5)] + ["", "%s"] + [dice.choice(said) for _ in range(2)]
            cells = [(i + 1, [dice.choice(some) for _ in range(dice.randint(1, 5))]) for i in range(dice.randint(1, 6))]
            label, file = (dice.choice(("Sheet1", "Sheet1", "Logins", "PINs", "%s", "%s May")) for _ in range(2))

            def made(x):
                return file.replace("%s", x) + ".xls", [child.Table(label.replace("%s", x), [
                    (no, [c.replace("%s", x) for c in row]) for no, row in cells])]
            got, want = G.clean(*made(name)), G.clean(*made(plain))
            word, other = plain[:3], name[:3]            # what stands behind it can be gone
            back = [w and child.Table(w.label.replace(word, other), [
                (no, [c.replace(word, other) for c in row]) for no, row in w.rows]) for w in want]
            self.assertEqual(got, back, (n, file, label, cells))
            coded = made(dice.choice(("OTP Bank code", "Kód OTP Bank", "OTP_Bank_Kode", "Code\nOTP Bank", "OTP Bank, codes")))
            plain_ones += [(made(plain), want), (coded, G.clean(*coded))]
            lost += M in repr(got)
            whole += got == [None]
        G._kinds.cache_clear()
        self.addCleanup(G._kinds.cache_clear)
        with mock.patch.object(G, "_NO_LABEL", re.compile("(?!)")):
            for given, want in plain_ones:
                self.assertEqual(G.clean(*given), want, given)
        self.assertGreater(min(lost, whole), 1000)


class TestLabelled(unittest.TestCase):
    def test_a_cell_by_itself_or_a_name(self):
        for cells in (["Password"], ["a", "card PIN"], ["TAN"], ["Security question"], ["Door code"], ["Pass", "a", "User"], ["Code", "WLAN"],
                      ["Website", "Pass"], ["Garage door", "4837", "Code"], ["PIN 4837"], ["Forgot your password?"],
                      ["User", "Key (home)"], ["Login", "a", "Secret / x"], ["Username", "Tokens (new)"], ["Wifi", "2FA (home)"],
                      ["Benutzer", "Schlüssel / x"], ["User", "Credentials (new)"], ["User", "Key" + " " * 197]):
            self.assertTrue(G.labelled("a.xls", "Sheet1", cells), cells)
        for cells in ([], ["Password policy", "a"], ["Code", "Key"], ["Code", "Website"], ["User", "Garage door"], ["Key", "Garage door"],
                      ["a text of more than two hundred letters " * 6 + "Password"], ["User", "Key" + " " * 198]):
            self.assertFalse(G.labelled("a.xls", "Sheet1", cells), cells)
        for name, label in (("d/my passwords.xls", ""), ("a.xls", "PINs"), ("a.xls", "Logins")):
            self.assertTrue(G.labelled(name, label, ["a"]), (name, label))
        self.assertFalse(G.labelled("passwords/a.xls", "Codes", ["a"]))

    def test_no_table_that_loses_something_is_without_a_label(self):
        """In whatever row or column its labels stand."""
        dice, lost = random.Random(5), 0
        words = ("Password PIN Code Codes Key Pass Clave Token Answer TAN pw User Name Login E-mail Website WLAN Account Item Place Day "
                 "4837 12 zebra-41 moonlit attic x7Kq9 ann@example.com 2025-01-02").split() + ["Front door", "Safe code", "Security question", "Garden shed", "WLAN key"]
        more = ["Secret", "Tokens", "2FA", "Schlüssel", "Credentials", "Benutzer", "Router"]
        long = ["a text of more than two hundred letters " * 6 + "\n" + w for w in ("Password", "PIN", "Key")]
        said = ("%s (home)", "%s / x", "%s (new)", "my %s", "%s no.", "%s, old", "%s 1", "%s:", "x - %s", "%s\nx")
        for n in range(12_000):
            wide = dice.randint(1, 5)
            some = [dice.choice(words) for _ in range(5)] + [""]
            if n % 2:                                    # a label with something else in its cell, or in a long text
                some = [dice.choice(said) % w if dice.random() < .5 else w for w in some + [dice.choice(more), dice.choice(more)] if w]
                some += [dice.choice(long)] if dice.random() < .2 else [""]
            table = [(n + 1, [dice.choice(some) for _ in range(wide)]) for n in range(dice.randint(1, 6))]
            label = dice.choice(("Sheet1", "Sheet1", "Logins", "PINs", "Codes"))
            got = G.clean("a.xls", [child.Table(label, table)])[0]
            if got is None or [list(c) for _n, c in got.rows] != [c for _n, c in table]:
                lost += 1
                self.assertTrue(G.labelled("a.xls", label, [x for _n, cells in table for x in cells if x]), (label, table, got))
        self.assertGreater(lost, 3000)


class TestATableAmongOthers(unittest.TestCase):
    """What stands around it says what it holds, and so does a table before it."""
    PW, SECRET, LOGINS = (True, True, False), (False, True, False), (False, False, True)

    def test_what_lines_say(self):
        for lines, said in (([], set()), (["Beds", "", "As of March"], set()), (["Passwords", "Our passwords"], {self.PW}),
                            (["PINs", "Logins", "Passwords"], {self.PW, self.SECRET, self.LOGINS}), (["Logins of May"], set()),
                            (["a long line of words " * 10 + "passwords"], set()), (["passwords " + "ann@example.org " * 13], set())):
            self.assertEqual(G.headings(iter(lines)), said, lines)

    def test_what_a_table_says(self):
        site = ["Site", "Password"]
        for table, said in ((rows(site, ["shop", "x"]), self.PW), (rows(["Password"]), self.PW), (rows(["Our things"], None, site), self.PW),
                            (rows(["", "Login", ""], ["Site", "User", "Pass"]), self.PW), (rows(["Door", "PIN"], ["a", "4837"]), self.SECRET),
                            (rows(["Router", "WiFi password", "teapot-41"], ["Shed", "a"]), None),       # a value stands beside it
                            (rows(["a", "b"], ["c", "d"], site), None), (rows(["a"], *[["b"]] * 9 + [site]), None), ([], None)):
            self.assertEqual(G.columns(table), {said} if said else set(), table)

    def test_whether_a_table_has_headings_of_its_own(self):
        """`before` counts only for one that surely has none."""
        def left(*cells):
            return G.under(child.Table("", rows(*cells)), set(), {self.PW})
        for cells in ([["Plant", "Beds"], ["leek", "4"], ["chard", "7"]], [["Our garden"], ["Plant", "Sown"], ["leek", "12.03.2026"], ["chard", "1.4.2026"]],
                      [["Item", "Price"], ["rake", "12.50 EUR"], ["hoe", "9.00"], ["pot", ""]], [["Name", "Mail"], ["Ann", "ann@example.org"], ["Bob", "bob@example.org"]],
                      [["Task", "Done"], ["sow", "TRUE"], ["weed", "FALSE"]], [["Page", "Link"], ["a", "https://a.example/x"], ["b", "https://b.example"]]):
            self.assertEqual(left(*cells).rows, rows(*cells))
        for cells in ([["bank", "moonlit"], ["pond", "heron"]], [["bank", "moonlit", "2024"], ["pond", "heron", "2025"], ["shop", "leek", "2026"]],
                      [["Zebra-41x", "a"], ["b", "4"], ["c", "7"]], [["Plant", "Beds"], ["leek", "4"]]):
            self.assertIsNone(left(*cells), cells)
        self.assertEqual(left(["bank"], ["pond"]).rows, rows(["bank"], ["pond"]))              # no second cell in any row
        for over, got in (({self.PW}, rows(["ann", "4837", "Pass", M])), ({self.PW, self.SECRET}, None)):      # each is asked
            table = G.under(child.Table("", rows(["ann", "4837", "Pass", "12.50"])), over)
            self.assertEqual(table and table.rows, got)
        own = left(["Site", "Password"], ["shop", "moonlit"])
        self.assertNotIn("moonlit", repr(own))
        self.assertIn("shop", repr(own))

    def test_a_heading_that_cant_be_read(self):
        """`lost` names it: over something like passwords it counts as their label, and comes back empty."""
        def left(lost, *cells):
            got = G.under(child.Table("t", rows(*cells)), set(), (), lost)
            return got and got.rows
        list_ = ["Site", "Colour", ""], ["shop", "ann", "teapot-41"], ["bank", "bob", "moonlit77"]
        self.assertEqual(left([(1, 2)], *list_), rows(["Site", "Colour"], ["shop", "ann", M], ["bank", "bob", M]))
        self.assertEqual(left([(1, 1)], None, *list_[1:]), [(2, ["shop", "ann", "teapot-41"]), (3, ["bank", "bob", "moonlit77"])])
        self.assertIsNone(left([(1, 2)], None, *list_[1:]))                                    # as "Password" alone over them
        for lost, cells in (([], list_), ([(2, 2)], (["Site", "User", "Part"], ["shop", "ann", ""], ["bank", "bob", "moonlit77"])),
                            ([(1, 1)], (["Plant", ""], ["leek", "four beds"], ["chard", "in March"])),
                            ([(1, 1)], (["Plant", ""], ["leek", "4837"], ["chard", "a@example.org"])), ([(1, 9)], list_)):
            self.assertEqual(left(lost, *cells), rows(*cells))
        far = [["a"]] * 11 + [["Site", ""], ["shop", "teapot-41"]]                             # too far down for one
        self.assertEqual(left([(12, 1)], *far), rows(*far))

    def test_the_label_is_cleaned(self):
        self.assertNotIn("teapot-41", G.under(child.Table("Password: teapot-41", rows(["a"])), set()).label)


class TestTheAnswer(Case):
    def test_length_order_numbers_and_the_input(self):
        tables = [child.Table("A", [(3, ["Thing", "PIN"]), (7, ["safe", "4837"])]), child.Table("B", rows(*export("apple"))),
                  child.Table("C", [])]
        before = repr(tables)
        got = G.clean("x.xlsx", tables)
        self.same(got, [child.Table("A", [(3, ["Thing", "PIN"]), (7, ["safe", M])]), None, child.Table("C", [])])
        self.assertEqual(repr(tables), before)
        self.assertIs(G.READY, True)

    def test_the_mark_is_not_the_secret_scans(self):
        from hayfind import collect, doctor
        self.assertIsNone(collect._TAKEN_OUT.search(M))
        self.assertIsNone(doctor._MARK_RE.search(M))
        self.assertEqual(G._kinds(M), 0)
        again = cleaned(["Thing", "PIN"], ["safe", M])
        self.same(again, [["Thing", "PIN"], ["safe", M]])

    def test_large_and_hostile_tables_end_in_time(self):
        """Work grows with the cells: a million plain ones, and tables of nothing but labels."""
        for name, table in (
                ("plain", [["word %d %d" % (i, k) for k in range(10)] for i in range(30_000)]),
                ("labels", [["Password"] * 10 for _ in range(10_000)]), ("wide", [["PIN"] * 16_000, ["4837"] * 16_000]),
                ("one wide row", [["PIN"] * 16_000] + [["x"]] * 100_000),
                ("many parts", [["PIN %d %d%s" % (i, k, "/a" * 30) for k in range(10)] for i in range(4_000)]),
                ("own values", [["PIN 4837"] * 10] * 10_000), ("long", [["pass word " * 19] * 10] * 10_000)):
            start = time.process_time()
            cleaned(*table)
            self.assertLess(time.process_time() - start, 20, name)

    def test_a_long_run_of_marks_is_read_as_it_is_and_takes_no_time(self):
        rng = random.Random(7)
        signs = [chr(c) for c in (0x300, 0x301, 0x316, 0x323, 0x5b0, 0x5b4, 0x651, 0xe38, 0xe48, 0x3099, 0xad, 0x200b)]
        others = list("aeoU \n.") + [chr(c) for c in (0xe9, 0xf8, 0x1100, 0x344, 0x4e2d, 0xe01, 0xe33, 0x1e69, 0xfb01)]
        with mock.patch.object(G, "MAX_RUN", 5):         # by hand, it is what Python makes of it
            for share in (0, .3, .9, 1):
                for _ in range(200):
                    text = "".join(rng.choice(signs if rng.random() < share else others) for _ in range(rng.randrange(40)))
                    self.assertEqual(G._nfkd(text), unicodedata.normalize("NFKD", text), ascii(text))
        marks = (chr(0x5b4) + chr(0x5b0)) * 300_000
        start = time.process_time()
        self.assertEqual(G._plain("a" + marks), "a" + chr(0x5b0) * 300_000 + chr(0x5b4) * 300_000)
        cleaned(["Thing", "PIN"], ["safe" + marks, "4837"])
        self.assertLess(time.process_time() - start, 20)


if __name__ == "__main__":
    unittest.main()
