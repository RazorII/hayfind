"""tables_guard.py: takes passwords out of a file's tables before their text goes anywhere.

  clean(name, tables) -> tables

`name` is the file's name, or "" where the caller doesn't have it. `tables` is a list of child.Table(label, rows), one
for each sheet, or for each table on a slide: `label` is the sheet's name, `rows` a list of (row number, [cell, ...]),
each cell a str, "" for an empty one, its place in the list its column. The answer is a list just as long, in the same
order: a Table as it may be kept, or None for one that is left out whole. No row is added, moved or given another
number, and nothing that was handed in is changed. child.write calls this with every table a reader gives, and stops
when it raises.

  labelled(name, label, cells) -> bool

Whether one of `cells`, or the file's name or the table's `label`, is a label for a secret, for a reader that can't say
which cells stand under or beside which: legacy.py's web pages with a table in a table.

  headings(lines) -> set, columns(rows, lost) -> set, under(table, over, before, lost) -> Table or None

For a table with others and with text around it, on a slide or a sheet of Numbers, where a heading may stand in any box
and a list may go on in the next table. `headings` is what the lines there say, `columns` what a table's own headings
say of the tables behind it. under() is the table as clean() leaves it under each of them, `before` counted only where
the table doesn't clearly have headings of its own (_headed). `lost` are the cells that couldn't be read, as (row's
number, column from 0): one over something like passwords counts as their label.

The secret scan (redact.py) knows keys by their shape. An ordinary password has none, so only the words around it can
tell. They are looked for here, in English, German, Thai, Hungarian, Spanish, French and Norwegian.

What a cell can be, by its words (_kinds)
  a password's label      Password, WLAN-Passwort, login_password, Mot de passe, PW (not pw)
  another secret's label  a PIN, a card's check number, a one-time code, a door's code, a key, a security question
  an account's label      a user name, an e-mail or web address, an address or account
  a weak word             Code, Key, Clave, Pass: a label only near a word that says what kind of table it is (_weak),
                          or beside what it opens: "Front door | 4837" (_opens)
  "Password changed", "passordbeskyttet" and the like say something about a password and aren't its label (_AFTER).
  In a label of more than MAX_WORDS words, up to MAX_LONG, the secret's word has to be one of the first four or the last
  two. An address in a label doesn't count, and a cell that begins with "/" is a page's place.
  OTP is none with the word Bank directly behind it, which is a bank's name, and NIP none with the ten digits of a
  Polish tax number, unless a word for a code is in the same cell or name: "OTP Bank code" and "NIP 5250001122 code"
  are labels, but the tax number isn't the value (_NO_LABEL). Any other label in the same cell counts.

Header rows are the first HEAD_ROWS rows that hold anything, and the first BLOCK_ROWS after each gap, where another
table may begin. Where two of them could be the header, both count, so the one that takes more out always does.

1. Left out whole
     a table with a password's label and an account's in one header row, or in one column of them (a list on its side),
     or an account's label under a title or in a sheet or file that is called after passwords;
     a table under a title or in a sheet or file that is called after any secret, when its rows have two cells or more
     and none of them holds a secret's label: nothing says which of them are the values (_untold). In a sheet called
     Logins too, when a third of its rows hold something like a password.
   A title in a header row with a wider row somewhere above it stands over a part of a longer list ("Security keys" in
   a price list). It takes only that part: the rows under it up to the next cell alone in its row or the next gap
   (_sections). A label among them says which cells are the values, as in a table of its own.
   Beside an e-mail or web address and nothing else, "Pass" and "Clave" take only their column, and "Code" and "Key"
   nothing. A pass may be a ticket or a mark, a "clave" or a code a product's number, and lists of people with their
   addresses are common. Beside a user's name they still take the whole table, as a strong label does.
2. Elsewhere MARK takes the place of
     every cell under a secret's label in a header row, to the table's end, and under the empty cells right of it, over
     which it may have been merged;
     the cell beside a secret's label anywhere, every cell beside one that begins its row, more numbers after the first,
     and what stands right of a label merged over several rows, in the next LOOK of them;
     the cell under one in any other row, and those below it that look like values, or are one word where nothing
     stands beside the label (_run).
   A label in a row of data takes no column: one with a date or an amount in it and in the next row, or with the same
   text as the next row in a column (_data). There a payment with a card's PIN, a task and a song lose what stands
   beside the label. A date or an amount there stays, but a date only where something else too says that the row is
   data, and neither of them beside a plain "Password". The one word under it goes too where only a text says it's data.
   Whether a label stands above or beside its value can't always be told. Then both go, a harmless header among them.
   Only where the cells themselves settle it does one stay (_over, _beside_only, and _in_a_text: a label in a column of
   sentences is a topic). So does the column under one entry of a list of short texts, "Set new wifi password" in things
   to do (_in_a_list). Under any other label several words without a full stop or a comma may be a passphrase, and go.
3. A value in one cell with its label goes, and the label stays (_own), in every cell and in a sheet's name:
     behind a secret's label and a colon or equals sign, all up to the next such label or the line's end, or the next
     line where nothing follows on the label's own, and more codes on the lines after it. A weak word counts only so,
     and beside another label in its cell or where the table makes it one (_weak);
     without a sign, only what looks like a value: a word with a digit, or with a sign inside, up to four words on
     ("PIN 4837", "password for the safe: zebra-41"). No date, time or number of one or two digits, and a
     year only behind a PIN or a code.
   Such a cell is no label for the cells around it any more, unless they or its place say it's a heading (_heading), or
   what it holds is hardly the value: "Password Office365", "Password account 4711" (_still).

What can't be recognised: a list without headings or a title, a heading in other words ("Access", "Credentials"), a
password that stands before or above its label, one of letters alone behind its label with no colon or equals sign
("password moonlit", "Password - moonlit") or in a sheet's name, one word of several on the lines under "Passwords:",
the second of two cells of letters beside a label that isn't the first in its row, a password beside "Code" or "Key"
where only an e-mail or web address is with them, and a password in rows that look like data:
  a heading "Password" lower down, where its row and the next share another text;
  a label and its value in rows by turns, each with a date: "2026-05-01 | Shop PIN", "2026-05-02 | moonlit";
  a value further right than the next cell: "Date | Netflix password | 15.99 | moonlit";
  under a label merged over several rows, what comes after an empty one of them, or after the next LOOK;
  under a title inside a longer list, what comes after the next gap or the next cell alone in its row; and right of
  the title's own column everything, where the title is in no header row (no gap before it, below the first HEAD_ROWS);
  passphrases of plain words under a label that looks like an entry in a list of short texts.
In doubt more goes: a sentence with a colon behind such a word ("How to pick a password: use three words") loses what
follows.
No message here ever quotes a cell.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import bisect
import functools
import re
import unicodedata

READY = True                        # what switches the kinds of file on that can hold tables (kinds.is_on)

# What a value is replaced by. Not redact.py's "[redacted: ...]": collect and doctor count and skip those as the secret
# scan's. Without the word password, or a search for it would find every row that lost one.
MARK = "[left out]"

HEAD_ROWS = 10
BLOCK_ROWS = 3
MAX_CELL = 200                      # a longer cell is no label
MAX_FIRST = 80                      # of a cell longer than this only the first part counts: it's a text
MAX_WORDS = 6                       # in one part of a label
MAX_LONG = 14                       # in one that has a secret's word near one of its ends
SLICE = 20_000                      # characters of a long cell looked at together
LOOK = 20                           # how many filled cells under a label say what kind of column it is

# ------------------------------------------------------------------ the words

# Thai, as escapes, with what each means. The lists that use them are below.
_TH_PASSWORD = (
    "\u0e23\u0e2b\u0e31\u0e2a\u0e1c\u0e48\u0e32\u0e19, "  # password
    "\u0e1e\u0e32\u0e2a\u0e40\u0e27\u0e34\u0e23\u0e4c\u0e14, "  # password, as it sounds
    "\u0e1e\u0e32\u0e2a\u0e40\u0e27\u0e34\u0e14, "  # the same, misspelled
    "\u0e23\u0e2b\u0e31\u0e2a\u0e40\u0e02\u0e49\u0e32\u0e2a\u0e39\u0e48\u0e23\u0e30\u0e1a\u0e1a, "  # login code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e40\u0e02\u0e49\u0e32\u0e23\u0e30\u0e1a\u0e1a, "  # login code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e40\u0e02\u0e49\u0e32\u0e43\u0e0a\u0e49\u0e07\u0e32\u0e19, "  # access code
    "\u0e1e\u0e32\u0e2a\u0e40\u0e27\u0e34\u0e23\u0e4c\u0e04, "  # password
    "\u0e02\u0e49\u0e2d\u0e21\u0e39\u0e25\u0e40\u0e02\u0e49\u0e32\u0e2a\u0e39\u0e48\u0e23\u0e30\u0e1a\u0e1a"  # login data
)
_TH_SECRET = (
    "\u0e23\u0e2b\u0e31\u0e2a\u0e43\u0e0a\u0e49\u0e04\u0e23\u0e31\u0e49\u0e07\u0e40\u0e14\u0e35\u0e22\u0e27, "  # one-time code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e41\u0e1a\u0e1a\u0e43\u0e0a\u0e49\u0e04\u0e23\u0e31\u0e49\u0e07\u0e40\u0e14\u0e35\u0e22\u0e27, "  # one-time code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e22\u0e37\u0e19\u0e22\u0e31\u0e19, "  # confirmation code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e15\u0e23\u0e27\u0e08\u0e2a\u0e2d\u0e1a\u0e22\u0e37\u0e19\u0e22\u0e31\u0e19, "  # verification code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e01\u0e32\u0e23\u0e15\u0e23\u0e27\u0e08\u0e2a\u0e2d\u0e1a\u0e22\u0e37\u0e19\u0e22\u0e31\u0e19, "  # verification code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e04\u0e27\u0e32\u0e21\u0e1b\u0e25\u0e2d\u0e14\u0e20\u0e31\u0e22, "  # security code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e40\u0e02\u0e49\u0e32\u0e16\u0e36\u0e07, "  # access code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e01\u0e32\u0e23\u0e40\u0e02\u0e49\u0e32\u0e16\u0e36\u0e07, "  # access code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e01\u0e39\u0e49\u0e04\u0e37\u0e19, "  # recovery code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e01\u0e32\u0e23\u0e01\u0e39\u0e49\u0e04\u0e37\u0e19, "  # recovery code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e2a\u0e33\u0e23\u0e2d\u0e07, "  # backup code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e25\u0e31\u0e1a, "  # secret code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e1b\u0e23\u0e30\u0e15\u0e39, "  # door code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e40\u0e02\u0e49\u0e32\u0e1a\u0e49\u0e32\u0e19, "  # house code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e1b\u0e25\u0e14\u0e25\u0e47\u0e2d\u0e01, "  # unlock code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e25\u0e47\u0e2d\u0e01, "  # lock code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e15\u0e39\u0e49\u0e40\u0e0b\u0e1f, "  # safe code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e44\u0e27\u0e44\u0e1f, "  # wifi code
    "\u0e23\u0e2b\u0e31\u0e2a wifi, "  # wifi code
    "\u0e01\u0e38\u0e0d\u0e41\u0e08\u0e2a\u0e48\u0e27\u0e19\u0e15\u0e31\u0e27, "  # private key
    "\u0e01\u0e38\u0e0d\u0e41\u0e08\u0e25\u0e31\u0e1a, "  # secret key
    "\u0e01\u0e38\u0e0d\u0e41\u0e08\u0e40\u0e02\u0e49\u0e32\u0e23\u0e2b\u0e31\u0e2a, "  # encryption key
    "\u0e04\u0e35\u0e22\u0e4c\u0e25\u0e31\u0e1a, "  # secret key
    "\u0e04\u0e35\u0e22\u0e4c\u0e2a\u0e48\u0e27\u0e19\u0e15\u0e31\u0e27, "  # private key
    "\u0e04\u0e35\u0e22\u0e4c\u0e40\u0e02\u0e49\u0e32\u0e23\u0e2b\u0e31\u0e2a, "  # encryption key
    "\u0e23\u0e2b\u0e31\u0e2a\u0e25\u0e47\u0e2d\u0e04, "  # lock code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e1b\u0e25\u0e14\u0e25\u0e47\u0e2d\u0e04, "  # unlock code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e15\u0e39\u0e49\u0e19\u0e34\u0e23\u0e20\u0e31\u0e22, "  # safe code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e2a\u0e31\u0e0d\u0e0d\u0e32\u0e13\u0e01\u0e31\u0e19\u0e02\u0e42\u0e21\u0e22, "  # burglar alarm code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e01\u0e31\u0e19\u0e02\u0e42\u0e21\u0e22, "  # burglar alarm code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e01\u0e38\u0e0d\u0e41\u0e08, "  # padlock or key code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e23\u0e31\u0e49\u0e27, "  # gate code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e44\u0e27\u0e1f\u0e32\u0e22, "  # wifi code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e42\u0e2d\u0e17\u0e35\u0e1e\u0e35, "  # one-time code
    "\u0e04\u0e35\u0e22\u0e4c api"  # api key
)
_TH_QUESTION = (
    "\u0e04\u0e33\u0e16\u0e32\u0e21\u0e04\u0e27\u0e32\u0e21\u0e1b\u0e25\u0e2d\u0e14\u0e20\u0e31\u0e22, "  # security question
    "\u0e04\u0e33\u0e16\u0e32\u0e21\u0e40\u0e1e\u0e37\u0e48\u0e2d\u0e04\u0e27\u0e32\u0e21\u0e1b\u0e25\u0e2d\u0e14\u0e20\u0e31\u0e22, "  # security question
    "\u0e04\u0e33\u0e16\u0e32\u0e21\u0e25\u0e31\u0e1a"  # secret question
)
_TH_NUMBER = (
    "\u0e23\u0e2b\u0e31\u0e2a pin, "  # pin code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e1e\u0e34\u0e19, "  # pin code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e40\u0e2d\u0e17\u0e35\u0e40\u0e2d\u0e47\u0e21, "  # ATM code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e1a\u0e31\u0e15\u0e23\u0e40\u0e04\u0e23\u0e14\u0e34\u0e15, "  # credit card code
    "\u0e23\u0e2b\u0e31\u0e2a\u0e1a\u0e31\u0e15\u0e23\u0e40\u0e2d\u0e17\u0e35\u0e40\u0e2d\u0e47\u0e21, "  # ATM card code
    "\u0e1e\u0e34\u0e19\u0e42\u0e04\u0e49\u0e14, "  # pin code
    "\u0e23\u0e2b\u0e31\u0e2a puk"  # puk code
)
_TH_USER = (
    "\u0e0a\u0e37\u0e48\u0e2d\u0e1c\u0e39\u0e49\u0e43\u0e0a\u0e49, "  # user name
    "\u0e0a\u0e37\u0e48\u0e2d\u0e40\u0e02\u0e49\u0e32\u0e2a\u0e39\u0e48\u0e23\u0e30\u0e1a\u0e1a, "  # login name
    "\u0e1a\u0e31\u0e0d\u0e0a\u0e35\u0e1c\u0e39\u0e49\u0e43\u0e0a\u0e49, "  # user account
    "\u0e22\u0e39\u0e2a\u0e40\u0e0b\u0e2d\u0e23\u0e4c, "  # user, as it sounds
    "\u0e22\u0e39\u0e40\u0e0b\u0e2d\u0e23\u0e4c"  # the same
)
_TH_PASSWORD_WEAK = "\u0e23\u0e2b\u0e31\u0e2a"  # code
_TH_SECRET_WEAK = (
    "\u0e01\u0e38\u0e0d\u0e41\u0e08, "  # key
    "\u0e04\u0e35\u0e22\u0e4c"  # key, as it sounds
)
_TH_ANSWER_WEAK = "\u0e04\u0e33\u0e15\u0e2d\u0e1a"  # answer
_TH_LOGIN = (
    "\u0e25\u0e47\u0e2d\u0e01\u0e2d\u0e34\u0e19, "  # login
    "\u0e25\u0e47\u0e2d\u0e04\u0e2d\u0e34\u0e19, "  # login
)
_TH_USER_ALONE = (
    "\u0e1c\u0e39\u0e49\u0e43\u0e0a\u0e49, "  # user
    + _TH_LOGIN +
    "\u0e44\u0e2d\u0e14\u0e35"  # id, as it sounds
)
_TH_WEB_ALONE = (
    "\u0e2d\u0e35\u0e40\u0e21\u0e25, "  # email
    "\u0e2d\u0e35\u0e40\u0e21\u0e25\u0e4c, "  # email
    "\u0e17\u0e35\u0e48\u0e2d\u0e22\u0e39\u0e48\u0e2d\u0e35\u0e40\u0e21\u0e25, "  # email address
    "\u0e40\u0e27\u0e47\u0e1a\u0e44\u0e0b\u0e15\u0e4c, "  # website
    "\u0e40\u0e27\u0e47\u0e1a"  # web
)
_TH_ADDRESS_ALONE = (
    "\u0e17\u0e35\u0e48\u0e2d\u0e22\u0e39\u0e48, "  # address
    "\u0e1a\u0e31\u0e0d\u0e0a\u0e35, "  # account
    "\u0e0a\u0e37\u0e48\u0e2d\u0e1a\u0e31\u0e0d\u0e0a\u0e35"  # account name
)
_TH_ABOUT = (
    "\u0e40\u0e1b\u0e25\u0e35\u0e48\u0e22\u0e19, "  # change
    "\u0e2b\u0e21\u0e14\u0e2d\u0e32\u0e22\u0e38, "  # expire
    "\u0e19\u0e42\u0e22\u0e1a\u0e32\u0e22, "  # policy
    "\u0e27\u0e31\u0e19\u0e17\u0e35\u0e48, "  # date
    "\u0e1b\u0e49\u0e2d\u0e07\u0e01\u0e31\u0e19\u0e14\u0e49\u0e27\u0e22, "  # protected with
    "\u0e15\u0e49\u0e2d\u0e07\u0e43\u0e0a\u0e49, "  # required
    "\u0e23\u0e35\u0e40\u0e0b\u0e47\u0e15, "  # reset
    "\u0e04\u0e27\u0e32\u0e21\u0e22\u0e32\u0e27, "  # length
    "\u0e04\u0e27\u0e32\u0e21\u0e22\u0e32\u0e01, "  # difficulty
    "\u0e02\u0e49\u0e2d\u0e01\u0e33\u0e2b\u0e19\u0e14, "  # requirements
    "\u0e25\u0e37\u0e21, "  # forgotten
    "\u0e15\u0e31\u0e27\u0e2a\u0e23\u0e49\u0e32\u0e07"  # generator
)

# What a file may be called that holds passwords and nothing else, for denylist.just_passwords. No codes: a list of
# them has another name. FILE_COPIES says that it's a copy, also written together with the word behind it.
FILE_NAMES = _TH_PASSWORD + ", " + _TH_LOGIN + (
    "\u0e01\u0e32\u0e23\u0e40\u0e02\u0e49\u0e32\u0e2a\u0e39\u0e48\u0e23\u0e30\u0e1a\u0e1a, "  # login
    "\u0e04\u0e27\u0e32\u0e21\u0e25\u0e31\u0e1a, "  # secret
    "\u0e02\u0e49\u0e2d\u0e21\u0e39\u0e25\u0e1b\u0e23\u0e30\u0e08\u0e33\u0e15\u0e31\u0e27"  # credentials
)
FILE_COPIES = (
    "\u0e2a\u0e33\u0e40\u0e19\u0e32"  # copy
)

# One word or phrase each, as it's written; _forms makes the spellings without accents. How they are matched: _Words.
# "^" before one: only at a word's beginning ("portkode", not "transportkode").
_PASSWORD = {
    "en": "password, passwords, pass word, pasword, passcode, passphrase, codeword, memorable word, login data, "
          "login details, sign-in details, access data",
    "de": "Passwort, Passwörter, Kennwort, Kennwörter, Zugangsdaten, Anmeldedaten, Logindaten, Losungswort",
    "th": _TH_PASSWORD,
    "hu": "jelszó, jelszav, jelmondat, belépési adat, bejelentkezési adat, hozzáférési adat",
    "es": "contraseña, contrasea, clave de acceso, clave secreta, clave personal, clave de usuario, "
          "palabra de paso, datos de acceso",
    "fr": "mot de passe, mots de passe, phrase de passe, phrase secrète, données de connexion",
    "no": "passord, passfrase",
}
# Whole words only. The last two are what's left where a letter with an accent was lost.
_PASSWORD_ALONE = "pwd, passwd, passw, pword, kennw, mdp, contrase, jelsz"
_PASSWORD_WEAK = ("pass, pw, clave, claves, " + _TH_PASSWORD_WEAK)

_SECRET = {
    "en": "one-time code, verification code, authentication code, security code, access code, entry code, door code, "
          "gate code, alarm code, lock code, unlock code, safe code, keypad code, garage code, wifi code, reset code, "
          "recovery code, recovery key, recovery phrase, seed phrase, backup code, backup key, 2fa code, 2fa secret, "
          "2fa key, setup key, authenticator key, otpauth, security answer, secret answer, api key, access key, "
          "secret key, private key, encryption key, security key, network key, wifi key, wpa key, client secret, "
          "api secret, app secret, api token, access token, auth token, building code, entrance code, lockbox code, "
          "key box code, padlock code, lock combination, safe combination",
    "de": "Einmalcode, Sicherheitscode, Zugangscode, Zugriffscode, Zutrittscode, Bestätigungscode, Verifizierungscode, "
          "Wiederherstellungscode, Wiederherstellungsschlüssel, Türcode, ^Torcode, Schlosscode, Entsperrcode, "
          "Tresorcode, Geheimcode, WLAN-Code, API-Schlüssel, Zugriffsschlüssel, privater Schlüssel, "
          "Zahlenkombination, geheimer Schlüssel, Sicherheitsschlüssel, Netzwerkschlüssel, "
          "WLAN-Schlüssel, WPA-Schlüssel",
    "th": _TH_SECRET,
    "hu": "egyszer használatos kód, egyszeri kód, ellenőrző kód, biztonsági kód, hozzáférési kód, belépési kód, "
          "belépőkód, helyreállítási kód, helyreállítási kulcs, tartalék kód, titkos kód, feloldókód, wifi kód, "
          "kapukód, ajtókód, riasztókód, széfkód, api kulcs, titkos kulcs, privát kulcs, hozzáférési kulcs, "
          "biztonsági kulcs, hálózati kulcs, titkosítási kulcs",
    "es": "código de un solo uso, código de uso único, código de verificación, código de seguridad, cód. seguridad, "
          "código de acceso, código de recuperación, código de respaldo, código de puerta, código de la puerta, "
          "código de alarma, código de la alarma, código de desbloqueo, código secreto, código wifi, clave api, "
          "clave de api, clave privada, clave de cifrado, clave de red, clave de la red, clave wpa, clave wep, "
          "clave de seguridad, clave de recuperación, clave wifi, clave del wifi, token de acceso, "
          "combinación caja fuerte, combinación de la caja fuerte",
    "fr": "code à usage unique, code de vérification, code de validation, code de sécurité, code d'accès, "
          "code de récupération, code de secours, code de porte, code porte, digicode, code alarme, "
          "code de l'alarme, code immeuble, code portail, code du portail, code du coffre, "
          "code boîte à clés, code de la boîte à clés, code de déverrouillage, code secret, code confidentiel, "
          "code wifi, cryptogramme, clé api, "
          "clé d'api, clé wifi, clé wpa, clé réseau, clé privée, clé secrète, clé d'accès, clé de chiffrement, "
          "clé de sécurité, clé de récupération, clé de secours, jeton d'accès",
    "no": "engangskode, eingongskode, eingongskodar, sikkerhetskode, tryggleikskode, tilgangskode, adgangskode, "
          "verifiseringskode, gjenopprettingskode, gjenopprettingsnøkkel, gjenopprettingsnykel, reservekode, "
          "backupkode, API-nøkkel, API-nøkler, API-nykel, "
          "tilgangsnøkkel, tilgangsnykel, krypteringsnøkkel, krypteringsnykel, privat nøkkel, privat nykel, "
          "sikkerhetsnøkkel, sikkerhetsnykel, tryggleiksnykel, klienthemmelighet, nettverksnøkkel, nettverksnykel, "
          "wifi-kode, dørkode, ^portkode, alarmkode, låsekode, safekode, nøkkelbokskode",
}
_SECRET_ALONE = "otp, totp, hotp"
_SECRET_WEAK = ("code, codes, key, keys, secret, secrets, token, tokens, credentials, 2fa, mfa, Schlüssel, "
    "Geheimnis, kód, kulcs, titok, código, secreto, credenciales, clé, kode, koder, kodar, nøkkel, "
    "nøkler, nykel, nyklar, hemmelighet, løyndom, combination, Kombination, combinación, combinaison, "
    + _TH_SECRET_WEAK)
_QUESTION = {
    "en": "security question, secret question",
    "de": "Sicherheitsfrage, Geheimfrage",
    "th": _TH_QUESTION,
    "hu": "biztonsági kérdés, titkos kérdés",
    "es": "pregunta de seguridad, pregunta secreta",
    "fr": "question de sécurité, question secrète",
    "no": "sikkerhetsspørsmål, hemmelig spørsmål, tryggleiksspørsmål",
}
# Which of the weak words are no keys and may open something. Beside one of _PLACES they do.
_CODE = ("code, codes, kód, código, códigos, clave, claves, kode, koder, pass, pw, combination, "
         "Kombination, combinación, combinaison, " + _TH_PASSWORD_WEAK)
_PLACES = ("door, gate, garage, alarm, lock, lockbox, padlock, safe, shed, voicemail, atm, router, netflix, Tür, "
           "Haustür, Tor, Schloss, Tresor, Alarmanlage, puerta, portón, caja fuerte, cajero, "
           "candado, alarma, porte, portail, "
           "immeuble, coffre, alarme, dør, låve, garasje, bod, kapu, ajtó, garázs, riasztó, széf, lakat, "
           "visa, mastercard, amex, cb, carte bancaire, banco")
_WIFI = "wifi, wlan, ssid"
_ANSWER_WEAK = ("answer, answers, Antwort, válasz, respuesta, réponse, svar, " + _TH_ANSWER_WEAK)

# Numbers that always hold a digit, so the cells around such a label can say which of them is its value
_NUMBER = {
    "en": "^pin code, ^puk code, pin number, card verification, card check number",
    "de": "Geheimzahl, Geheimnummer, Prüfziffer, TAN-Liste, TAN-Nummer, Kartenprüfnummer, Kartenprüfziffer, "
          "^PIN-Nummer",
    "th": _TH_NUMBER,
    "hu": "^PIN-kód, ^PUK-kód",
    "es": "código pin, código puk, número pin",
    "fr": "code pin, code puk, numéro pin",
    "no": "^pinkode, ^pukkode",
}
_NUMBER_ALONE = "puk, cvv, cvc, nip"
# PIN is a word of its own only: alone, in capitals, or beside nothing but these.
_BESIDE_PIN = frozenset(
    "card cards sim esim nr no num number nummer code bank debit credit atm ec visa mastercard amex phone mobile app "
    "door gate garage alarm safe login voicemail netflix ipad iphone tablet laptop is for the our your old new my "
    "karte karten handy telefon tuer konto alt neu altes neues tarjeta carte kort "
    "bankkort mobil telefono telephone kartya bankkartya szam ny gammel \u0e1a\u0e31\u0e15\u0e23".split())

_USER = {                           # whole words, so also inside a longer one
    "en": "username, user name, login name",
    "de": "Benutzername, Nutzername, Anmeldename, Benutzerkennung",
    "th": _TH_USER,
    "hu": "felhasználónév, felhasználói név, felhasználói azonosító, bejelentkezési név, belépési név",
    "es": "nombre de usuario, nombre usuario",
    "fr": "nom d'utilisateur, nom de l'utilisateur, nom utilisateur, identifiant",
    "no": "brukernavn, brukarnamn, påloggingsnavn, påloggingsnamn, innloggingsnavn, innloggingsnamn",
}
_USER_ALONE = ("user, users, user id, login, logins, login id, logon, Benutzer, Nutzer, Benutzer-ID, Kennung, "
    "felhasználó, usuario, usuarios, utilisateur, bruker, brukar, bruker-ID, brukar-ID, pålogging, "
    "innlogging, " + _TH_USER_ALONE)
_WEB_ALONE = ("email, mail, email address, mail address, url, urls, uri, website, web address, E-Mail-Adresse, "
    "Mailadresse, Webseite, Webadresse, e-mail cím, webcím, weboldal, webhely, correo, "
    "correo electrónico, dirección de correo, dirección web, sitio web, página web, courriel, "
    "adresse mail, site web, adresse web, e-post, e-postadresse, nettsted, nettstad, nettside, "
    "nettadresse, " + _TH_WEB_ALONE)
_ADDRESS_ALONE = ("address, addresses, Adresse, Adressen, cím, dirección, account, accounts, account name, Konto, "
    "fiók, fióknév, cuenta, compte, kontonavn, " + _TH_ADDRESS_ALONE)

# Behind a secret's word, or glued to it: this is about the password. "*": any word that begins so.
_AFTER = {
    "en": "protect*, change, changed, changes, expir*, expiry, policy, policies, strength, length, requir*, rule, "
          "rules, manager, managers, generator, reset, resets, updated, modified, status, age, date, count, "
          "quality, score",
    "de": "geschützt*, schutz, geändert*, ändern, änderung*, abgelaufen, ablauf*, richtlinie*, stärke, länge, pflicht, "
          "erforderlich, zurückgesetzt, zurücksetz*, rücksetz*, regel, regeln, regelung*, "
          "anforderung*, vergessen, wechsel*, datum",
    "hu": "védett*, védelem, módos*, változ*, lejár*, házirend*, szabály*, erősség*, hossz*, szükséges*, kezelő*, "
          "generátor*, visszaállít*, követelmény*, dátum*, állapot*",
    "es": "cambiad*, modificad*, caduc*, expirad*, requerid*, obligatori*, actualizad*",
    "fr": "modifié*, changé*, expiré*, requis*, obligatoire*, oublié*",
    "no": "beskytt*, verna, endret, endra, endring*, endres, endrast, utløp*, krav*, krev*, regl*, "
          "retningslinje*, styrke*, lengd*, behandl*, nullstill*, dato, glemt",
}
# These two are about it only alone: "Password manager account" has one of its own
_ALONE_ONLY = frozenset(("status", "manager"))
_A_THING = frozenset("page site website portal seite account konto cuenta compte login pin".split())
_CHANGE = frozenset(("change", "changed", "andern", "aendern"))
_NOT = frozenset(("not", "never", "nicht", "nie"))
# Before it, in the languages that put it there
_BEFORE = {
    "en": "date, expiry",
    "de": "Änderung, Ablauf, Ablaufdatum, Wechsel",
    "es": "fecha, cambio, cambios, caducidad, vencimiento, política*, pautas, requisitos, protegid*, restablecimiento, "
          "gestor, generador, longitud, fortaleza",
    "fr": "changement*, modification*, expiration, politique*, règles, exigences, réinitialisation*, gestionnaire*, "
          "générateur*, protégé*, longueur",
    "no": "endring, utløp*, nullstilling, beskytt*, dato",
}
# Thai has no blanks: anywhere in that part of the label
_ABOUT_TH = _TH_ABOUT
_AND = frozenset("and und og y e et es or oder o ou eller vagy și \u0e41\u0e25\u0e30 \u0e2b\u0e23\u0e37\u0e2d".split())

# ------------------------------------------------------------------ one spelling for all

_LETTER = "[^\\W_]|[\u0e31\u0e34-\u0e3a\u0e47-\u0e4e]"     # Thai's vowels and tones above and below belong to the word
# Whole runs of each at a time: letter by letter, a long word without a blank took hundreds of megabytes
_WORD = re.compile("(?:%s+)+" % _LETTER.replace("|", "+|"))
_CAMEL = re.compile("(?<=[a-z])(?=[A-Z])")
_SCRIPT = re.compile("(?<=[a-zA-Z0-9])(?=[\u0e01-\u0e4e])|(?<=[\u0e01-\u0e4e])(?=[a-zA-Z0-9])")
_NORDIC = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "Ae"})
_TWO = (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("å", "aa"), ("ø", "oe"))    # how German and Norwegian do without them


_FOREIGN = re.compile("[^\x00-\x7f]+")
MAX_RUN = 1000                                           # characters


def _nfkd(s):
    """NFKD. In a long run without an ASCII character the combining marks are put in their order here: Python's own way
    takes a time that grows with the square of how many come in a row."""
    if len(s) <= MAX_RUN:
        return unicodedata.normalize("NFKD", s)
    out, i = [], 0
    for m in _FOREIGN.finditer(s):
        if m.end() - m.start() > MAX_RUN:
            out += [unicodedata.normalize("NFKD", s[i:m.start()])] + _in_order(m.group())
            i = m.end()
    return "".join(out + [unicodedata.normalize("NFKD", s[i:])])


def _in_order(s):
    out, marks = [], []
    for c in "".join(unicodedata.normalize("NFKD", c) for c in s):
        if unicodedata.combining(c):
            marks.append(c)
        else:
            out += sorted(marks, key=unicodedata.combining) + [c]
            marks = []
    return out + sorted(marks, key=unicodedata.combining)


def _plain(s):
    """A text without accents and invisible characters, its composed and decomposed forms alike, in the case it has."""
    if s.isascii():
        return s
    s = _nfkd(s).translate(_NORDIC)
    return "".join(c for c in s if not "\u0300" <= c <= "\u036f" and unicodedata.category(c) != "Cf")


def _words(s):
    """The words of a text as every compare here uses them: "Login_Password", "loginPassword" and "LOGIN PASSWORD" give
    the same two."""
    s = _CAMEL.sub(" ", _plain(s))
    if not s.isascii():
        s = _SCRIPT.sub(" ", s)
    return _WORD.findall(s.casefold())


def _forms(w):
    """The spellings of one word of the lists, its blanks and hyphens gone: "Türcode" is turcode and tuercode."""
    low = unicodedata.normalize("NFC", w).lower()
    two = low
    for a, b in _TWO:
        two = two.replace(a, b)
    first, blank, rest = low.partition(" ")
    more = first + "s" + rest if blank else low          # códigos de acceso, clés privées
    return {"".join(_words(x)) for x in (low, two, more)}


def _listed(*lists):
    """The words of the lists above, one by one."""
    for x in lists:
        for text in (x.values() if isinstance(x, dict) else (x,)):
            for w in text.split(","):
                yield w.strip()


def _whole(*lists):
    return frozenset(f for w in _listed(*lists) for f in _forms(w))


class _Words(object):
    """Words looked for in a label's words put together, so blanks and hyphens don't count. One is found inside a single
    longer word (epostpassord, Passwortliste), or over several when it begins and ends where words do, but for one of
    ENDINGS (security codes)."""

    ENDINGS = ("s", "n", "r", "ne", "ok", "ja")          # not "er", or "boarding pass order" would be a passord

    def __init__(self, *lists):
        self.begins = frozenset(f for w in _listed(*lists) if w.startswith("^") for f in _forms(w[1:]))
        self.all = tuple(sorted(self.begins | _whole(*[w for w in _listed(*lists) if not w.startswith("^")]), key=len))

    def find(self, flat, edges):
        """Yields (start, end) of each in `flat`, whose words begin and end at `edges`."""
        for w in self.all:
            i = flat.find(w)
            while i >= 0:
                j = i + len(w)
                if (i in edges and (j in edges or any(
                        flat.startswith(e, j) and j + len(e) in edges for e in self.ENDINGS))) or (
                        not any(i < e < j for e in edges) and (i in edges or w not in self.begins)):
                    yield i, j
                i = flat.find(w, i + 1)


class _About(object):
    """Words that say that a label is about a password."""

    def __init__(self, lists):
        words = list(_listed(lists))
        self.whole = _whole(*[w for w in words if not w.endswith("*")])
        self.begin = tuple(_whole(*[w for w in words if w.endswith("*")]))

    def has(self, word):
        return word in self.whole or word.startswith(self.begin)


# WIFI: "WLAN", "SSID"; TAN: that word in capitals; GUESSED: a password's label only by the address beside it
(PASSWORD, NUMBER, SECRET, QUESTION, USER, WEB, ADDRESS, WEAK_PASSWORD, WEAK_SECRET, WEAK_ANSWER, BARE, ONLY, WIFI, TAN,
 GUESSED) = (1 << n for n in range(15))
STRONG = PASSWORD | NUMBER | SECRET | QUESTION
ACCOUNT = USER | WEB | ADDRESS

_INSIDE = ((PASSWORD, _Words(_PASSWORD)), (SECRET, _Words(_SECRET)), (NUMBER, _Words(_NUMBER)),
           (QUESTION, _Words(_QUESTION)))
_ALONE = ((PASSWORD, _whole(_PASSWORD_ALONE)), (SECRET, _whole(_SECRET_ALONE)), (NUMBER, _whole(_NUMBER_ALONE)))
_WEAK = ((WEAK_PASSWORD, _whole(_PASSWORD_WEAK)), (WEAK_SECRET, _whole(_SECRET_WEAK)),
         (WEAK_ANSWER, _whole(_ANSWER_WEAK)))
_NAMES = _Words(_USER)
_CODES, _WIFIS = _whole(_CODE), _whole(_WIFI)
# The Thai places are what's left of the codes above
_TH_CODE = min(_whole(_TH_PASSWORD_WEAK))
_TH_PLACES = tuple(w[len(_TH_CODE):] for w in _whole(_TH_SECRET) if w.startswith(_TH_CODE) and not w[-1].isascii())
_PLACE = _whole(_PLACES)
_RUNS = ((USER, _whole(_USER_ALONE)), (WEB, _whole(_WEB_ALONE)), (ADDRESS, _whole(_ADDRESS_ALONE)))
_BEHIND, _FRONT = _About(_AFTER), _About(_BEFORE)
_THAI = tuple(_whole(_ABOUT_TH))
_PLAIN_LABELS = frozenset().union(*[w.all for _k, w in _INSIDE], *[w for _k, w in _ALONE + _RUNS],
                                  _NAMES.all, ("pin", "pins"))


def _shortest(words):
    """The words none of the others is a part of: a text without any of them holds none of all."""
    out = []
    for w in sorted(words, key=len):
        if not any(x in w for x in out):
            out.append(w)
    return tuple(out)


_ANY_STRONG = _shortest(frozenset().union(*[w.all for _k, w in _INSIDE], *[w for _k, w in _ALONE], ("pin",)))
_ALL_WEAK = frozenset().union(*[w for _k, w in _WEAK])
_ANY_WEAK = _shortest(_ALL_WEAK)
_SOME_WEAK = re.compile("|".join(map(re.escape, _shortest(_ALL_WEAK | _WIFIS))))
WEAK = WEAK_PASSWORD | WEAK_SECRET | WEAK_ANSWER

# ------------------------------------------------------------------ what one cell is

_PARTS = re.compile("[()\\[\\]{},;:/|+&*=\uff1a\uff1d\n\r\t]|\\s[-\u2013\u2014]\\s")
_CAPITALS = re.compile("(?<![A-Za-z0-9])(?:PIN(?=s?(?![A-Za-z0-9]))|P[Ww](?![A-Za-z0-9])|TAN(?=[Ss]?(?![A-Za-z0-9])))")
_SIGNS = frozenset("!#$%^&*?+=~<>")     # what a password may hold and a heading seldom does
_NOT_ALNUM = re.compile("[\\W_]+")


def _about(flat, i, j, words, edges):
    """Whether the words around flat[i:j] say that this is about the password."""
    if any(t in flat[:i] or t in flat[j:] for t in _THAI):
        return True
    at = 0
    for n, w in enumerate(words):
        end = at + len(w)
        if end <= i and _FRONT.has(w):
            return True
        if at >= j and _BEHIND.has(w) and not (w in _CHANGE and n and words[n - 1] in _NOT) and not (
                w in _ALONE_ONLY and n + 1 < len(words) and words[n + 1] in _A_THING):
            return True
        if at < j < end:                                 # a compound: Passwortänderung, passordets, jelszómódosítás
            rest = w[j - at:]
            if _BEHIND.has(rest) or rest[:1] == "s" and _BEHIND.has(rest[1:]):
                return True
        at = end
    return False


def _place(words):
    """Whether a few words name something that a code opens: "Garage door", "Caja fuerte"."""
    return any("".join(words[a:]) in _PLACE or "".join(words[a:]) in _TH_PLACES for a in range(len(words)))


def _coded(words):
    """Whether they are a code and what it opens: "Code Haustür", "Clave del cajero"."""
    if len(words) == 1:
        return words[0].startswith(_TH_CODE) and any(p in words[0] for p in _TH_PLACES)
    return any(w in _CODES for w in words) and any(
        "".join(words[a:z]) in _PLACE for a in range(len(words)) for z in range(a + 1, min(a + 2, len(words)) + 1))


@functools.lru_cache(maxsize=10_000)
def _part(text):
    """What one part of a label says."""
    # One number is as good as another, so "item 17" and "item 18" are looked at once
    words = tuple(["0" if w.isdigit() else w.rstrip("0123456789") for w in _words(text)])
    if not words or len(words) > MAX_LONG:
        return 0
    capitals = "pin" in words or "pins" in words or "pw" in words or "tan" in words or "tans" in words
    return _said(words, tuple(m.group().lower() for m in _CAPITALS.finditer(_plain(text))) if capitals else ())


@functools.lru_cache(maxsize=10_000)
def _said(words, capitals):
    """The same from its words, and which of PIN, PW and TAN stand there in capitals."""
    flat, edges, at = "".join(words), {0}, 0
    for w in words:
        at += len(w)
        edges.add(at)
    got = 0
    # In a longer one the word has to stand near either end: "Password for the wifi in the guest room upstairs"
    head, tail = (at, 0) if len(words) <= MAX_WORDS else (len("".join(words[:4])), at - len("".join(words[-2:])))
    for kind, inside in _INSIDE:
        if any((i < head or i >= tail) and not _about(flat, i, j, words, edges) for i, j in inside.find(flat, edges)):
            got |= kind
    if len(words) > MAX_WORDS:
        if not {"pin", "pins"}.isdisjoint(words[:4] + words[-2:]) and "pin" in capitals and not any(
                map(_BEHIND.has, words)):
            got |= NUMBER
        return got
    at = 0
    for w in words:
        for kind, alone in _ALONE:
            if w in alone and not _about(flat, at, at + len(w), words, edges):
                got |= kind
        if w in ("pin", "pins") and not _about(flat, at, at + len(w), words, edges) and (
                "pin" in capitals or all(x in _BESIDE_PIN or x == "0" for x in words if x != w)):
            got |= NUMBER
        at += len(w)
    unnumbered = "".join(w for w in words if w != "0")
    for kind, weak in _WEAK:
        if unnumbered in weak:
            got |= kind
    if unnumbered in ("tan", "tans") and "tan" in capitals:
        got |= TAN
    about = any(_FRONT.has(w) or _BEHIND.has(w) for w in words)
    if not about and "pw" in words and (unnumbered != "pw" or "pw" in capitals):
        got |= PASSWORD
    if not about and _coded(words):
        got |= SECRET
    if not _WIFIS.isdisjoint(words) or "wi" in words and "fi" in words:
        got |= WIFI
        if not about and len(words) > 1 and not {"pass", "key", "code"}.isdisjoint((words[0], words[-1])):
            got |= SECRET
    if any(True for _ in _NAMES.find(flat, edges)):
        got |= USER | ONLY
    if len(words) <= 4 and (not got & PASSWORD or any(w in _AND for w in words)):   # not "E-mail password"
        for kind, runs in _RUNS:
            if any("".join(words[a:z]) in runs for a in range(len(words)) for z in range(a + 1, len(words) + 1)):
                got |= kind | (ONLY if unnumbered in runs else 0)
    return got


# ------------------------------------------------------------------ two words that are no labels here

# "OTP Bank", otp-bank, OTP_Bank and OtpBank, not "OTP: bank" or "Bank OTP". And NIP with a tax number of ten digits,
# with or without a colon and PL: 525-000-11-22, 525-00-01-122, 525 000 11 22, 5250001122. NIP is a word for a PIN too,
# so it stays a label where the number goes on, in its own spelling or behind any one sign, unless with a date
# ("NIP 525 000 11 22 2024-05"), and where a colon or an equals sign follows the number. Behind a blank other digits are
# something else, as in the cell beside it: "NIP 5250001122 4711". A word for a code in the same text ("NIP 5250001122
# code: 4837") makes both the labels they are elsewhere, and what stands behind goes, but never the tax number.
_BLANK = "[ \u00a0\u202f]"
_JOINT = "(?:%s{1,3}|[_-])" % _BLANK
_TAX_NUMBER = ("(?P<tax>[0-9]{10}|[0-9]{3}(?P<by>%s|[_-])(?:[0-9]{3}(?P=by)[0-9]{2}(?P=by)[0-9]{2}|"
               "[0-9]{2}(?P=by)[0-9]{2}(?P=by)[0-9]{3}))(?![^\\W_]|%s{0,3}[:=\uff1a\uff1d])" % (_BLANK, _BLANK))
_ENDS = "(?![^\\w\\s]?[0-9])"
_THEN_A_DATE = "%s(?:%s)(?![^\\W_])%s" % (_JOINT, "(?:19|20)[0-9]{2}(?P<a>[._-])(?:0[1-9]|1[0-2])(?:(?P=a)[0-9]{2})?|"
                                          "[0-9]{1,2}(?P<b>[./-])[0-9]{1,2}(?P=b)(?:19|20)[0-9]{2}", _ENDS)
_NO_LABEL = re.compile(
    "(?<![^\\W_])(?:OTP(?=(?:%s|(?-i:(?<=p)(?=B)))Bank(?![^\\W_]))|"
    "NIP(?P<pl>(?:%s{0,3}:%s{0,3}|%s)?(?:PL%s?)?)(?=%s(?:(?!(?P=by)[0-9])%s|%s)))"
    % (_JOINT, _BLANK, _BLANK, _JOINT, _JOINT, _TAX_NUMBER, _ENDS, _THEN_A_DATE), re.I)
_NEXT = re.compile("[\\s,;|/)-]*")


def _unlabelled(text):
    """The text, as long as it was, with other words in place of those two: ones that may stand beside a PIN. A text
    with a word for a code anywhere stays as it is."""
    if len(text) < 7 or not _NO_LABEL.search(text) or _a_code(text):
        return text
    return _NO_LABEL.sub(lambda m: "the" + re.sub("(?i)pl", "no", m.group("pl") or ""), text)


def _a_code(text):
    """Whether a word for a code is in a text: "Kode", "2code2"; in Thai, which has no blanks, inside a longer one too."""
    return any(w.strip("0123456789") in _CODES or _TH_CODE in w
               for k in range(0, len(text), SLICE - 200) for w in _words(text[k:k + SLICE]))


def _without_tax_numbers(text, spans):
    """The parts of the spans that hold something besides a tax number behind NIP: a label there, for a word for a code
    is in the text, but the number is never its value."""
    numbers = [(m.start(), m.end("tax")) for m in _NO_LABEL.finditer(text) if m.group("tax")] if spans else []
    left, k = [], 0
    for i, j in spans:                                   # both in order, and none over another of its kind
        while k < len(numbers) and numbers[k][1] <= i:
            k += 1
        n = k
        while n < len(numbers) and numbers[n][0] < j:
            left.append((i, numbers[n][0]))
            i = _NEXT.match(text, numbers[n][1]).end()
            n += 1
        left.append((i, j))
    return [(i, j) for i, j in left if i < j and any(map(str.isalnum, text[i:j]))]


@functools.lru_cache(maxsize=10_000)
def _kinds(cell):
    """What a cell is a label of: the kinds above put together, 0 for none. BARE: it's one of the words themselves and
    holds nothing else, so it can stay where a value would go. ONLY: one part of it is an account's label and nothing
    more."""
    return _kinds_of(_unlabelled(cell))


@functools.lru_cache(maxsize=10_000)
def _kinds_of(cell):
    if len(cell) > MAX_CELL or cell[:1] == "/":           # /reset-password is a page
        return 0
    if "://" in cell or "@" in cell:                     # "Password for http://...", "ann@example.com password"
        rest = " ".join(w for w in cell.split() if "://" not in w and "@" not in w)
        return _kinds_of(rest) & STRONG if rest else 0
    parts = [p for p in _PARTS.split(cell) if p.strip()]
    got = 0
    for p in parts[:1] if len(cell) > MAX_FIRST else parts:
        got |= _part(p)
    if len(parts) > 1 and not got & STRONG and len(cell) <= MAX_FIRST:
        got |= _part(" ".join(parts)) & STRONG           # a word cut by a line's end: "Pass-\nword"
    if got and "".join(_words(cell)) in _PLAIN_LABELS and not any(c in _SIGNS for c in cell):
        got |= BARE
    if got & WEAK_PASSWORD and any(w in ("fail", "failed") for w in _words(cell)):
        got &= ~WEAK_PASSWORD                            # Pass/Fail
    return got


def _may_hold(cell):
    """A quick no for nearly every cell: 2 where one can hold a secret's word at all, 1 where a weak word may stand
    before a colon or an equals sign, or is all of a cell, else 0."""
    if len(cell) < 2:
        return 0
    if len(cell) > SLICE:                                # spelling a long text out takes many times its room
        return max(_may_hold(cell[k:k + SLICE]) for k in range(0, len(cell), SLICE - 200))
    flat = _NOT_ALNUM.sub("", cell).lower() if cell.isascii() else "".join(_words(cell))
    if flat.isdigit():
        return 0
    for w in _ANY_STRONG:
        if w in flat:
            return 2
    if not _SOME_WEAK.search(flat):
        return 0
    if len(flat) < 40 and (flat.rstrip("0123456789") in _ALL_WEAK or any(w in flat for w in _WIFIS)):
        return 1
    if len(flat) < 60 and any(w in _CODES for w in _words(cell)):
        return 1
    if _WORD_AND_SIGN.search(cell):
        for w in _ANY_WEAK:
            if w in flat:
                return 1
    return 0

# ------------------------------------------------------------------ a value in one cell with its label

_SIGN = re.compile("[:=\uff1a\uff1d]")
_WORD_AND_SIGN = re.compile("[^\\W_][^\\S\n\r]{0,3}[)\\]]?[^\\S\n\r]{0,3}[:=\uff1a\uff1d]")
_NO_SIGN = re.compile("://|(?<=[0-9]):(?=[0-9]{2}(?![0-9]))")      # of an address, of a time
_LINE = re.compile("[^\n\r\v\f\x85\u2028\u2029]+")
_STOP = re.compile("[,;|\t]|[.?!]\\s")                              # a label doesn't go on over these
_NO_VALUE = re.compile("[\\s*\u2022.\u2026_?()\\[\\]\u2013\u2014-]*")  # "Password: *" on a form
_OTHER_LABEL = re.compile("[^\\W\\d_][^\\W_]*(?: [^\\W_]+){0,2}[:\uff1a][^\\S\n\r]")   # "Place: attic"
_CHUNK = re.compile("[^\\s,;()\\[\\]/]+")
_PLAIN_NUMBER = re.compile("(?:19|20)[0-9]{2}|[0-9]{1,2}|[0-9]{1,2}[:.][0-9]{2}(?::[0-9]{2})?|[0-9]{4}-[0-9]{2}-[0-9]{2}|"
                           "[0-9]{1,2}[./-][0-9]{1,2}[./-](?:[0-9]{4}|[0-9]{2})?")
_INNER_SIGN = re.compile("[\\w][!#$%^*?=~<>]+[\\w]")
_MAIL = re.compile("[^\\s@]+@[^\\s@]+[.][a-z]+", re.I)
LABEL_CHARS = 80                    # how far before a sign its label is looked for


_NO_CODE = re.compile("(?:wpa|wep)[0-9]*|[0-9]+(?:[.,][0-9]+)?-?ghz|office365|m365", re.I)
_LONG_NUMBER = re.compile("[0-9]{4,}")
_DATED = re.compile("(?<![0-9])(?:19|20)[0-9]{2}(?![0-9])|[0-9]{1,2}[./-][0-9]{1,2}[./-]")


def _codes_only(line):
    """Whether a line holds nothing but values: the second of several codes in one cell."""
    words = line.split()
    return any(_valued(w) or _LONG_NUMBER.fullmatch(w) for w in words) and all(
        _valued(w) or _has_digit(w) or not any(c.isalnum() for c in w) for w in words)


def _valued(word):
    """Whether one word looks like a password or a code: a digit in it, no year, date, time or small number; or a sign
    between its letters."""
    word = word.strip(".:!?\"'")
    return "://" not in word and not _NO_CODE.fullmatch(word) and bool(
        _has_digit(word) and not _PLAIN_NUMBER.fullmatch(word) or _INNER_SIGN.search(word))


def _value_at(cell, floor, i, j):
    """Where in the word cell[i:j] the value of a label before it begins, with no sign between them; None for no value.
    Nothing before `floor` counts."""
    word = cell[i:j].strip(".:!?")
    year = len(word) == 4 and word.isdigit()             # may be a PIN, though not a password
    if not year and not _valued(word):
        return None
    start = max(floor, i - LABEL_CHARS)
    for stop in _STOP.finditer(cell, start, i):
        start = stop.end()
    tokens = cell[start:i].split()
    if _last(tokens, 5) & STRONG and (_valued(word) or _last(tokens, 1) & NUMBER or _last(tokens, 2) & NUMBER):
        return i
    glued = i + len(cell[i:j].rstrip("0123456789"))      # PIN4837, PIN-4837
    if j - glued >= 3 and _valued(cell[glued:j]) and _part(cell[max(i, glued - LABEL_CHARS):glued]) & STRONG:
        return glued
    return None


def _last(tokens, most):
    """What the last words of a text say, as many as one part of a label may have."""
    for n in range(min(most, len(tokens)), 0, -1):
        text = " ".join(tokens[-n:])
        if len(_words(text)) <= MAX_WORDS:
            return _part(text)
    return 0


@functools.lru_cache(maxsize=10_000)
def _before_sign(text):
    """(kinds, place) of the label a text ends with: what it says, and where its shortest form begins; None for none."""
    words = list(re.finditer("\\S+", text))[-MAX_WORDS:]
    tokens = [m.group() for m in words]
    strong = _last(tokens, MAX_WORDS) & STRONG           # with the words around it: "Date of password change"
    for n in range(1, min(4, len(tokens)) + 1):
        got = _part(" ".join(tokens[-n:]))
        if got:
            return strong | got & ~STRONG, words[-n].start()
    return strong, None


def _own(cell, company=0):
    """(text, sure, headed): a cell without the values that stand behind their labels in it. `company`: the kinds that
    the table has beside it, for its weak words. sure: one looked like a value; headed: one stood on the line under a
    label that has a line of its own, as a heading's second line does."""
    whole, cell = cell, _unlabelled(cell)                # as long, so what is found in one is there in the other
    lines, signs = [m.span() for m in _LINE.finditer(cell)], []
    for a, b in lines:
        here, last = [], a
        for m in _SIGN.finditer(cell, a, b):
            i = m.start()
            if _NO_SIGN.match(cell, i):
                continue
            start = max(last, i - LABEL_CHARS)
            for stop in _STOP.finditer(cell, start, i):
                start = stop.end()
            kinds, place = _before_sign(cell[start:i])
            if kinds:
                here.append((kinds, None if place is None else start + place, m.end()))
                company |= kinds
            last = m.end()
        signs.append(here)

    def secret(k):
        return bool(k & STRONG or k & WEAK_PASSWORD and company & (STRONG | USER | WEB | WIFI)
                    or k & WEAK_SECRET and company & (STRONG | USER | WIFI) or k & WEAK_ANSWER and company & QUESTION)

    gone, value, over, headed = [], None, False, False   # value: where the open one begins; over: on a line above
    more = False                                         # the line above was a value, and this one may be another
    for n, (a, b) in enumerate(lines):
        if more and value is None and not signs[n] and _codes_only(cell[a:b]):
            gone.append((a, b))
            continue
        more = False
        if value is not None:                            # nothing followed on the label's own line
            value, over = (None, False) if _OTHER_LABEL.match(cell, a) else (a, over)
        for kinds, place, end in signs[n]:
            if value is not None:
                begins = place is not None and (place == a or cell[place - 1].isspace() or cell[place - 1] in ",;|")
                if not begins or not (over or cell[value:place].strip()):
                    continue                             # a sign inside the value
                if cell[value:place].strip():
                    gone.append((value, place))
                value = None
            over = False
            if secret(kinds):
                value = end
        bare = len(cell) <= MAX_CELL and n + 1 < len(lines) and not signs[n] and _kinds_of(cell[a:b])
        if bare and not bare & BARE and not (bare & STRONG and _codes_only(cell[slice(*lines[n + 1])])):
            bare = 0
        if bare and (value is None or over):
            value, over = (b, True) if bare & STRONG else (None, False)
            headed = headed or value is not None
        elif value is not None and cell[value:b].strip():
            gone.append((value, b))
            value, over, more = None, False, any(map(_valued, cell[value:b].split())) or bool(
                _LONG_NUMBER.search(cell, value, b))
        elif value is not None:
            over = True
    gone = [(i, j) for i, j in gone if not _NO_VALUE.fullmatch(cell, i, j)]
    signless, k = [], 0
    addresses = [m.span() for m in re.finditer("\\S+", cell) if "://" in m.group() or _MAIL.fullmatch(m.group())
                 ] if "://" in cell or "@" in cell else []
    at_address = 0
    for a, b in lines:
        for m in _CHUNK.finditer(cell, a, b):
            i, j = m.span()
            while at_address < len(addresses) and addresses[at_address][1] <= i:
                at_address += 1
            if at_address < len(addresses) and addresses[at_address][0] < j:
                continue                                 # "Password for http://192.0.2.1": whose it is, not a value
            while k < len(gone) and gone[k][1] <= i:
                k += 1
            if k < len(gone) and gone[k][0] < j:
                continue
            value = _value_at(cell, max(a, gone[k - 1][1] if k else 0), i, j)
            if value is not None:
                signless.append((value, j))
    gone, signless = _without_tax_numbers(cell, gone), _without_tax_numbers(cell, signless)
    if not gone and not signless:
        return whole, False, headed
    sure = any(any(map(_valued, cell[i:j].split())) for i, j in gone)
    out, at = [], 0
    for i, j in sorted(gone + signless):
        text = whole[i:j]
        out += [whole[at:i], text[:len(text) - len(text.lstrip())], MARK]
        at = i + len(text.rstrip())
    return "".join(out) + whole[at:], sure or bool(signless), headed


