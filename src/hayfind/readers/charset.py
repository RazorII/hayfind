"""charset.py: which character set a plain text file is written in, for files that don't say it (CSV).

  sniff(raw)    the name of the character set, as Python has it
  decode(raw)   the text, without a byte order mark; a replacement character for each byte that has no letter
  wide(raw)     the name when it is UTF-16 or UTF-32, else None
  plain(raw)    the text of a note or a page (.txt, .md, .html), always read as UTF-8 but for those two. Read as UTF-8
                they have zero bytes beside every letter, and no word and no secret in them would be found.
                Empty where many are left between the letters all the same: such a file is kept by its name. In a
                list of names or fields with zeros between them, they are blanks
  together(t)   the text without such zero bytes, where a file holds another encoding further on or none of these rules
                knew it: letters that stand one by one between them are put together again
  misread(raw)  whether plain gives another text than UTF-8 alone would
  sniff_names(raw)   the same as sniff() for file names out of an old archive, one a line, none of them UTF-8: Windows
                wrote those in the sets of DOS, so it knows cp850 and cp852 too

UTF-8, UTF-16 and UTF-32 are told by their marks and by whether the bytes can be nothing else. Among the older sets the
rule knows Thai (cp874) and the three most Mac and Windows files in Western and Central Europe have (cp1252, cp1250 and
Mac Roman): it reads the lines with letters beyond ASCII in each, and takes the one in which they fit some language's
letters, words and capitals best. One short line with a single such letter can come out wrong, prose or a table of two
rows hardly ever.

It looks at no more than SAMPLE bytes of those lines, so what follows may hold bytes that don't fit: they are replaced,
and never an error. A change to the rule has to be measured on files it wasn't made with.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import codecs
import re

SAMPLE = 65_536                     # bytes of lines with letters beyond ASCII that are looked at
LONG_LINE = 16_384                  # of one line, from a little before its first such letter
_BEFORE = 1_024

_WEST, _CENTRAL = ("cp1252", "mac_roman"), ("cp1250",)
# language: (the sets it is written in, its letters beyond a-z, common words and table headings)
_LANGUAGES = {
    "de": (_WEST, "äöüß", "der die das und ist nicht ein eine mit für auf von zu im den datum betrag name preis menge"),
    "fr": (_WEST, "àâæçéèêëîïôœùûüÿ",
           "le la les des une est et dans pour que qui sur avec du en date montant libellé prix nom"),
    "es": (_WEST, "áéíñóúüªº", "el la los las que una para con por del en es se fecha importe precio nombre cantidad"),
    "pt": (_WEST, "áâãàçéêíóôõúªº", "o a os as que uma para com por não do da em é data valor preço nome quantidade"),
    "it": (_WEST, "àèéìíòóùú", "il la gli che una per con di del non è sono data importo prezzo nome"),
    "no": (_WEST, "æøåéòôü", "og i er det som en på til av for med ikke jeg dato beløp pris navn antall"),
    "sv": (_WEST, "åäöé", "och i är det som en på till av för med inte datum belopp pris namn antal"),
    "nl": (_WEST, "éëïóöèü", "de het een en van is dat niet met voor op te datum bedrag prijs naam aantal"),
    "hu": (_CENTRAL, "áéíóöőúüű", "a az és egy hogy nem is van meg ha de dátum összeg név ár megnevezés"),
    "pl": (_CENTRAL, "ąćęłńóśźż", "i w na z się nie do to jest że oraz data kwota cena nazwa ilość"),
    "cs": (_CENTRAL, "áčďéěíňóřšťúůýž", "a v na se je že to s z do nebo datum částka cena název množství"),
    "sk": (_CENTRAL, "áäčďéíĺľňóôŕšťúýž", "a v na sa je že to s z do alebo dátum suma cena názov množstvo"),
    "hr": (_CENTRAL, "čćđšž", "i u na je se da za od su nije datum iznos cijena naziv količina"),
}
_LANGUAGES = {k: (sets, frozenset(a), frozenset(w.split())) for k, (sets, a, w) in _LANGUAGES.items()}
_SIGNS = frozenset("€„“”‚‘’–—…°«»·•£©®™²³½¼¾±×¿¡´\u00a0")
_WORD = re.compile(r"[^\W\d_]+")
_HIGH = re.compile(b"[\x80-\xff]")
_THAI, _THAI_CONSONANT = re.compile(b"[\xa1-\xfb]"), re.compile(b"[\xa1-\xce]")      # as cp874 has them
_THAI_RUN = re.compile(b"[\xa1-\xfb]{3,}")


_SCRIPTS = re.compile("[\t\n\r -~\u00a0-\u058f\u0591-\u05f4\u0600-\u09ff\u0a01-\u0cff\u0d01-\u10ff"
                      "\u1e00-\u1fff\u2010-\u2027\u2030-\u205e\u20a0-\u20bf\u2100-\u22ff"
                      "\u3000-\u30ff\u3105-\u312f\u3400-\u9fff\uac00-\ud7a3\uff00-\uffef"
                      "\U0001f300-\U0001faff\U00020000-\U0003134f]")        # what texts are written in; a line break
                                                         # read the wrong way round (0A00, 0D00) isn't
_PARTED = re.compile("(?:[^\0]\0{1,3}){8,}[^\0]?")
_ZEROS = re.compile("\0+")
_GAP = re.compile("[^\0]\0{1,15}(?=[^\0])")                       # a longer one is a hole in a file, as in a log


def _is_text(raw):
    """Whether bytes read as UTF-8, with next to no control characters but zeros."""
    try:
        t = codecs.getincrementaldecoder("utf-8")().decode(raw)          # it may be cut in the middle of a letter
    except UnicodeDecodeError:
        return False
    return sum(c < " " and c not in "\0\t\n\r\f\v\x1b" for c in t) * 50 <= len(t)


def _reads_as(raw, name):
    """The share of what are letters and signs of some script when the bytes are read so; 0 when they can't be."""
    try:
        t = codecs.getincrementaldecoder(name)().decode(raw)
    except UnicodeDecodeError:
        return 0
    return len(_SCRIPTS.findall(t)) / max(1, len(t))


