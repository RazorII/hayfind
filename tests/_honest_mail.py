"""_honest_mail.py: invented mails and web pages in the many shapes that honest programs write them.

    mails(seed, count), pages(seed, count)   (what, bytes), the same ones for the same seed

Every word, name and address is invented. Letters beyond ASCII are Latin, Greek, Cyrillic, Hebrew and Japanese.
stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import base64
import quopri
import random

WORDS = {
    "us-ascii": "heron lantern otter quarry ledger violet harbour the a of and 12 4.50 A-17 x=y".split(),
    "iso-8859-1": "h\u00e9ron lanterne \u00fcber Stra\u00dfe caf\u00e9 na\u00efve gar\u00e7on \u00c5ngstr\u00f6m".split(),
    "windows-1252": "\u201cquoted\u201d it\u2019s \u20ac40 \u2013 d\u00e9j\u00e0 vu\u2026".split(),
    "iso-8859-2": "\u017c\u00f3\u0142w \u0142\u0105ka \u010desk\u00fd \u0159eka d\u0151l\u0151".split(),
    "iso-8859-7": "\u03b1\u03b2\u03b3\u03ac \u03bb\u03af\u03bc\u03bd\u03b7 \u03c0\u03bf\u03c5\u03bb\u03af".split(),
    "koi8-r": "\u0446\u0430\u043f\u043b\u044f \u0444\u043e\u043d\u0430\u0440\u044c \u0432\u044b\u0434\u0440\u0430".split(),
    "windows-1255": "\u05e9\u05dc\u05d5\u05dd \u05d0\u05d2\u05dd".split(),
    "iso-2022-jp": "\u9dfa \u63d0\u706f \u6e56".split(),
    "shift_jis": "\u9dfa \u63d0\u706f \u6e56".split(),
    "utf-8": "\u9dfa \u03bb\u03af\u03bc\u03bd\u03b7 \U0001f426 caf\u00e9 \u201cq\u201d plain".split(),
    "utf-16": "heron caf\u00e9".split(),
}
NAMED = {"utf-16": None}                                 # not used in a header
LABELS = {"iso-8859-1": ("iso-8859-1", '"ISO-8859-1"', "latin1", "x-unknown"),
          "utf-8": ("utf-8", '"UTF-8"', "utf8", "us-ascii"),
          "windows-1252": ("windows-1252", "cp1252", "iso-8859-1")}


class _Made(object):
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.nl = "\n"

    def pick(self, *xs):
        return self.r.choice(xs)

    def text(self, charset, n):
        own = WORDS[charset] + WORDS["us-ascii"]
        return " ".join(self.r.choice(own) for _ in range(n))

    def lines(self, charset):
        return [self.pick("", "  ", "\t", "> ", "- ") + self.text(charset, self.r.randint(0, 14))
                + self.pick("", "", " ", "\x0c", "\x07", "\u00a0" if charset == "utf-8" else "")
                for _ in range(self.r.randint(0, 25))]

    # ---------------------------------------------------------------- headers

    def word(self, charset, text):
        """An encoded word, or more in a row."""
        try:
            raw = text.encode(charset)
        except UnicodeError:
            charset, raw = "utf-8", text.encode("utf-8")
        out, step = [], self.pick(12, 30, 45)            # may split a letter, as many programs do
        for i in range(0, len(raw), step):
            part = raw[i:i + step]
            if self.r.random() < 0.5:
                out.append("=?%s?%s?%s?=" % (charset, self.pick("B", "b"), base64.b64encode(part).decode("ascii")))
            else:
                out.append("=?%s?Q?%s?=" % (charset, "".join(
                    chr(b) if chr(b).isalnum() and b < 128 else "_" if b == 32 else "=%02X" % b for b in part)))
        return self.pick(" ", self.nl + " ", self.nl + "\t").join(out)

    def said(self, n):
        c = self.pick(*[c for c in WORDS if c not in NAMED])
        t = self.text(c, n)
        way = self.r.random()
        if t.isascii():
            return t if way < 0.8 else self.word("utf-8", t)
        return self.word(c, t) if way < 0.85 else t      # as it is, without a word on its charset

    def person(self):
        a = "p%d@example.org" % self.r.randint(1, 999)
        n = self.said(self.r.randint(1, 3))
        return self.pick(a, "<%s>" % a, "%s <%s>" % (n, a), '"%s" <%s>' % (n.replace('"', ""), a), "%s (%s)" % (a, n),
                         '"Heron, Ada" <%s>' % a, "Friends: %s;" % a, "undisclosed-recipients:;")

    def heads(self):
        out = []
        for name, value in (
                ("From", self.person()),
                ("To", ("," + self.pick(" ", self.nl + " ", self.nl + "\t")).join(
                    self.person() for _ in range(self.pick(1, 1, 2, 5, 40)))),
                ("Subject", self.pick("Re: ", "", "Fwd: ") + self.said(self.r.randint(0, 20))),
                ("Date", self.pick("Mon, 1 Dec 2025 10:00:00 +0100", "Tue, 02 Dec 2025 09:30:00 GMT", "2025-12-03 08:00",
                                   "Wed, 3 Dec 2025 08:00:00 +0100 (CET)", "yesterday", "")),
                ("Cc", self.person()), ("X-Long", self.text("us-ascii", 200)),
                ("Message-ID", "<%d@example.org>" % self.r.randint(1, 10**9)),
                ("Received", "from a.example.org by b.example.org; Mon, 1 Dec 2025 10:00:00 +0100"),
                ("DKIM-Signature", "v=1; a=rsa-sha256; d=example.org; b=" + "Ab1" * 60), ("MIME-Version", "1.0")):
            if self.r.random() < 0.93:
                out.append(self.pick(name, name, name.upper(), name.lower()) + ":"
                           + self.pick(" ", " ", "", "  ") + value)
        self.r.shuffle(out)
        return out + (["From: the second one <p2@example.org>"] if self.r.random() < 0.03 else [])

    # ---------------------------------------------------------------- bodies

    def page(self, charset="utf-8", rows=6):
        r, out = self.r, []
        t = lambda n: self.text(charset, n).replace("<", "&lt;")  # noqa: E731
        head = self.pick("", "<title>%s</title>" % t(3), "<title>a\n b &amp; c</title><style>p > a {}</style>",
                         "<meta charset=%s><script>if (a < b) { x('</p>') }</script>" % charset)
        for _ in range(r.randint(0, rows)):
            out.append(self.pick(
                lambda: "<p>%s<br>%s</p>" % (t(8), t(3)), lambda: "<h%d class=a>%s</h2>" % (r.randint(1, 6), t(3)),
                lambda: "<ul><li>%s<li>%s</ul>" % (t(2), t(2)),
                lambda: "plain %s &nbsp;&euro;&#8364;&#x3b1; &copy &bogus;" % t(4),
                lambda: '<a href="https://example.org/%d?a=1&amp;b=2" title=\'x\'>%s\n %s</a>' % (
                    r.randint(1, 99), t(2), t(1)),
                lambda: "<a href=notes%%20%d.pdf>Notes %d.pdf</a>" % (r.randint(1, 9), r.randint(1, 9)),
                lambda: "<a name=x>%s</a>" % t(1),
                lambda: "<table>%s</table>" % "".join("<tr>%s</tr>" % "".join("<td>%s" % t(2) for _ in range(5))
                                                      for _ in range(self.pick(1, 3, 40))),
                lambda: "<!-- %s --><![CDATA[x]]><?php echo 1 ?>" % t(3),
                lambda: "<pre>  a\n    b\n</pre>\n\n\n\n<hr/>",
                lambda: "<b>un<i>closed %s" % t(2), lambda: "a < b and <3 & 4 > 2 </",
                lambda: "<P CLASS=Mso>&nbsp;</P>" * 5,
                lambda: "<div\n style='x: \"y\"'>%s</div>" % t(5), lambda: "<a href='x.docx'><b>x</b>.docx</a>")())
        body = self.pick("\n", "", "\n\n\n").join(out)
        return self.pick("<!DOCTYPE html>\n", "") + self.pick("<html><head>%s</head><body>%s</body></html>", "%s%s",
                                                              "<html>%s<body>%s") % (head, body)

    def leaf(self, kind=None, charset=None):
        """(header lines, bytes)."""
        r = self.r
        charset, kind = charset or r.choice(list(WORDS)), kind or self.pick("plain", "plain", "html", "calendar")
        text = self.page(charset) if kind == "html" else self.nl.join(self.lines(charset))
        raw = text.encode(charset, "replace")
        cte = self.pick("quoted-printable", "base64", "base64") if charset == "utf-16" else self.pick(
            "7bit", "8bit", "quoted-printable", "base64", "BASE64", None)
        if (cte or "").lower() == "base64":
            raw = base64.encodebytes(raw).replace(b"\n", self.nl.encode())
        elif cte == "quoted-printable":
            raw = quopri.encodestring(raw).replace(b"\n", self.nl.encode())
        label = self.pick(*LABELS.get(charset, (charset, '"%s"' % charset.upper())))
        heads = ["Content-Type: text/%s%s" % (kind, self.pick(
            "; charset=" + label, ";%s charset=%s; format=flowed" % (self.nl, label),
            "" if charset == "us-ascii" else "; charset=" + label))]
        if self.r.random() < 0.1:
            heads = []
        return heads + (["Content-Transfer-Encoding: " + cte] if cte else []) + (
            ["Content-Disposition: inline"] if r.random() < 0.2 else []), raw

    def attachment(self):
        name = self.pick("offer.pdf", '"a b.pdf"', '"%s.pdf"' % self.word("utf-8", "caf\u00e9"))
        heads = ["Content-Type: %s; name=%s" % (self.pick("application/pdf", "image/png", "text/plain"), name),
                 "Content-Transfer-Encoding: base64",
                 self.pick("Content-Disposition: attachment; filename=" + name,
                           "Content-Disposition: attachment;%s filename*=UTF-8''caf%%C3%%A9.pdf" % self.nl,
                           "Content-ID: <i1>")]
        return heads, base64.encodebytes(bytes(self.r.randrange(256) for _ in range(300)))

    def parts(self, depth=0):
        """The body of a mail: (header lines, bytes)."""
        way = self.r.random()
        if way < (0.45 if not depth else 0.6):
            return self.leaf()
        if way > 0.97:
            heads, raw = self.parts(3)
            inside = self.nl.join(self.heads() + heads).encode("utf-8") + self.nl.encode() * 2 + raw
            return ["Content-Type: message/rfc822"], inside
        kind = self.pick("mixed", "alternative", "related", "signed", "report")
        inner = [self.leaf("plain"), self.leaf("html")] if kind == "alternative" else [
            self.parts(depth + 1) if depth < 3 else self.leaf()] + [
            self.pick(self.attachment, self.leaf)() for _ in range(self.r.randint(0, 3))]
        mark = "b%d.%d=" % (depth, self.r.randint(0, 10**6))
        nl = self.nl.encode()
        raw = self.pick(b"", b"This is a message in many parts." + nl)
        for heads, body in inner:
            raw += b"--" + mark.encode() + nl + nl.join(h.encode("utf-8") for h in heads)
            raw += nl * (2 if heads else 1) + body + nl
        raw += b"--" + mark.encode() + b"--" + nl if self.r.random() < 0.95 else b""
        return ['Content-Type: multipart/%s;%sboundary="%s"' % (kind, self.pick(" ", self.nl + "\t"), mark)], raw

    def mail(self):
        self.nl = self.pick("\r\n", "\n")
        heads, raw = self.parts()
        lines = self.heads() + heads
        self.r.shuffle(lines)
        name = self.pick("utf-8", "utf-8", "iso-8859-1")     # headers written as they are, in one charset or another
        out = self.nl.join(lines).encode(name, "replace") + self.nl.encode() * 2 + raw
        if self.r.random() < 0.03:
            out = b"From p1@example.org Mon Dec  1 10:00:00 2025" + self.nl.encode() + out
        return out if self.r.random() < 0.97 else out[:self.r.randint(0, len(out))]     # one not saved to its end


def mails(seed, count):
    return [("mail %d.%d" % (seed, i), _Made("m%d.%d" % (seed, i)).mail()) for i in range(count)]


def pages(seed, count):
    out = []
    for i in range(count):
        m = _Made("p%d.%d" % (seed, i))
        charset = m.pick("utf-8", "utf-8", "utf-8", "us-ascii", "iso-8859-1", "windows-1252")
        raw = m.page(charset, m.pick(2, 10, 60)).encode(charset, "replace")
        out.append(("page %d.%d" % (seed, i), raw.replace(b"\n", m.pick(b"\n", b"\r\n", b"\r"))))
    return out