# ------------------------------------------------------------------ one table



def _filled(cells):
    return [c for c, x in enumerate(cells) if x.strip()]


def _has_digit(s):
    return any(c.isdigit() for c in s)


_SENTENCE = re.compile("[^\\W\\d_][.,;?!](?:\\s|$)")
_OPENS = re.compile("[*#]?[0-9][0-9 #*-]{1,14}[0-9#*]")       # what a door's code looks like


def _a_text(s):
    """Whether a cell is a sentence, and surely no passphrase."""
    n = len(s.split())
    return n > 8 or n > 2 and bool(_SENTENCE.search(s))


def _like_a_value(s):
    """Whether a cell looks like a password or a number rather than a heading."""
    s = s.strip()
    return bool(s) and not any(c.isspace() for c in s) and any(c.isdigit() or c in _SIGNS for c in s)


_DAY = "(?:0?[1-9]|[12][0-9]|3[01])"
_DATE = re.compile("(?:[^\\W\\d_]{2,10}[.,]{0,2} )?(?:"            # "Mon, "
                   "(?:19|2[0-9])[0-9]{2}([-/.])%s\\1%s|%s([./]) ?%s\\2(?: ?(?:[0-9]{4}|[0-9]{2}))?|%s-%s-[0-9]{4}|"
                   "%s[.]?[ -][^\\W\\d_]{3,12}[.]?,?[ -](?:[0-9]{4}|[0-9]{2})|[^\\W\\d_]{3,12}[.]? %s,? [0-9]{4})"
                   "(?:[T ,]{1,3}[0-9]{1,2}[:.][0-9]{2}.{0,16})?" % ((_DAY,) * 8))