def _partly(head):
    """UTF-8 with lines in UTF-16 among it: ASCII stands on both sides of so many pairs that it can't be chance."""
    pairs = sum(x != 0 != y for x, y in zip(head[::2], head[1::2]))
    return pairs >= 32 and pairs * 20 > len(head) and _is_text(head)


def _utf16(head):
    """UTF-16 without a mark, None when it isn't: the zero bytes stand on one side only, or, where they are few, it
    reads as text that way and not as UTF-8 or in an 8-bit set."""
    if len(head) < 4 or b"\0" not in head:
        return None
    zeros = [head[i::2].count(0) / max(1, len(head[i::2])) for i in (0, 1)]
    if max(zeros) > .3 and min(zeros) < .05 and not _partly(head):
        return "utf-16-le" if zeros[1] > zeros[0] else "utf-16-be"
    for name, side in (("utf-16-le", 1), ("utf-16-be", 0)):          # few zero bytes, as in Thai: it must read as text
        if zeros[side] and not zeros[1 - side]:
            try:
                t = head[:len(head) & ~1].decode(name)
            except UnicodeDecodeError:
                continue
            if sum("\u0e00" <= c <= "\u0e7f" or 31 < ord(c) < 0x250 or c in "\r\n\t" for c in t) > .95 * len(t):
                return name
    if _is_text(head):
        return None
    good, name = max((_reads_as(head, n), n) for n in ("utf-16-be", "utf-16-le"))
    if good < .95:
        return None
    # A blank is the lower half of a letter one time in a hundred; in an 8-bit set there's one in every word, or, in one
    # for Thai or Japanese, nearly every byte is over 127.
    low, high = (head[1::2], head[::2]) if name == "utf-16-be" else (head[::2], head[1::2])
    odd = sum(x == 32 and y != 0 for x, y in zip(low, high))
    over = sum(x > 127 and y > 127 for x, y in zip(low, high))
    return name if odd * 25 <= len(high) and over * 4 <= 3 * len(high) else None


def _utf32(head):
    """UTF-32 without a mark: next to nothing else can be read as it."""
    head = head[:len(head) & ~3]
    for name in ("utf-32-le", "utf-32-be"):
        if len(head) >= 8 and _reads_as(head, name) > .95:
            return name
    return None


