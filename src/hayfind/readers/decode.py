"""decode.py: the text of a mail part's or a web page's bytes, whatever charset its label names.

Apart from common, which reads the profile: a file's reader runs in a process of its own that never sees the home
folder. common.decode_text is this one.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import codecs
import itertools
import re
import unicodedata
from collections import Counter

_CODE_PAGE = re.compile(r"(?:x-)?(?:cp|ms|win|windows|ibm|dos)-?(\d{3,5})\Z")
# Names in use that Python has under another one: RFC 1556's two for Hebrew (the letters' order, not other bytes), and
# IANA's for Microsoft's Shift JIS.
_ALIASES = {"iso-8859-8-i": "iso-8859-8", "iso-8859-8-e": "iso-8859-8", "windows-31j": "cp932"}
# Read as browsers read them: as the Windows code page that has the same letters, and more where these have none.
_WIDER = {"iso8859-1": "cp1252", "tis-620": "cp874", "iso8859-11": "cp874"}
_MARK = re.compile("[\u2010-\u2026]")                    # dashes, curly quotes, bullet, ellipsis
_ACCENT = re.compile("[a-z]{0}|{0}[a-z][a-z]".format("[\xc0-\xd6\xd8-\xf6\xf8-\u024f\u1e00-\u1eff]"))
_SMALL_LATIN = re.compile("[\xdf-\xf6\xf8-\xff]")


def _can_encode(ch, codec):
    try:
        return bool(ch.encode(codec))
    except UnicodeError:
        return False


def _as_utf8(raw, text, codec):
    """decode_text's rule: the bytes read as UTF-8 where they are UTF-8 under a wrong label, else None; `text` is what
    they read as in the label's charset."""
    utf8 = raw.decode("utf-8", "replace")
    count = Counter(c for c in utf8 if c > "\x7f")
    chars = [c for c in count if c != "\ufffd" and unicodedata.category(c) not in ("Cc", "Cn", "Co")]
    good = sum(count[c] for c in chars)
    if good < 4 * (sum(count.values()) - good):          # one bad byte can cost three characters
        return None
    if text.replace("\ufffd", "").isascii() or _MARK.search(utf8):
        return utf8
    need = 3 if _SMALL_LATIN.search(text) else 1         # more where the label reads small accented letters itself
    if len(list(itertools.islice(_ACCENT.finditer(utf8), need))) == need:
        return utf8
    known = sum(_can_encode(c, codec) for c in chars)
    if known > 1 and len(utf8) < len(text):
        return utf8
    signs = sum(unicodedata.category(c)[0] not in "LM" for c in set(text) if "\x7f" < c != "\ufffd")
    few = 2 * signs >= len(chars) or "\ufffd" in text and "\ufffd" not in utf8
    return utf8 if len(chars) >= (3 if few else 12) else None


def decode_text(raw, charset):
    """A mail part's or a web page's bytes as text: read in the charset the label names, else as UTF-8, a replacement
    character for each byte that has no letter. Python doesn't know every name in use (windows-874, Outlook's for
    Thai mail, only from 3.14, and x-windows-874 not even then), so an unknown one is tried again as cp<its number>,
    without its "x-", or by _ALIASES.

    The label can be wrong. The bytes are read as UTF-8 instead where that loses at most one in five of the characters
    beyond ASCII and gives what another charset's bytes hardly ever give by accident: a dash, a curly quote or an
    ellipsis; an accented letter beside small ones (three where the label reads small accented letters too); two
    characters the label's charset has, in a text shorter than the label's; or many different characters (twelve; three
    where the label loses some or reads mostly signs). Also where the label reads nothing beyond ASCII. Pure ASCII
    bytes always follow the label.

    A few short words can be either. Those stay with the label when UTF-8 shows none of that (a Chinese word under a
    Thai or Japanese label, whether or not Python knows its name; a word in capitals with one accent), and come out as
    UTF-8 when it does though the label was right (half-width katakana or a Polish word before a sign, a Thai word
    joined to a Latin one, a Polish, Thai, Korean or Chinese word with a damaged byte)."""
    name = (charset or "utf-8").strip().lower().replace("_", "-")
    page = _CODE_PAGE.match(name)
    other = "cp" + page.group(1) if page else name[2:] if name.startswith("x-") else _ALIASES.get(name, name)
    for n in (name, other, "utf-8"):
        try:
            codec = codecs.lookup(n).name
            codec = _WIDER.get(codec, codec)
            if codec == "punycode":                      # for the names of hosts: no charset for text, and very slow
                raise LookupError(n)
            text = raw.decode(codec, "replace")
            break
        except (LookupError, ValueError):                # unknown, or no charset for text ("hex", "undefined")
            pass
    if codec.startswith("utf-8") or raw.isascii():
        return text
    return _as_utf8(raw, text, codec) or text