_AMOUNT = re.compile("[(]?[+\u2212-]? ?(?:[^\\W\\d_]{1,3}[.]? |[A-Z]{3})?(?:[+\u2212-] ?(?=[0-9]))?"
                     "(?:(?:[0-9]+|[0-9]{1,3}(?:[.,'\u2019 \u00a0\u202f][0-9]{3})+)[.,][0-9]{1,6}|"
                     "[0-9]{1,3}(?:[.,'\u2019][0-9]{3})+)[)-]?(?: ?[A-Z]{3}| [^\\W\\d_]{1,3}[.]?)?")
_THOUSANDS = "[0-9]+(?:[ \u00a0\u202f][0-9]{3})*"
_SIGNED = re.compile("[+\u2212-] ?%s(?: ?[A-Z]{3}| [^\\W\\d_]{1,3}[.]?)?|"
                     "(?:kr[.]? ?)?%s(?: ?(?:Ft|HUF|kr|K\u010d)[.]?)?" % (_THOUSANDS, _THOUSANDS))
MAX_ENTRY = 40                      # a date or an amount isn't longer


def _entry(s):
    """What a cell is that only a row of data has: "date"; "amount" for a number with a sign, a comma, a point or a
    currency's sign; or "". A year or another whole number is none, for a heading can be one."""
    s = s.strip()
    if len(s) > MAX_ENTRY or not _has_digit(s):
        return ""
    if _DATE.fullmatch(s):
        return "date"
    if "".join(s.split()).isdigit():
        return ""
    bare = "".join(ch for ch in s if unicodedata.category(ch) != "Sc").strip()
    return "amount" if _AMOUNT.fullmatch(bare) or _SIGNED.fullmatch(bare) else ""