def _part(raw, at, end):
    """What is looked at of a long line."""
    high = _HIGH.search(raw, at, end)
    start = max(at, high.start() - _BEFORE) if high else at
    return raw[start:min(end, start + (LONG_LINE if high else _BEFORE))]


def _sample(raw):
    """The first three lines and those with a byte over 127, up to SAMPLE bytes, found without splitting the file."""
    lines, size, at = [], 0, 0
    while at <= len(raw) and size <= SAMPLE:
        if len(lines) >= 3:
            high = _HIGH.search(raw, at)
            if not high:
                break
            at = raw.rfind(b"\n", at, high.start()) + 1 or at
        end = raw.find(b"\n", at)
        end = len(raw) if end < 0 else end
        line = raw[at:end] if end - at <= LONG_LINE else _part(raw, at, end)
        lines.append(line)
        size += len(line)
        at = end + 1
    return b"\n".join(lines)


def _is_thai(sample):
    try:
        sample.decode("cp874")
    except UnicodeDecodeError:
        return False
    thai = len(_THAI.findall(sample))
    return (thai > .95 * sum(c > 127 for c in sample) and sum(len(w) for w in _THAI_RUN.findall(sample)) > .8 * thai
            and len(_THAI_CONSONANT.findall(sample)) > .4 * thai)


def _european(sample, dos={}):
    best = (-9, "cp1252")
    for name in ("cp1252", "cp1250", "mac_roman", *dos):
        t = sample.decode(name, "replace")
        low = t.lower()
        odd = [c for c in low if ord(c) > 127]
        inside = sum(y in _SIGNS and y != "’" and x.isalpha() and z.isalpha() for x, y, z in zip(low, low[1:], low[2:]))
        capitals = sum(x.islower() and y.isupper() and ord(y) > 127 for x, y in zip(t, t[1:]))
        words = _WORD.findall(low)
        for sets, letters, common in _LANGUAGES.values():
            if dos.get(name, name) not in sets:
                continue
            fit = sum(1 if c in letters else .8 if c in _SIGNS else -1 for c in odd) - 2 * capitals - 2 * inside
            score = fit / len(odd) + min(1.0, 4 * sum(w in common for w in words) / max(1, len(words)))
            if score > best[0] + 1e-9:
                best = (score, name)
    return best[1]


def wide(raw):
    if raw[:4] in (b"\xff\xfe\0\0", b"\0\0\xfe\xff"):
        return "utf-32"
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"
    return _utf32(raw[:4096]) or _utf16(raw[:4096])


def together(text):
    return _PARTED.sub(lambda m: m.group().replace("\0", ""), text) if "\0" in text else text


def plain(raw):
    text = together(raw.decode(wide(raw) or "utf-8", "replace"))
    if "\0" in text and sum(1 for _ in _GAP.finditer(text)) * 10 > len(text) - text.count("\0"):
        return _ZEROS.sub(" ", text) if _is_text(raw) and _is_list(text) else ""
    return text


def _is_list(text):
    """Whether zeros part names or fields: most are longer than one letter. Never do four of one letter follow each
    other, or eight of up to three, as the pieces of a word that is cut up would."""
    sizes = [len(part.strip()) for part in _ZEROS.split(text)]
    cut = any(max(sizes[i:i + n]) <= most for n, most in ((4, 1), (8, 3)) for i in range(len(sizes) - n + 1))
    return sum(n < 2 for n in sizes) * 2 < len(sizes) and not cut


def misread(raw):
    return wide(raw) is not None or b"\0" in raw and plain(raw) != raw.decode("utf-8", "replace")


def sniff(raw):
    if raw[:3] == b"\xef\xbb\xbf":
        return "utf-8-sig"
    name = wide(raw)
    if name:
        return name
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    sample = _sample(raw)
    return "cp874" if _is_thai(sample) else _european(sample)


def sniff_names(raw):
    sample = _sample(raw)
    return "cp874" if _is_thai(sample) else _european(sample, {"cp850": "cp1252", "cp852": "cp1250"})


def decode(raw):
    return together(raw.decode(sniff(raw), "replace"))