class _Table(object):
    def __init__(self, rows, titled, secret=False, logins=False):
        self.rows = rows
        self._filled, self._pairs = {}, {}
        self.titled = titled                             # the sheet's or the file's name says passwords
        self.secret, self.logins = secret, logins        # the same of any secret; the sheet is called after logins
        self.head = self._header_rows()                  # {row's index: which block of rows it's in}
        self.first = min(self.head) if self.head else 0
        self.labels = {}                                 # {row's index: {column: kinds}}
        self.own = {}                                    # {row's index: {column: the cell without its own value}}
        maybe = []
        for i, (_no, cells) in enumerate(rows):
            there = [(c, x) for c, x in enumerate(cells) if x and _may_hold(x)]
            if i in self.head or any(_kinds(x) & (STRONG | WEAK) for _c, x in there):
                got = {c: k for c, k in ((c, _kinds(x)) for c, x in enumerate(cells) if x) if k}
                if got:
                    self.labels[i] = got
            if there:
                maybe.append((i, there))
        self._weak()
        self._down = -1, 0                               # the last row and column _merged_down went down from
        self.sections = {}                               # {row's index: (first row under it, the one after the last)}
        for i, there in maybe:
            for c, x in there:
                k = self.labels.get(i, {}).get(c, 0)
                text, sure, headed = _own(x, STRONG | USER if k & STRONG else 0)
                if text != x:
                    self.own.setdefault(i, {})[c] = text
                    if k & STRONG and not headed and not self._still(i, c, x) and not self._heading(i, c, sure):
                        self.labels[i][c] = k & ~STRONG
        self._sections()

    def _sections(self):
        """Finds the titles with a wider row somewhere above them: each stands over a part of a longer list, up to the
        next cell alone in its row or the next gap."""
        wide = next((i for i, (_no, cells) in enumerate(self.rows) if len(_filled(cells)) > 1), len(self.rows))
        for i in self.head:
            if i > wide and self._titles(i):
                self.sections[i] = self._part(i)

    def _part(self, i):
        """The first row under a title and the one after the last, up to a cell alone in its row or a gap."""
        begin = next(j for j in range(i + 1, len(self.rows)) if _filled(self.rows[j][1]))
        end = begin + 1
        while end < len(self.rows) and self.rows[end][0] == self.rows[end - 1][0] + 1 and len(
                _filled(self.rows[end][1])) > 1:
            end += 1
        return begin, end

    def _header_rows(self):
        head, block, in_block, seen, last = {}, 0, 0, 0, None
        for i, (no, cells) in enumerate(self.rows):
            if not any(x.strip() for x in cells):
                continue
            if last is not None and no > last + 1:
                block, in_block = block + 1, 0
            last = no
            if seen < HEAD_ROWS or in_block < BLOCK_ROWS:
                # The first rows are one block, gaps or not: a form often has them
                head[i] = 0 if seen < HEAD_ROWS else block
            seen, in_block = seen + 1, in_block + 1
        return head

    def _weak(self):
        """Makes a weak word a label where a word in its row, or in its column of one block, says what it is."""
        by_column = {}
        for i, got in self.labels.items():
            if i in self.head:
                for c, k in got.items():
                    by_column[self.head[i], c] = by_column.get((self.head[i], c), 0) | k
        for i, got in self.labels.items():
            row = 0
            for k in got.values():
                row |= k
            for c, k in got.items():
                if k & TAN and any(map(_has_digit, [self.rows[j][1][c] for j in self._below(i, c)]
                                       + [self.rows[i][1][d] for d in self._beside(i, c)])):
                    k |= NUMBER
                if k & (WEAK_PASSWORD | WEAK_SECRET) and not k & STRONG and self._opens(i, c):
                    k |= SECRET
                if i not in self.head:                   # "User" in the row above and "Pass" in this one
                    row |= _kinds("".join(self.rows[i - 1][1][c:c + 1])) & USER
                near = row | (by_column[self.head[i], c] if i in self.head else 0) | (PASSWORD if self.titled else 0)
                if k & WEAK_PASSWORD and near & (STRONG | USER | WEB | WIFI):
                    if not k & PASSWORD and not near & (STRONG | USER):
                        k |= GUESSED
                    k |= PASSWORD
                if k & WEAK_SECRET and near & (STRONG | USER | WIFI):
                    k |= SECRET
                if k & WEAK_ANSWER and near & QUESTION:
                    k |= SECRET
                got[c] = k

    def _opens(self, i, c):
        """Whether a weak word in a row is the code of a door or the like: that stands before it in its row, or, for a
        heading, in one of the next rows with a number in its column."""
        if not any(w in _CODES for w in _words(self.rows[i][1][c])):
            return False

        def place(cells):
            return any(x and len(x) <= 40 and _place(_words(x)) for x in cells[max(0, c - 3):c] + cells[c + 1:c + 2])

        if place(self.rows[i][1][:c]):
            return True
        value = _valued if self.labels[i][c] & WEAK_PASSWORD else _OPENS.fullmatch
        return i in self.head and any(
            value(self.rows[j][1][c].strip()) and place(self.rows[j][1]) for j in self._below(i, c)[:8])

    def _still(self, i, c, x):
        """Whether a label with something like a value in it is one all the same, for the cells around it: "Password
        Office365", "Password account 4711", "WiFi password: case sensitive"."""
        beside = [self.rows[i][1][d] for d in self._beside(i, c)]
        if _SIGN.search(x):
            behind = _SIGN.split(x)[-1].split()
            return len(behind) > 1 and not any(map(_valued, behind)) and bool(beside) and len(beside[0].split()) == 1
        if "\n" in x:
            return False
        for n, w in enumerate(x.split()):
            if n and _LONG_NUMBER.search(w) and not _part(x.split()[n - 1]) & ADDRESS:
                return False
        return True

    def _heading(self, i, c, sure):
        """Whether a cell with a value of its own is a heading all the same: "PIN card 4837", "Password: attic". It is
        where the cell beside it or one under it looks like a value; and when its own doesn't, where it's alone over a
        wider row, or in a table's first row with two cells under it."""
        def like(x):
            return len(x) <= MAX_CELL and len(x.split()) == 1 and _valued(x) and not _MAIL.search(x)

        under = self._below(i, c)
        beside = self._beside(i, c)
        if beside and like(self.rows[i][1][beside[0]]) or any(like(self.rows[j][1][c]) for j in under):
            return True
        if sure or i not in self.head:
            return False
        if len(self.filled(i)) > 1:
            return i == self.first and len(under) > 1
        for j in range(i + 1, len(self.rows)):
            if _filled(self.rows[j][1]):
                return len(_filled(self.rows[j][1])) > 1
        return False

    def filled(self, i):
        """The columns of a row that hold something."""
        if i not in self._filled:
            self._filled = {i: _filled(self.rows[i][1])}     # asked for one row at a time, for each of its labels
        return self._filled[i]

    def is_a_list(self):
        """Rule 1: whether this is a list of accounts with their passwords."""
        columns, titles = {}, {0} if self.titled else set()
        for i in sorted(self.labels):
            block = self.head.get(i)
            if block is None or i in self.sections:
                continue
            row = 0
            for c, k in self.labels[i].items():
                if k & GUESSED:                          # a weak word beside an address takes its column only
                    k &= ~PASSWORD
                row |= k
                columns[block, c] = columns.get((block, c), 0) | k
            if row & ACCOUNT and (row & PASSWORD or block in titles or self.titled):
                return True
            if row & PASSWORD and len(self.filled(i)) == 1:
                titles.add(block)
        # Down a column a word may be anything's, "Email is down" too: there the account's label has to be one alone
        return any(k & PASSWORD and k & ONLY for k in columns.values()) or self._untold()

    def _untold(self):
        """Whether something says that secrets are in here and no label says where: a title or the name of the sheet or
        the file, over rows of two cells or more."""
        if self.secret and self._none_from(0, len(self.rows)):
            return True
        for i in self.head:
            if i not in self.sections and self._titles(i):
                end = i + 1
                while end < len(self.rows) and (end not in self.head or self.head[end] == self.head[i]):
                    end += 1
                if self._none_from(i + 1, end):
                    return True
        return self.logins and self._none_from(0, len(self.rows)) and self._with_values()

    def _none_from(self, i, end):
        """Whether some rows have two cells or more and none of those a secret's label."""
        wide = False
        for j in range(i, end):
            if len(_filled(self.rows[j][1])) > 1:
                wide = True
                if any(k & STRONG for k in self.labels.get(j, {}).values()):
                    return False
        return wide

    def _titles(self, i):
        """Whether a row is a title that says secrets: a label alone over a wider row, or beside a date."""
        filled, got = self.filled(i), self.labels.get(i, {})
        if not filled or not got.get(filled[0], 0) & STRONG or len(filled) > 2:
            return False
        if len(filled) == 2 and (not _DATED.search(self.rows[i][1][filled[1]])
                                 or self._data(i, filled[0], self._below(i, filled[0]))):
            return False
        for j in range(i + 1, len(self.rows)):
            wide = _filled(self.rows[j][1])
            if wide:
                return len(wide) > 1
        return False

    def _with_values(self):
        """Whether a third of the first rows hold something like a password: letters with digits or signs."""
        rows = [cells for _no, cells in self.rows[:LOOK] if len(_filled(cells)) > 1]
        return 3 * sum(any(map(_a_password, cells)) for cells in rows) >= len(rows)

    def cleaned(self):
        """Rule 2: the rows with MARK for every value that belongs to a secret's label."""
        from_row, single = {}, {}                        # {column: first row}, {row's index: columns}
        for i, got in self.labels.items():
            whole = i in self.head or any(k & ACCOUNT for k in got.values())
            for c, k in got.items():
                if not k & STRONG:
                    continue
                below = self._below(i, c)
                beside = self._beside(i, c)
                if i in self.sections:
                    self._section(i, c, k, beside, single)
                    continue
                data = self._data(i, c, below)
                if data:                                 # a payment with a card's PIN, a task, a song: no heading
                    single.setdefault(i, set()).update(self._not_entries(i, k & BARE, beside, data))
                    if beside:
                        self._merged_down(i, c, single)
                    if below and (k & BARE or not any(kind for _d, kind in data)) and (
                            not beside or len(self.rows[below[0]][1][c].split()) == 1):
                        single.setdefault(below[0], set()).add(c)
                    continue
                if not self._over(i, c, k, below):
                    single.setdefault(i, set()).update(beside)
                    if beside:
                        self._merged_down(i, c, single)
                if self._is_title(i) or self._beside_only(i, c, k, below) or self._in_a_text(i, c, below):
                    continue
                if self._in_a_list(i, c, below):
                    if len(self.rows[i][1][c].split()) <= 3:
                        single.setdefault(below[0], set()).add(c)
                    continue
                if i in self.head and self._titles(i):   # a title at the top, and a label only further down
                    begin, end = self._part(i)
                    if self._none_from(begin, end):
                        for j in range(begin, end):
                            single.setdefault(j, set()).update(_filled(self.rows[j][1]))
                if whole:
                    for d in [c] + self._merged_across(i, c):
                        from_row[d] = min(i + 1, from_row.get(d, i + 1))
                elif below and below[0] <= i + 3:
                    single.setdefault(below[0], set()).add(c)
                    for j in self._run(i, c, below, beside):
                        single.setdefault(j, set()).add(c)
        if not from_row and not single and not self.own:
            return self.rows
        out = []
        for i, (no, cells) in enumerate(self.rows):
            few = from_row if len(from_row) < len(cells) else range(len(cells))
            gone = {c for c in few if from_row.get(c, i + 1) <= i} | single.get(i, set())
            own = self.own.get(i, {})
            out.append((no, [MARK if c in gone and x.strip() and not self._stays(i, c) else own.get(c, x)
                             for c, x in enumerate(cells)] if gone or own else cells))
        return out

    def _section(self, i, c, k, beside, single):
        """What a title inside a longer list takes: all of the rows it stands over, where no label among them says which
        cells are the values, or an account's label is there too; else its column of them."""
        begin, end = self.sections[i]
        all_of = self._none_from(begin, end) or k & PASSWORD and any(
            x & ACCOUNT for j in range(begin, end) for x in self.labels.get(j, {}).values())
        single.setdefault(i, set()).update(beside)
        for j in range(begin, end):
            if all_of or not self._is_title(i):
                single.setdefault(j, set()).update(_filled(self.rows[j][1]) if all_of else (c,))

    def _data(self, i, c, below):
        """What says that a label's row is one of the data and no heading row, so that the label can't stand over its
        column: the other columns with a date or an amount in it and in the next row above or below, or with the same
        text in both. [(column, "date", "amount" or "")], and empty where nothing says so.
        One cell alone isn't enough: "Passwords | 12.03.2025" is a title. Rows with a label in this column aren't asked
        for the same text, as a heading row may come again, or in another language. Two rows of headings may share a
        text too, so above it counts only where a wider row stands over both, and not for a plain "Password". That is
        a heading whatever is beside it where it begins the table or comes after a gap or a title, and there the same
        text says something only for a label of more than three words: "Login password | Active" may stand over
        "Active"."""
        if len(self.filled(i)) < 2:
            return []
        if self._pairs.get("row") != i:                  # asked for one row at a time, for each of its labels
            self._pairs = {"row": i, "begins": i == 0 or self.rows[i][0] != self.rows[i - 1][0] + 1
                           or len(_filled(self.rows[i - 1][1])) < 2,
                           "entries": [(d, x, _entry(x)) for d, x in (
                               (d, self.rows[i][1][d].strip()) for d in self.filled(i))]}
        bare, begins = self.labels[i].get(c, 0) & BARE, self._pairs["begins"]
        if bare and begins:
            return []
        same = not begins or len(self.rows[i][1][c].split()) > 3
        above = [j for j in range(i - 1, max(-1, i - 1 - LOOK), -1) if "".join(self.rows[j][1][c:c + 1]).strip()]
        got = {}
        for rows, up in ((below, False), (above, True)):
            for j in rows[:1]:
                got.update((d, kind) for d, kind, _wide in self._alike(i, j) if kind)
            if same and not (up and bare):
                for j in [j for j in rows if not self.labels.get(j, {}).get(c, 0) & STRONG][:1]:
                    got.update((d, "") for d, kind, wide in self._alike(i, j) if not kind and (wide or not up))
        return [(d, kind) for d, kind in got.items() if d != c]

    def _alike(self, i, j):
        """The first columns in which two rows both have a date, both an amount, or the same text: no whole number,
        and no "x" or "-", that stands for yes or no. [(column, kind, whether a wider row over them has something there)]."""
        if j not in self._pairs:
            out, cells = [], self.rows[j][1]
            over = _filled(self.rows[j - 1][1]) if 0 < j < i else []
            for d, x, kind in self._pairs["entries"]:
                y = cells[d].strip() if d < len(cells) else ""
                if kind and _entry(y) == kind or not kind and x == y and len(x) > 1 and not x.isdigit():
                    out.append((d, kind, len(over) > 1 and d in over))
                    if len(out) == 4:
                        break
            self._pairs[j] = out
        return self._pairs[j]

    def _not_entries(self, i, bare, beside, data):
        """The cells beside a label in a row of data that may be its value: none that is an amount, nor a date where
        another cell too says that the row is one, with more than a date: "Wifi password | 24.12.1980 | 01.02.2025".
        Beside a plain "PIN" they all may."""
        out = []
        for d in beside:
            kind = "" if bare else _entry(self.rows[i][1][d])
            if not kind or kind == "date" and not any(e != d and k != "date" for e, k in data):
                out.append(d)
        return out

    def _merged_down(self, i, c, single):
        """A label whose cell goes over several rows: the rows under it that begin right of it hold its values too,
        the next LOOK of them."""
        after = bisect.bisect_right(self.filled(i), c)
        if any(self.labels[i].get(d, 0) & STRONG for d in self.filled(i)[after:after + LOOK]):
            return
        if self._down[0] == i and self._down[1] <= c:    # a label left of it in this row had all of them
            return
        self._down = i, c
        for j in range(i + 1, min(len(self.rows), i + 1 + LOOK)):
            filled = _filled(self.rows[j][1])
            if not filled or filled[0] <= c or self.rows[j][0] != self.rows[j - 1][0] + 1:
                return
            single.setdefault(j, set()).update(d for d in filled if not self.labels.get(j, {}).get(d, 0) & STRONG)

    def _merged_across(self, i, c):
        """The columns of a heading whose cell goes over several: the empty ones right of it, up to the next heading."""
        filled = self.filled(i)
        if i not in self.head or len(filled) < 2:
            return []
        after = bisect.bisect_right(filled, c)
        return list(range(c + 1, filled[after] if after < len(filled) else max(
            len(cells) for _no, cells in self.rows[i:i + LOOK])))

    def _run(self, i, c, below, beside):
        """The rows under a label far down, below the first filled one: as long as they look like values, or, where
        nothing stands beside the label, are one word each. The next label ends them, and has its own."""
        out = []
        for j in range(below[0] + 1, len(self.rows)):
            cells = self.rows[j][1]
            x = cells[c] if c < len(cells) else ""
            if self.rows[j][0] != self.rows[j - 1][0] + 1 or (
                    self.labels.get(j, {}).get(c, 0) & STRONG) or not (
                    _like_a_value(x) or not beside and len(x.split()) == 1):
                break
            out.append(j)
        return out

    def _in_a_text(self, i, c, below):
        """Whether a label is a cell of a column of texts: it isn't in the first row, something stands above it, and
        most of what's under it are sentences. Words without a sign between them could be a passphrase."""
        if i == self.first or len(below) < 3 or not any(
                c < len(cells) and cells[c].strip() for _no, cells in self.rows[max(0, i - LOOK):i]):
            return False
        under = [self.rows[j][1][c] for j in below]
        return 2 * sum(map(_a_text, under)) > len(under) and not any(map(_like_a_value, under))

    def _in_a_list(self, i, c, below):
        """Whether a label is one entry of a list, "Set new wifi password" in things to do: two cells or more stand
        above it, most of what's under it are several words and none of it looks like a value. It is alone in its row,
        or has more than three words, for a heading lower down has few and others beside it."""
        words = len(self.rows[i][1][c].split())
        if self.labels[i][c] & BARE or len(below) < 3 or len(self.filled(i)) > 1 and words <= 3:
            return False
        under = [self.rows[j][1][c] for j in below]
        return (sum(bool("".join(cells[c:c + 1]).strip()) for _no, cells in self.rows[max(0, i - LOOK):i]) > 1
                and 2 * sum(len(x.split()) > 1 for x in under) > len(under) and not any(map(_like_a_value, under)))

    def _stays(self, i, c):
        return bool(self.labels.get(i, {}).get(c, 0) & BARE)

    def _below(self, i, c):
        """The rows of the filled cells under a cell, the first LOOK of them, within five times as many rows."""
        out = []
        for j in range(i + 1, min(len(self.rows), i + 1 + 5 * LOOK)):
            cells = self.rows[j][1]
            if c < len(cells) and cells[c].strip():
                out.append(j)
                if len(out) == LOOK:
                    break
        return out

    def _beside(self, i, c):
        """The columns of the cells that may be the value beside a label: the next filled one, and all of them for a
        label that begins its row (a table on its side), up to the next label."""
        cells, out = self.rows[i][1], []
        first = self.filled(i)[0] == c
        for d in range(c + 1, len(cells)):
            if not cells[d].strip():
                continue
            if self._stays(i, d):
                break
            if not first and out and not self._code(cells[d]):
                break
            out.append(d)
            if not first and (not self._code(cells[d]) or self.labels[i].get(d, 0) & (STRONG | TAN)):
                break                                    # a value like "PIN-4837" is a label too: it has the rest
        return out

    @staticmethod
    def _code(x):
        """"Bank | PIN | 4837 | 1192": whether a cell further right is one more value of the label."""
        return len(x.split()) == 1 and (_valued(x) or bool(_LONG_NUMBER.fullmatch(x.strip())))

    def _over(self, i, c, k, below):
        """Whether a label surely stands over its values, so the cell beside it is a heading like itself. A number's:
        the cells under it have digits and the one beside it has none. Any other: three filled cells or more in its row,
        no sign or digit beside it, and most of what's under it looks like values."""
        beside = [self.rows[i][1][d] for d in self._beside(i, c)]
        under = [self.rows[j][1][c] for j in below]
        if not beside or not under or any(map(_has_digit, beside)):
            return False
        if k & NUMBER and not k & (PASSWORD | SECRET | QUESTION):
            return any(map(_has_digit, under))
        return (len(self.filled(i)) >= 3 and not any(map(_like_a_value, beside))
                and len(under) >= 2 and 2 * sum(map(_like_a_value, under)) > len(under))

    def _beside_only(self, i, c, k, below):
        """Whether a number's label surely stands beside its value: that has a digit, and nothing under
        the label does."""
        beside = [self.rows[i][1][d] for d in self._beside(i, c)]
        if not k & NUMBER or k & (PASSWORD | SECRET | QUESTION):
            # A form of pairs: "WiFi password | teapot-41", "Check-out | 11 am"
            return (self.filled(i)[0] == c and len(self.filled(i)) == 2 and len(below) > 1 and self._code(beside[0])
                    and not any(any(map(_valued, self.rows[j][1][c].split())) for j in below)
                    and all(len(_filled(self.rows[j][1])) == 2 for j in below)) if beside else False
        return bool(beside) and _has_digit(beside[0]) and not any(_has_digit(self.rows[j][1][c]) for j in below)

    def _is_title(self, i):
        """Whether a label alone in its row is a title: the next row has a secret's label of its own among others."""
        if len(self.filled(i)) != 1:
            return False
        for j in range(i + 1, len(self.rows)):
            if _filled(self.rows[j][1]):
                return len(_filled(self.rows[j][1])) > 1 and any(k & STRONG for k in self.labels.get(j, {}).values())
        return False

# ------------------------------------------------------------------ all of them

_LOGINS = frozenset(("login", "logins", "zugange", "zugaenge", "accounts"))


def _name(label):
    """A sheet's name without what may be a secret in it: its label's own value, or else every word that looks like one,
    before its label too."""
    text = _own(label)[0]
    if text != label or not _kinds(label) & STRONG:
        return text
    return _CHUNK.sub(lambda m: MARK if _valued(m.group()) else m.group(), label)


def _named(name):
    """What a file's name says."""
    return _kinds(name.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0])


def clean(name, tables):
    """The tables without passwords, as the head of this file says."""
    named = _named(name)
    out = []
    for t in tables:
        kinds = named | _kinds(t.label)
        one = _Table(t.rows, bool(kinds & PASSWORD), bool(kinds & STRONG), "".join(_words(t.label)) in _LOGINS)
        out.append(None if one.is_a_list() else t._replace(label=_name(t.label), rows=one.cleaned()))
    return out


def labelled(name, label, cells):
    """Whether the names or one of the cells by itself is a label for a password or another secret. A weak word is one
    when any other cell is what makes it one where they stand together (_Table._weak)."""
    if (_named(name) | _kinds(label)) & STRONG or "".join(_words(label)) in _LOGINS:
        return True
    weak = code = 0
    for x in cells:
        kinds = _kinds(x)                                # not _may_hold: a table asks for every cell of its first rows
        if kinds & (STRONG | TAN):
            return True
        if kinds & WEAK:
            weak |= kinds
            code = code or any(w in _CODES for w in _words(x))
    near = 0
    for x in cells if weak & (WEAK_PASSWORD | WEAK_SECRET) else ():
        near |= _kinds(x)
        if near & (USER | WIFI) or weak & WEAK_PASSWORD and near & WEB or code and len(x) <= 40 and _place(_words(x)):
            return True
    return False

# ------------------------------------------------------------------ a table with something around it

_LABEL = "Password"                 # what a heading that couldn't be read counts as
_NUMBERS = re.compile("[+(]?[0-9][0-9 ()/.,:+-]*(?: ?%| [^\\W\\d_]{1,4})?")


def headings(lines):
    """What the lines over a table say of it: {(passwords, any secret, logins)}, of which there are at most three."""
    out = set()
    for x in lines:
        kinds = _kinds(x) if len(x) <= MAX_CELL and _may_hold(x) else 0
        logins = bool(x) and len(x) <= MAX_FIRST and "".join(_words(x)) in _LOGINS
        if kinds & STRONG or logins:
            out.add((bool(kinds & PASSWORD), bool(kinds & STRONG), logins))
    return out


def columns(rows, lost=()):
    """What a table's headings say of one behind it that goes on with its list, as headings() has it: a secret's label
    in one of its first two rows of several cells, or alone in a row over them, and no value beside it."""
    out, wide = set(), 0
    for _no, cells in _guessed(rows, lost)[0][:HEAD_ROWS]:
        said = [cells[c] for c in _filled(cells)]
        said = [x for x, y in zip(said, said[1:] + [""]) if not (len(y.split()) == 1 and _valued(y))]
        if labelled("", "", said):
            out.add((any(_kinds(x) & (PASSWORD | WEAK_PASSWORD) for x in said), True, False))
        wide += len(_filled(cells)) > 1
        if wide == 2:
            break
    return out


def under(table, over, before=(), lost=()):
    """The table without passwords, or None, as the head of this file says."""
    rows, guessed = _guessed(table.rows, lost)
    over = set(over) | headings([table.label])
    if before and not _headed(rows):
        over |= set(before)
    if guessed and not over:
        over.add((False, False, False))
    for titled, secret, logins in sorted(over, reverse=True):
        one = _Table(rows, titled, secret, logins)
        if one.is_a_list():
            return None
        rows = one.cleaned()
    if guessed:
        rows = [(no, ["" if (no, c) in guessed else x for c, x in enumerate(cells)]) for no, cells in rows]
        rows = [(no, cells[:_filled(cells)[-1] + 1]) for no, cells in rows if _filled(cells)]
    return table._replace(label=_name(table.label), rows=rows)


def _guessed(rows, lost):
    """The rows with a label in each cell that couldn't be read and is the heading of something like passwords, and the
    places of those cells."""
    found, behind = set(), rows[HEAD_ROWS:]
    for no, c in lost:
        if behind and no >= behind[0][0]:
            continue
        above = any(n < no and len(_filled(cells)) > 1 and "".join(cells[c:c + 1]).strip() for n, cells in rows[:HEAD_ROWS])
        below = [cells[c].strip() for n, cells in rows[:LOOK + HEAD_ROWS] if n > no and "".join(cells[c:c + 1]).strip()]
        if below and not above and 3 * sum(map(_a_password, below[:LOOK])) >= len(below[:LOOK]):
            found.add((no, c))
    if not found:
        return rows, found
    held = dict(rows[:HEAD_ROWS])
    for no, c in sorted(found):
        cells = list(held.get(no, ()))
        cells += [""] * (c + 1 - len(cells))
        cells[c] = _LABEL
        held[no] = cells
    return sorted(held.items()) + behind, found


def _a_password(x):
    """Whether a cell holds something like a password: one word of letters with digits or signs."""
    return len(x) <= MAX_CELL and len(x.split()) == 1 and _valued(x) and any(c.isalpha() for c in x) and not _MAIL.search(x)


def _plainly_data(x):
    """Whether a cell surely is no heading and no password: numbers, a date, an amount, yes or no, an address."""
    x = x.strip()
    return bool(_NUMBERS.fullmatch(x) or x in ("TRUE", "FALSE") or "://" in x or _MAIL.search(x) or _entry(x))


def _headed(rows):
    """Whether the first row of several cells surely has the table's headings: none of them looks like a value, and under
    one of them most cells are plainly data. Two rows of words may be anything: "bank | moonlit"."""
    at = next((i for i, (_no, cells) in enumerate(rows) if len(_filled(cells)) > 1), None)
    if at is None:
        return False
    first = rows[at][1]
    if any(_plainly_data(x) or len(x) > 3 and len(x.split()) == 1 and _valued(x) for x in first if x.strip()):
        return False
    for c in _filled(first):
        below = [cells[c] for _no, cells in rows[at + 1:at + 1 + LOOK] if "".join(cells[c:c + 1]).strip()]
        if len(below) > 1 and 2 * sum(map(_plainly_data, below)) > len(below):
            return True
    return False
