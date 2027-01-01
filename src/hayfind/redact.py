"""redact.py: the secret scan every piece of text passes before the index stores it.

gitleaks 8.30.1 (/opt/homebrew/bin/gitleaks) scans staged files: gitleaks' default rules plus
redact_rules.RULES. Each finding's span is located from the report's positions alone (gitleaks'
--redact keeps the secret itself out of its report) and replaced with `[redacted: <RuleID>]`. Then:

  * a chunk whose span can't be located is withheld whole: its text becomes
    `<Source> · <doc_id> [chunk withheld: secret scan]`, never its own header (the header can be where
    the secret is: a note's first line, a reminder's text);
  * every redacted item is scanned a second time, and one that still has a finding is withheld too, so a
    change in gitleaks' position semantics can never let a secret through;
  * every staged item ends with a per-scan canary token that only that scan's extra rule matches: gitleaks
    silently skips a file whose bytes look like a binary type, and an item whose canary isn't found was never
    read, so it is withheld like an unplaceable one (rule `ls-unscanned`);
  * a document's non-chunk text (title, path, extra strings, links, session-file paths, and the names in its places,
    a sheet's or a slide's title) is scanned as one "meta item" of tagged lines; a finding in `path:` refuses the
    document (the path is also its id);
  * the card rule, the one rule a TOML can't express (a card number that passes Luhn, has a card prefix and
    length, and a card word nearby; in a chunk, a line that starts with one of its reader's card_exempt_keys is
    left alone), runs in the scan over each chunk, over the text a reader's windows were cut from and over a
    document's sections joined (below), then once again over each redacted chunk as the scan left it, what it finds
    there put on every chunk holding a part of it (_cards_after); it reads a document's title, extra strings, links
    and session-file paths alone, and a number it found in the document's chunks is redacted in those too; one in
    the path refuses it.
  * an item of FRAGMENT_MIN_BYTES or more is staged as overlapping slices, since gitleaks reads a file that
    big in fragments and never reports a secret across a cut: each slice is under that size with its prefix
    lines and canary tail, slices overlap by more than twice the longest stretch any rule needs to see whole
    in that item (_window_bound), and each finding is mapped back to the item once; an item is withheld
    (rule `ls-unsliceable`) where no slicing is shown safe: no such overlap fits, a finding longer than that
    stretch (a decoded one, reported as its whole encoded segment) meets a cut uncovered, or the scanner
    isn't the version they hold for (SCANNER.measured). A document whose meta item is withheld so is kept with its
    meta withheld when its path line, which redact_docs scans alone too, comes back clean.
  * a reader's windows (common.windows) can cut a secret so that no chunk holds all of it, or keep it from the
    words its rule needs: one document's chunks that are windows of one text are joined back and scanned again in
    seams around their cuts, and every finding of a seam is redacted in every chunk that holds a part of it, as
    for the one text ("windows cut from one text", below); the two chunks beside a cut no seam can hold with all
    it needs around it are withheld (ls-unsliceable). A chunk sees its window's edges another way than the text
    does (its header before the window, nothing after it), so every finding one chunk keeps is redacted in every
    other chunk of that text holding a part of it too, and the card rule reads the joined text as well.
  * a reader that cuts a text at its headings (or into pages or turns) keeps a rule's words in one section from its
    match in the next: a document's sections are joined back by a line break, with the headings its reader put in
    no chunk, and the card rule reads that text; gitleaks reads it again only in a window around each join,
    _join_reach() characters on each side, where the window holds the words of a rule that needn't have them in its
    match. Such a rule's match within 100 characters of its words lies in the window with them, and in a window the
    app-password rule keeps a match only that near its words. Every finding is redacted in every chunk holding a
    part of it (_doc_seams).
  * each chunk's header line, and a document's extra strings, links and session-file paths, can repeat a heading
    or other text of its chunks: the text of every finding in a document's chunks or in those windows (a heading in
    no chunk included) is redacted in those too, except inside the document's path or title as they stand there;
    an app password's, which has the shape of ordinary words, only in the header lines of the chunks under a
    heading it was found in. Such a text never changes the title or refuses the document: the meta item's own scan
    and the card rule judge those (redact_docs).

  * Markdown lets a backslash stand before any ASCII punctuation, and shows the character alone: a key written with
    such escapes matches no rule as it stands. Every text above that holds one is scanned a second time without them
    (_plain), beside the text itself and in the second pass too, and what is found only there is redacted in the text
    as it's written, escapes and all. A scan of the text without its escapes that fails withholds as one of the text.
  * most of gitleaks' rules take a key only where white space, a quotation mark, a backtick, a semicolon or the text's
    end comes right after it, so in "the key is <key>." they find none. In that second reading closing punctuation
    right after a word that may be a key (_closings) is blanks, as many as it has characters, and so is a blank gitleaks
    doesn't know, such as one that doesn't break; a text without escapes that holds such a word is read a second time for
    it. After a key with a beginning of its own (_inner) one such mark counts whatever follows it, and `<`, `&`, `#`,
    `@` and every character that isn't ASCII do too, as in a line of a table, a link or a page's source; before an Azure
    key a mark counts as well. The punctuation stays in the text: the key alone goes.

Fail closed: a missing binary, a crash, a timeout or an unreadable report raises SecretScanError, and the
collector stores nothing from that batch. The staged files are deleted in a finally block.

Most callers want redact_docs(), which does all of the above for a batch of Docs.

gitleaks' positions, pinned by test_s_foundation.py on planted fake keys (gitleaks 8.30.1): line numbers
are 1-based; columns count bytes of the UTF-8 text and the end is inclusive; on line 1 a column is
1-based, on every later line it counts the newline before the line too (one more). Decoded findings
(base64, percent) point at the encoded text.

Every scan checks them on the gitleaks it runs, since an upgrade could count another way and misplace a
redaction: each item's canary must sit alone on its line n+2, at columns 2 to len(canary)+1, and a probe
file staged beside the items (never stored) must give its canary on line 1 and again on line 2, each after
a fixed multibyte prefix, at the byte columns those rules give (_check_canaries, _check_probe). For a canary
starting FRAGMENT_MIN_BYTES or more into its file, columns 1 to len(canary) are accepted as well, since 8.30.1
may begin a fragment there and count it by line 1's rule; for such items the probe, not the item check,
proves the column rules (since big items are sliced, only an item of 99,997 to 99,999 bytes, or in the
check pass one that redacting made that long or longer, is staged with its canary that far in). Any other
answer, a missing probe finding included, raises SecretScanError: the
batch stores nothing. An item whose own canary doesn't come back at all is withheld alone (ls-unscanned,
above).

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import bisect
import collections
import contextlib
import dataclasses
import hashlib
import json
import os
import re
import shutil
import tempfile
import urllib.parse
from pathlib import Path

from hayfind import common as C
from hayfind import members
from hayfind import places
from hayfind import redact_rules as R
from hayfind import scanner
from hayfind.readers import charset
from hayfind.scanner import SecretScanError

SCANNER = scanner.pick()                # Betterleaks, or gitleaks where that isn't installed
TIMEOUT_S = 900
MAX_ITEM_BYTES = 4 * 1024 * 1024        # gitleaks skips files over --max-target-megabytes 5: nothing may slip by
CARD_RULE = "card-number"
CANARY_RULE = R.CANARY_RULE             # the per-scan token every staged file ends with (_stage)
UNSCANNED = "ls-unscanned"              # the rule id an item gets when its canary didn't come back
# The probe line's prefix: characters of 2, 3 and 4 UTF-8 bytes and a space (10 bytes, 4 characters, 5 UTF-16
# units), so a gitleaks counting characters or UTF-16 units instead of bytes reports other columns (_probe_text).
PROBE_PREFIX = "".join(chr(c) for c in (0xE9, 0x20AC, 0x1D11E, 0x20))
# No fragment gitleaks 8.30.1 reads a file in starts before this offset: the first fragment is at least this long
# (later ones are 28,672 bytes when no blank line ends one sooner). A finding that starts a fragment is counted by
# line 1's rule (one less), and where a fragment starts depends on the data: measured, a canary starting 125,000
# bytes into a one-line item comes back at columns 1 to 40 on its right line (_check_canaries). gitleaks never
# reports a secret across a cut, so an item whose UTF-8 text is this long or longer is never staged whole:
# scan_and_redact stages it as overlapping slices, each read as one fragment (_slice_plan).
FRAGMENT_MIN_BYTES = 100000


class _Unmappable(Exception):
    pass

# ------------------------------------------------------------------ Markdown's escapes

# A run of backslashes right before a character Markdown lets one escape (CommonMark: any ASCII punctuation). The whole
# run: a JSON string that holds Markdown, and a meta line (_esc), have two for each. One before a letter or a digit is
# text (C:\\Users, \\alpha, \\d, a string's \\n) and stays. The pattern reads a run once however long it is.
_ESCAPES = re.compile(r"(?<!\\)\\+(?!\\)(?=[!-/:-@\[\]^_`{|}~])")
# What a regular expression for a link's password or token looks like once its escaped slashes are plain ones: a
# character class or a dot with its count, a group that starts with (?. It's no password.
_PATTERN_ONLY = re.compile(r"\[\^?[^\]\s]+\][+*?{]|\(\.[+*]|\(\?[:=!<P]")
_PATTERN_RULES = ("ls-url-userinfo", "sidekiq-sensitive-url", "ls-url-credential")


# Closing punctuation after a key. gitleaks 8.30.1 ends 151 of its 221 default rules with a character it wants to see
# there: a blank, one of ` ' " ; or a written \n or \r, or the text's end. So those marks need nothing; these do:
#   . , : ! ?     a sentence goes on or ends
#   ) ] } >       a bracket closes
#   * ~ |         Markdown's bold, struck-out text and a table's cell without blanks
#   \             Markdown's line break, at a line's end (not the \ of a written \n)
#   ” ’ » “ ‘ « › ‹ …   the quotation marks gitleaks doesn't know (some languages close with “ or «), and the ellipsis
# Never - _ = + / or %, which a key can end with. What comes after them has to be white space, a written line break or
# the end; other marks may stand between (_CLOSING's second part: `**".`). Both runs are read once, however long. After
# a key with a beginning of its own anything may follow the mark (_inner). gitleaks knows ASCII's white space only, so a
# blank of another kind (_BLANKS: one that doesn't break, narrow, wide or without width, a separator of lines or
# paragraphs, a byte order mark) counts by itself, like a mark with white space after it.
_CLOSING_MARKS = r".,:!?)\]}>*~|”’»“‘«›‹…"
_BLANKS = "\u00a0\u2000-\u200b\u2028\u2029\u202f\u3000\ufeff"
_CLOSING = re.compile(r"(?=((?:[%s]|\\(?![nrt]))+))\1(?=([%s`'\";]*))\2(?=[\s%s]|\\[nrt]|\Z)|([%s])"
                      % ((_CLOSING_MARKS,) * 2 + (_BLANKS,) * 2))
# A run of characters keys are made of, dots and colons inside included.
_KEY_RUN = re.compile(r"(?<![0-9A-Za-z_.=+/%|~:-])[0-9A-Za-z_.=+/%|~:-]{10,}")
# What the rules of those 151 that need no other word near begin with, or are recognised by; 18 characters is the shortest
# such key. test_s_punctuated_keys compares this with the rules of the gitleaks that runs.
_KEY_HEAD = re.compile(
    r"(?<![0-9A-Za-z_])(?=[0-9A-Za-z_.=+/%|~-]{18})(?:p8e-|LTAI|sk-ant-|ATATT3|ABSK|v1\.0-[a-f0-9]{24}-|dapi[a-f0-9]{32}|"
    r"do[op]_v1_|EAA[ACM]|sq0atp-|fo1_|fm1[ar]_|fm2_|AIza|HRKU-AA|hf_|api_org_|ico-|s-s4t2(?:ud|af)-|ntn_[0-9]|"
    r"API-[A-Z0-9]{26}|sk-(?:proj|svcacct|admin)-|sk-[a-zA-Z0-9]{20}T3BlbkFJ|PMAK-|pnu_|pul-|rdme_|rubygems_|tk-us-|"
    r"SG\.|xkeysib-|sntryu_|sm_[aps]at_|shippo_(?:live|test)_|[sr]k_(?:test|live|prod)_|hv[bs]\.|s\.[A-Za-z0-9]{24}|"
    r"(?i:npm_|dor_v1_|glc_|glsa_|sgp_|pscale_(?:tkn|oauth|pw)_|ey[a-z0-9]{17})|"
    r"(?:sc|ext|scauth|authress)_[A-Za-z0-9]{5,30}\.|[0-9]{15,16}[|%]|[0-9A-Fa-f]{40}(?![0-9A-Za-z_])|"
    r"[A-Za-z0-9]{6}_[A-Za-z0-9]{29}_mmk)|[0-9]Q~[0-9A-Za-z_~.-]{31}")
# The other rules need a word such as token or a service's name, then one of these signs, at most five blanks, quotation
# marks or = signs, and the key. Not the colon of a redaction mark (_MARK).
_SIGN_BEFORE = re.compile(r"(?:(?<!\[redacted):|[=>,]|\|\|)[`'\"\s=]{0,5}\Z")
_SIGN_IN = re.compile(r"(?:[=:]|\|\|)(?!//)")
_HAS_DIGIT, _HAS_LETTER = re.compile(r"[0-9]"), re.compile(r"[A-Za-z]")


def _may_be_key(t, a, z):
    """Whether t[a:z], a _KEY_RUN before closing punctuation, may be a key to one of gitleaks' rules: it has a key's own
    beginning (_KEY_HEAD), or a sign stands before it or in it and what follows has the 10 characters and the digit the
    general rule asks for, a letter unless it's as long as the keys of digits alone, and not both a slash and a dot,
    as a path has and no such rule takes."""
    word = t[a:z]
    if _KEY_HEAD.search(word):
        return True
    sign = _SIGN_IN.search(word)
    values = ([word] if _SIGN_BEFORE.search(t, max(0, a - 16), a) else []) + ([word[sign.end():]] if sign else [])
    return any(len(v) >= 10 and _HAS_DIGIT.search(v) and (len(v) >= 16 or _HAS_LETTER.search(v))
               and not ("/" in v and "." in v) for v in values)


def _closings(t):
    """Yields (start, end) of the closing punctuation right after each word of t that may be a key, or of the one blank
    gitleaks doesn't know there, in order."""
    for m in _KEY_RUN.finditer(t):
        z = m.start() + len(m.group().rstrip(".:|~"))
        c = _CLOSING.match(t, z)
        if c is not None and _may_be_key(t, m.start(), z):
            yield z, c.end(1 if c.group(3) is None else 3)


# A key with a beginning of its own (_KEY_HEAD) is known by that alone, so one mark right after it is enough, whatever comes
# next: a row of a CSV file, a table's cell without blanks, a link's `?key=...&x=1`, `...</b>`. Those last two add & and <;
# # and @ count as well, and every character that isn't ASCII, which no key holds: a dash, a letter of a script that has
# no blanks between its words, a bullet.
_INNER_MARK = re.compile(r"[<&#@%s]|[^\x00-\x7f]|\\(?![nrt])" % _CLOSING_MARKS)
# The Azure rule is the one that asks for a sign or a blank before its key too, and doesn't know these there. Its key has
# three characters before the digit _KEY_HEAD finds it by.
_FRONT_MARK = re.compile(r"(?:[;\[{<&#@%s]|[^\x00-\x7f])(?=[0-9A-Za-z_~.]{3}[0-9]Q~)" % _CLOSING_MARKS)
# How far such a key goes: over the characters its kind of rule takes. A dot is one of them only in these first kinds, and
# ~ | % only in the next two, so a mark in the middle of a key never counts as the one after it.
_KEY_BODY = re.compile(
    r"(?=(?:sc|ext|scauth|authress)_[A-Za-z0-9]{5,30}\.|SG\.|hv[bs]\.|s\.|v1\.0-|(?i:pscale_|ey))[0-9A-Za-z_=+/.-]+|"
    r"[0-9]Q~[0-9A-Za-z_~.-]+|[0-9]{15,16}[|%][0-9A-Za-z_-]+|[0-9A-Za-z_=+/-]+")


def _inner(t):
    """Yields (start, end) of the one mark (_INNER_MARK) right after each key of t that has a beginning of its own, in order.
    A beginning inside a key that was read already is part of that key. An Azure key's mark in front (_FRONT_MARK) is one
    as well."""
    for m in _KEY_RUN.finditer(t):
        if m.end() - m.start() < 18:
            continue
        done = 0
        for h in _KEY_HEAD.finditer(t, m.start(), m.end()):
            if h.start() < done:
                continue
            done = _KEY_BODY.match(t, h.start()).end()
            z = h.start() + len(t[h.start():done].rstrip(".~"))
            if h.start() > 3 and _FRONT_MARK.match(t, h.start() - 4):
                yield h.start() - 4, h.start() - 3
            if z - h.start() >= 18 and _INNER_MARK.match(t, z):
                yield z, z + 1


def _marks_after(t):
    """[(start, end)] of the punctuation _closings and _inner give, in order. Where both give one, it's _closings', which
    has the marks after it as well; no two overlap otherwise, since _inner's comes before the end of its word."""
    spans = dict(_inner(t))
    spans.update(_closings(t))
    return sorted(spans.items())


def _has_mark(t):
    return next(_closings(t), None) is not None or next(_inner(t), None) is not None


class _Plain(object):
    """A text without its escapes and with blanks for the punctuation after what may be a key (_marks_after), and
    where each of its characters stands in the text as it's written."""

    def __init__(self, t, runs):
        parts, at, self._at, self._gone = [], 0, [], []
        shown = gone = 0
        for m in runs:
            parts.append(t[at:m.start()])
            shown += m.start() - at
            gone += m.end() - m.start()
            at = m.end()
            self._at.append(shown)                       # from this character on, `gone` more are before it
            self._gone.append(gone)
        parts.append(t[at:])
        self.text = "".join(parts)
        self.blanks = _marks_after(self.text)
        if self.blanks:
            parts, at = [], 0
            for a, z in self.blanks:
                parts += [self.text[at:a], " " * (z - a)]
                at = z
            self.text = "".join(parts + [self.text[at:]])

    def key_end(self, s, e):
        """The end of the finding [s, e) of the plain text: a rule's match takes the character after the key in, and where
        that is a blank for closing punctuation, the finding ends before the punctuation."""
        k = bisect.bisect_left(self.blanks, (e,)) - 1
        return self.blanks[k][0] if k >= 0 and self.blanks[k][0] > s and e <= self.blanks[k][1] else e

    def key_start(self, s, e):
        """Its start: a match that takes in the character before the key begins after it, where it's a blank for a mark."""
        k = bisect.bisect_right(self.blanks, (s, len(self.text))) - 1
        return self.blanks[k][1] if k >= 0 and s < self.blanks[k][1] < e else s

    def back(self, s, e):
        """The span [s, e) of the plain text in the text as written: from its first character, the backslashes before
        that one left where they are, to its last."""
        def one(i):
            k = bisect.bisect_right(self._at, i)
            return i + (self._gone[k - 1] if k else 0)
        return one(s), one(e - 1) + 1


def _plain(t):
    """_Plain of a text that is read a second time (read_twice), else None."""
    runs = list(_ESCAPES.finditer(t)) if "\\" in t else []
    view = _Plain(t, runs)
    return view if runs or view.blanks else None


def _plain_spans(view, plan, units, found, lo=0, near=False):
    """(what a scan found in a text's second reading (_Plain), [(start, end, rule)] in characters of the text as written; its
    canary seen everywhere?), read as the text's own findings are (_item_findings, _drop_twins, _drop_far with lo and
    near), without a link's password that is a regular expression's (_PATTERN_ONLY). Raises _LongAtEdge(rules) and
    _Unmappable(rules)."""
    if plan is UNSLICEABLE:
        raise _LongAtEdge([])
    fs, seen = _item_findings(view.text, plan, units, found)
    if not fs or not seen:
        return [], seen
    fs = _drop_far(view.text, _drop_twins(view.text, fs), lo, near)
    try:
        spans = _char_spans(view.text, fs)
    except _Unmappable:
        raise _Unmappable([f["rule"] for f in fs])
    return [view.back(view.key_start(a, z), view.key_end(a, z)) + (rule,) for a, z, rule in spans
            if not (rule in _PATTERN_RULES and _PATTERN_ONLY.search(view.text, a, z))], seen


READINGS = "2"                          # raise it when the second reading finds more: the stored texts it may find a
                                        # key in are then read once more (collect._marks_again)


def read_twice(text):
    """Whether a text is read a second time: it holds a Markdown escape, or punctuation right after what may be a key."""
    return _ESCAPES.search(text) is not None or _has_mark(text)


def key_before_mark(text):
    """Whether punctuation comes right after what may be a key in a text, read without its escapes."""
    return _has_mark(_ESCAPES.sub("", text) if "\\" in text else text)


def _beside(spans, own):
    """Those of spans, found in the second reading, that none of a text's own findings holds, each once."""
    out = []
    for a, z, rule in spans:
        if not any(x <= a and z <= y for x, y, _r in own) and (a, z, rule) not in out:
            out.append((a, z, rule))
    return out

# ------------------------------------------------------------------ the scan

def _clean(text):
    """The text as it is staged and returned: lone surrogates (from JSON) become "?", NULs become spaces
    (a NUL could make a scanner call the file binary). Where they stand between all letters, as in UTF-16 read as
    UTF-8, they go, since no rule would know a secret there."""
    return charset.together(text.encode("utf-8", "replace").decode("utf-8")).replace("\x00", " ")


def _env():
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"}
    if os.environ.get("HOME"):
        env["HOME"] = os.environ["HOME"]
    return env                                           # no GITLEAKS_CONFIG* can sneak in


def _canary_toml(canary):
    """One more rule for this scan only. It matches exactly this scan's random token, so nothing a text holds
    can match it, and its finding proves gitleaks read that staged file to the end."""
    if not re.fullmatch(r"lscanary[0-9a-f]{32}", canary or ""):
        raise ValueError("not a canary token")
    return "\n".join(["[[rules]]", "id = %s" % R._toml_str(CANARY_RULE),
                      "description = %s" % R._toml_str("This scan's canary: proves a staged file was read"),
                      "regex = %s" % R._toml_str(canary), "keywords = [%s]" % R._toml_str("lscanary"), ""])


def _run_scanner(work, in_dir, canary=None, timeout=None):
    """Run the scanner over in_dir, for at most `timeout` seconds (TIMEOUT_S when None); return the findings by item
    index (the staged file's number), the canary's among them (rule CANARY_RULE) when a canary is given; one whose match
    begins with a line break is placed from the line's first character on; a finding it made in decoded text carries
    "decoded": True (_drop_decoded_copies). Raises SecretScanError."""
    extra = _canary_toml(canary) if canary else ""
    return SCANNER.run(work, in_dir, extra, TIMEOUT_S if timeout is None else timeout, _env())


def _stage(d, texts, canary=None):
    """One file per item. With a canary, each file ends with a "#" line and then the canary line: gitleaks
    8.30.1 silently skips a file whose bytes look like a binary type ("ustar" at byte 257, "DICM" at 128,
    "CD001" at 32769), and only a missing canary finding shows that it did. The "#"
    line keeps a keyword at the text's end from taking the canary as its value."""
    os.makedirs(d, mode=0o700)
    tail = ("\n#\n" + canary).encode("ascii") if canary else b""
    for i, t in texts:
        b = t.encode("utf-8")
        if len(b) > MAX_ITEM_BYTES:
            raise SecretScanError("an item of %d bytes is over the scan limit" % len(b))
        fd = os.open(os.path.join(d, "%d.txt" % i), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(b + tail)


def _own_findings(text, fs):
    """(the item's own findings, canary seen?) from gitleaks' findings for one file staged with a canary.
    The text has n lines; the staged file adds line n+1 ("#") and line n+2 (the canary), and the canary
    must be found on line n+2. A finding that starts in the added lines is the scan's own and dropped; one
    that starts in the text and runs into them is clipped to the end of the text."""
    n = text.count("\n") + 1
    seen, own = False, []
    for f in fs:
        if f["rule"] == CANARY_RULE:
            seen = seen or f["sl"] == n + 2
        elif f["sl"] in (n + 1, n + 2):
            continue
        elif f["sl"] <= n < f["el"] <= n + 2:
            own.append(dict(f, el=n, ec=1, clip=True))
        else:
            own.append(f)
    return own, seen

# ------------------------------------------------------------------ the positions check


def _probe_text(canary):
    """The probe file a scan stages beside its items: PROBE_PREFIX then the canary on line 1, and the same
    again on line 2. Only its canary findings are read (_check_probe); it is never stored."""
    line = PROBE_PREFIX + canary
    return line + "\n" + line


def _stage_probe(d, i, canary):
    """The probe as file <i>.txt in d, beside the items _stage wrote there (i is one past the last item)."""
    fd = os.open(os.path.join(d, "%d.txt" % i), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(_probe_text(canary).encode("utf-8"))


def _canary_at(line, before, canary):
    """(StartLine, StartColumn, EndLine, EndColumn) as gitleaks 8.30.1 reports the canary when it starts
    `before` bytes into line `line` (the semantics in the module's docstring)."""
    more = 0 if line == 1 else 1
    return (line, before + 1 + more, line, before + len(canary) + more)


def _where(p):
    sl, sc, el, ec = p
    if sl == el:
        return "line %d, columns %d to %d" % (sl, sc, ec)
    return "lines %d to %d, columns %d to %d" % (sl, el, sc, ec)


def _unread(what, got, want):
    """The error for positions this code can't read: what was looked at, where gitleaks put it (positions only,
    never text) and where 8.30.1 would have."""
    return SecretScanError("%s at %s reports positions this hayfind doesn't read: %s at %s, expected %s"
                           % (SCANNER.name, SCANNER.path, what, "; ".join(_where(p) for p in got) or "no finding",
                              want))


def _check_probe(fs, canary):
    """Raises SecretScanError unless gitleaks reported the probe's canary exactly twice, where 8.30.1 does:
    after PROBE_PREFIX's bytes, on line 1 by line 1's own rule and on line 2 one column more. That proves byte
    columns, line 1 and a later line with one file; other findings in the probe are the scan's own."""
    before = len(PROBE_PREFIX.encode("utf-8"))
    got = sorted((f["sl"], f["sc"], f["el"], f["ec"]) for f in fs if f["rule"] == CANARY_RULE)
    want = [_canary_at(1, before, canary), _canary_at(2, before, canary)]
    if got != want:
        raise _unread("the probe's canary", got, " and ".join(_where(p) for p in want))


def _check_canaries(found, texts, canary):
    """Raises SecretScanError unless every canary finding in an item's file (found: index -> findings, texts:
    index -> the text staged) sits where 8.30.1 reports it: alone on line n+2, at columns 2 to len(canary)+1.
    For a canary starting FRAGMENT_MIN_BYTES or more into its file, columns 1 to len(canary) are accepted as
    well: 8.30.1 may begin a fragment there (where depends on the data) and then counts it by line 1's rule.
    So for such items the probe file, not this check, proves the column rules. A file whose canary didn't come
    back isn't checked here: gitleaks never read it whole, and _own_findings withholds that item alone."""
    for i, fs in found.items():
        b = texts[i].encode("utf-8")
        line = b.count(b"\n") + 3
        want = [_canary_at(line, 0, canary)]
        if len(b) + 3 >= FRAGMENT_MIN_BYTES:
            want.append((line, 1, line, len(canary)))
        for f in fs:
            got = (f["sl"], f["sc"], f["el"], f["ec"])
            if f["rule"] == CANARY_RULE and got not in want:
                raise _unread("an item's canary", [got], " or ".join(_where(p) for p in want))


def _spans(b, findings):
    """Byte spans [start, end) for gitleaks findings over the UTF-8 bytes b, merged where they overlap."""
    lines = b.split(b"\n")
    starts = [0]
    for ln in lines:
        starts.append(starts[-1] + len(ln) + 1)
    spans = []
    for f in findings:
        sl, sc, el, ec = f["sl"], f["sc"], f["el"], f["ec"]
        if not (1 <= sl <= el <= len(lines)):
            raise _Unmappable()
        s = starts[sl - 1] + sc - 1 - (1 if sl > 1 else 0)
        if f.get("clip"):                                # ran past the text into the canary lines
            e = line_e = len(b)
        else:
            e = starts[el - 1] + ec - 1 - (1 if el > 1 else 0) + 1
            line_e = starts[el - 1] + len(lines[el - 1])
        line_s = starts[sl - 1]
        if not (line_s <= s < e <= line_e) or sc < 1 or ec < 1:
            s, e = line_s, line_e                        # positions off the lines: take the whole lines
        while s > 0 and (b[s] & 0xC0) == 0x80:           # never cut a UTF-8 character
            s -= 1
        while e < len(b) and (b[e] & 0xC0) == 0x80:
            e += 1
        if e <= s:
            raise _Unmappable()
        spans.append([s, e, [f["rule"]]])
    spans.sort()
    merged = []
    for s, e, rules in spans:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
            merged[-1][2] += [r for r in rules if r not in merged[-1][2]]
        else:
            merged.append([s, e, list(rules)])
    return merged


def _apply(text, findings):
    b = text.encode("utf-8")
    spans = _spans(b, findings)
    out, pos = [], 0
    for s, e, rules in spans:
        out.append(b[pos:s])
        out.append(("[redacted: %s]" % "+".join(rules)).encode("utf-8"))
        pos = e
    out.append(b[pos:])
    return b"".join(out).decode("utf-8"), len(spans)


# ------------------------------------------------------------------ big items: overlapping slices
#
# gitleaks 8.30.1 reads a file in fragments and never reports a secret across a cut (FRAGMENT_MIN_BYTES), so an item
# of FRAGMENT_MIN_BYTES or more is staged as overlapping slices instead: each small enough to be read as one
# fragment, each overlapping the next by more than twice the longest stretch gitleaks needs to see whole to report
# any match it can make in that item (_window_bound), with every finding mapped back to the item's own offsets.
# An item no such overlap fits is withheld (UNSLICEABLE), and so is one where a finding longer than that bound (a
# decoded one, reported as its whole encoded segment) meets a cut uncovered (_item_findings).

SLICE_BYTES = 96000                     # the most item bytes one slice holds: with its prefix lines (at most
SLICE_PREFIX_MAX = 512                  # SLICE_PREFIX_MAX bytes) and the canary tail a staged slice stays under
                                        # FRAGMENT_MIN_BYTES, and gitleaks 8.30.1 reads such a file whole
SLICE_OVERLAP_MIN = 8192                # the least overlap between two slices
SLICE_CUT_SEARCH = 4096                 # how far before its latest start a slice looks for a line start, then a space
UNSLICEABLE = "ls-unsliceable"          # the rule id an item gets when no overlap a slice can hold is safe for it
# The bounds of both programs' rules, one set for both: the default rules of gitleaks 8.30.1 and of Betterleaks 2.0.3,
# redact_rules.RULES, gitleaks_rules.RULES and the canary. Those that apply only to a file path a staged file (N.txt)
# never has (PATH_RULES) don't count.
#   * Most can't match more than LONGEST_BOUNDED_MATCH bytes (Betterleaks' alibaba-sts-security-token; gitleaks'
#     longest, grafana-api-key, takes 1,213: 400 case-folded characters of up to 3 UTF-8 bytes each, and its fixed
#     parts).
#   * In others every repeat without a bound is a run of RUN_CHARS inside one line (ONE_LINE_RULES): a match is one such
#     run plus at most ONE_LINE_REST bytes, three times generic-api-key's 684-byte bounded rest, for a percent-encoded
#     form.
#   * A match of MEASURED_RULES has a form _window_bound measures one rule at a time, from its anchors or its lines.
#   * The rest, Betterleaks' alone, know a key by what stands around it: a setting's name some lines above, the call it
#     is passed to. How far that can be from the key has no bound a text shows, so such a match is held whole up to
#     three times LONGEST_BOUNDED_MATCH, 9,474 bytes. A longer one across a cut can be missed. Nothing gitleaks
#     finds depends on them: the rules of gitleaks' that Betterleaks lacks are kept beside its own (gitleaks_rules).
# test_s_fragment_cuts derives the bounds from the gitleaks on this Mac and test_s_betterleaks_rules from the
# Betterleaks; both fail when they change. SCANNER.measured is the version they hold for: with any other,
# scan_and_redact slices nothing and withholds every item of FRAGMENT_MIN_BYTES or more (_pinned).
LONGEST_BOUNDED_MATCH = 3158
ONE_LINE_REST = 2560
ONE_LINE_RULES = ("1password-service-account-token", "facebook-page-access-token", "flyio-access-token",
                  "generic-api-key", "jwt", "microsoft-teams-webhook", "slack-app-token", "slack-bot-token",
                  "slack-legacy-token", "yandex-access-token")
MEASURED_RULES = ("curl-auth-header", "curl-auth-user", "jwt-base64", "private-key", "ls-curl-user", "ls-otpauth",
                  "ls-pem-body", "ls-private-key-begin", "ls-private-key-end", "ls-url-credential")
PATH_RULES = ("freemius-secret-key", "hashicorp-tf-password", "kubernetes-secret-yaml", "nuget-config-password",
              "pkcs12-file")
# The characters of every repeat without a bound in ONE_LINE_RULES, and of the base64 and hex segments gitleaks decodes
# whole: the key characters. ls-url-credential's value takes more (redact_rules.URL_VALUE_CHARS:
# ! $ ' ( ) * , : ? ] { } | ^), and a line of data punctuated with them, numbers and commas say, would be one long run
# of them; so that rule is measured from its anchors instead (MEASURED_RULES, _url_credential_spans), and these stay the
# key characters.
# Go's (?i) also folds U+017F into s and U+212A into k (Python's adds U+0130 and U+0131 into i): _window_bound reads
# those four as letters of the same UTF-8 length.
RUN_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=_.~%@\\-"
_FOLD_AS_RUN = {0x17F: "ss", 0x212A: "kkk", 0x130: "ii", 0x131: "ii"}
_RUN = re.compile(("[%s]+" % re.escape(RUN_CHARS)).encode("ascii"))
_CURL = re.compile(r"(?<![0-9A-Za-z_])curl(?![0-9A-Za-z_])")
_CURL_HEADER = re.compile(r"[ \t\n\r](?:-H|--header)")
_CURL_USER = re.compile(r"[ \t\n\r](?:-u|--user)")
_USER_FLAG = re.compile(r"(?:(?m:^)|[ \t\r`])(?:-u|--user)")    # where an ls-curl-user match starts
_FLAG_BLANKS = re.compile(r"[ \t]*")
_FLAG_USER_RUN = re.compile(r"[^\t\n\f\r '\"`:]*")           # its bare user and bare password (Go's \s written out)
_FLAG_PASS_RUN = re.compile(r"[^\t\n\f\r '\"`]*")
_OTPAUTH = re.compile(r"otpauth://", re.I)
_OTPAUTH_RUN = re.compile(r"[^\t\n\f\r \"'<>()\[\]]*")
_URL_ANCHOR = re.compile(r"[?&;#]")
_URL_NAME_RUN = re.compile(r"[A-Za-z0-9_.-]*")                 # the characters a credential's name takes (folded)
_URL_NAME = re.compile(R.URL_PARAM_NAME, re.I)
_URL_VALUE_RUN = re.compile("[%s]*" % R.URL_VALUE_CHARS)
_JWT_B64 = re.compile(r"(?<![0-9A-Za-z_])ZXlK")
_JWT_B64_RUN = re.compile(r"[A-Za-z0-9/\\_+\r\n=-]*")
_PEM_LINE_BREAK = re.compile(br"(\r?\n|\\r\\n ?|\\n ?)")    # redact_rules' line break: a real one, or written as \n
_PEM_LINE = re.compile(b"[A-Za-z0-9+/]+")
_PEM_ANY = re.compile(r"-----(?:begin|end)", re.I)
_PEM_BEGIN = re.compile(r"-----begin", re.I)
# gitleaks' own private-key rule (8.30.1), as Python reads it: the same matches (re.I folds at least what Go's does).
_PRIVATE_KEY = re.compile(r"-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----[\s\S-]{64,}?KEY(?: BLOCK)?-----",
                          re.I)
_LS_END_MARK = re.compile(r"-----END[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----")
_PEM_TAIL = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=\r\n\\ \t")
# gitleaks runs a rule on a fragment only when the fragment holds one of the rule's keywords. A match of most rules
# holds one itself; one of these needn't (the pinned config's airtable-personnal-access-token, facebook-access-token,
# sidekiq-sensitive-url, slack-config-access-token, slack-webhook-url and sourcegraph-access-token, and
# redact_rules' ls-google-app-password), so each slice starts with a line for every keyword of theirs the whole
# item holds: such a rule runs on a slice when it would run on the item. Betterleaks has 30 more of this kind, for keys
# gitleaks doesn't know: their keywords would fill SLICE_PREFIX_MAX, so such a rule runs on the slices that hold one.
_FAR_KEYWORDS = ("airtable", "enterprise.contribsys.com", "facebook", "gems.contribsys.com", "hooks.slack.com",
                 "sgp_", "sourcegraph", "xoxe.xoxb-", "xoxe.xoxp-")
_FAR_OWN_RULES = ("ls-google-app-password",)
_GO_LOWER = {0x130: "i"}                # Go's ToLower gives a plain i where Python's lower() adds a combining dot


def _positions(t, ch):
    """Every index of the character ch in t, in order."""
    out, i = [], t.find(ch)
    while i >= 0:
        out.append(i)
        i = t.find(ch, i + 1)
    return out


def _after_in(at, i):
    """Over `at`, a character's indexes in order: the index just past the first at or after i, or i when there is
    none."""
    import bisect
    k = bisect.bisect_left(at, i)
    return at[k] + 1 if k < len(at) else i


def _flag_in(flags, starts, p, e):
    """Whether a match of a curl flag pattern lies in t[p:e], as pattern.search(t, p, e) finds one. flags: the (start,
    end) of every match of it in t, in order; they never overlap (each is a blank and then a flag with no blank in it),
    so the first starting at p or later is the one that ends soonest. starts: their starts."""
    import bisect
    k = bisect.bisect_left(starts, p)
    return k < len(flags) and flags[k][1] <= e


def _byte_lengths(t, spans):
    """The UTF-8 length of t[a:e] for every (a, e) in spans, from one pass over t."""
    at, off, last = {}, 0, 0
    for i in sorted(set(i for span in spans for i in span)):
        off += len(t[last:i].encode("utf-8"))
        at[i], last = off, i
    return [at[e] - at[a] for a, e in spans]


def _curl_bound(t):
    return max(_byte_lengths(t, _curl_spans(t)), default=0)


def _curl_spans(t):
    """curl-auth-header and curl-auth-user: from a `curl` word, at most eleven line breaks to the -H or -u flag;
    a header ends on the flag's line, a user's quoted value runs on to the next quote of its kind. Every search is a
    lookup in lists of positions made once, so the time grows with t, never with t times its curl words. Returns the
    [(start, end)] of each, in characters of t (_curl_bound: the longest in bytes)."""
    curls = [m.start() for m in _CURL.finditer(t)]
    if not curls:
        return []
    import bisect
    nls, dq, sq = _positions(t, "\n"), _positions(t, '"'), _positions(t, "'")
    heads = [(m.start(), m.end()) for m in _CURL_HEADER.finditer(t)]
    users = [(m.start(), m.end()) for m in _CURL_USER.finditer(t)]
    hs, us = [s for s, _e in heads], [s for s, _e in users]
    spans = []
    for p in curls:
        k = bisect.bisect_left(nls, p)
        e = nls[k + 11] + 1 if k + 11 < len(nls) else len(t)
        end = e if _flag_in(heads, hs, p, e) else 0
        if _flag_in(users, us, p, e):
            x = max(e, _after_in(dq, e), _after_in(sq, e))
            k = bisect.bisect_left(nls, x + 1)
            y = max(_after_in(dq, x + 2), _after_in(sq, x + 2), nls[k] if k < len(nls) else len(t))
            end = max(end, min(len(t), y + 1))
        if end:
            spans.append((p, end))
    return spans


def _user_flag_bound(t):
    return max(_byte_lengths(t, _user_flag_spans(t)), default=0)


def _user_flag_spans(t):
    """ls-curl-user: from each -u or --user flag (and the blank or backtick before it) to the end of the value its
    regex takes there. After the flag's = or blanks, a quoted part runs to the next quote of its kind, a bare user to
    the first blank, quote, backtick or colon, a bare password to the first blank, quote or backtick, and a user is
    followed by a colon and its password; only the parts' least lengths are left out, so no match the rule makes there
    is longer. Quotes are lookups in lists of positions made once, and the bare runs two flags read never overlap (each
    starts after its own flag or colon and stops where the next flag's blank or backtick would be), so the time grows
    with t. Returns the [(start, end)] of each, in characters of t (_user_flag_bound: the longest in bytes)."""
    import bisect
    n = len(t)
    quotes = {'"': _positions(t, '"'), "'": _positions(t, "'")}

    def close(c, i):
        at = quotes[c]
        k = bisect.bisect_right(at, i)
        return at[k] if k < len(at) else -1

    def value_end(vs):
        """Where the value starting at vs ends, or -1 when none can start there."""
        if vs >= n:
            return -1
        end, ps = -1, -1
        c = t[vs]
        if c in quotes:
            j = close(c, vs)
            if j < 0:
                return -1
            end = j + 1                                  # a whole quoted value, or a quoted user
            if t.startswith(":", j + 1):
                ps = j + 2
        else:
            ue = _FLAG_USER_RUN.match(t, vs).end()
            if t.startswith(":", ue):
                ps = ue + 1
        if 0 <= ps < n:
            c = t[ps]
            if c in quotes:
                j = close(c, ps)
                if j >= 0:
                    end = max(end, j + 1)
            else:
                pe = _FLAG_PASS_RUN.match(t, ps).end()
                if pe > ps:
                    end = max(end, pe)
        return end

    spans = []
    for m in _USER_FLAG.finditer(t):
        fe = m.end()
        end = value_end(_FLAG_BLANKS.match(t, fe).end())
        if t.startswith("=", fe):
            end = max(end, value_end(fe + 1))
        if end >= 0:
            spans.append((m.start(), end))
    return spans


def _otpauth_bound(t):
    return max(_byte_lengths(t, _otpauth_spans(t)), default=0)


def _otpauth_spans(t):
    """ls-otpauth: from `otpauth://` to the first space, line break, quote, bracket or angle bracket. An anchor inside
    the run measured before it is skipped: its run ends where that one does, so its stretch is shorter. Returns the
    [(start, end)] of each, in characters of t (_otpauth_bound: the longest in bytes)."""
    spans, end = [], -1
    for m in _OTPAUTH.finditer(t):
        if m.start() >= end:
            end = _OTPAUTH_RUN.match(t, m.start()).end()
            spans.append((m.start(), end))
    return spans


def _url_credential_bound(t):
    return max(_byte_lengths(t, _url_credential_spans(t)), default=0)


def _url_credential_spans(t):
    """ls-url-credential: from each ? & ; or # that a credential's name (redact_rules.URL_PARAM_NAME, in any case) and
    an = follow, to the end of the run of value characters after the = (redact_rules.URL_VALUE_CHARS). A match
    starting there ends no further: a name holds no =, so the first = after it ends the name, and the value is one
    repeat of those characters. Read with Go's case folds made plain (_FOLD_AS_ONE, one character for one, so the
    places stay). A value shorter than the rule's four characters is no match. An anchor inside the run measured before
    it is skipped, as for otpauth: a ? is a value character, and the name and value characters are too, so its match
    ends where that run does. Returns the [(start, end)] of each, in characters of t (_url_credential_bound: the
    longest in bytes)."""
    f = t.translate(_FOLD_AS_ONE)
    spans, end = [], -1
    for m in _URL_ANCHOR.finditer(f):
        p = m.start()
        if p < end:
            continue
        q = _URL_NAME_RUN.match(f, p + 1).end()
        if not f.startswith("=", q) or not _URL_NAME.fullmatch(f, p + 1, q):
            continue
        e = _URL_VALUE_RUN.match(f, q + 1).end()
        if e - q - 1 >= 4:
            spans.append((p, e))
            end = e
    return spans


def _jwt_base64_bound(t):
    return max((e - s for s, e in _jwt_base64_spans(t)), default=0)


def _jwt_base64_spans(t):
    """jwt-base64: from `ZXlK` through the run of its characters, line breaks among them, and two `=` (ASCII: its
    length in characters is its length in bytes). An anchor inside the run before it is skipped, as for otpauth.
    Returns the [(start, end)] of each, in characters of t (_jwt_base64_bound: the longest)."""
    spans, end = [], -1
    for m in _JWT_B64.finditer(t):
        if m.start() >= end:
            end = _JWT_B64_RUN.match(t, m.start()).end()
            spans.append((m.start(), end))
    return spans


def _pem_body_bound(b):
    """ls-pem-body: four or more lines of exactly 64 or 70 base64 characters, each with its line break, the first
    of them possibly the last 64 or 70 characters of a longer line: at most 75 bytes (70 and an escaped \\r\\n with
    its space) and the longest run of whole such lines after them (0 when no run is three lines long)."""
    parts = _PEM_LINE_BREAK.split(b)
    best = run = 0
    for i in range(2, len(parts), 2):
        seg = parts[i]
        if len(seg) in (64, 70) and _PEM_LINE.fullmatch(seg) and i + 1 < len(parts):
            run += len(seg) + len(parts[i + 1])
            best = max(best, run if run >= 3 * 65 else 0)
        else:
            run = 0
    return best + 75 if best else 0


def _pem_body_spans(b):
    """[(start, end)] in bytes of b: each run of whole key lines _pem_body_bound measures (three lines or more), from
    75 bytes before its first line (what a match's first line may take of the line before) to its last line's
    break."""
    parts = _PEM_LINE_BREAK.split(b)
    spans, run, at, first = [], 0, len(parts[0]) + (len(parts[1]) if len(parts) > 1 else 0), 0
    for i in range(2, len(parts), 2):
        seg = parts[i]
        if len(seg) in (64, 70) and _PEM_LINE.fullmatch(seg) and i + 1 < len(parts):
            if not run:
                first = at
            run += len(seg) + len(parts[i + 1])
            if run >= 3 * 65:
                span = (max(0, first - 75), at + len(seg) + len(parts[i + 1]))
                if spans and spans[-1][0] == span[0]:
                    spans[-1] = span
                else:
                    spans.append(span)
        else:
            run = 0
        at += len(seg) + (len(parts[i + 1]) if i + 1 < len(parts) else 0)
    return spans


def _rule_regex(rid):
    for r in R.RULES:
        if r["id"] == rid:
            return r["regex"]
    raise LookupError(rid)


def _pem_bound(t):
    return max(_byte_lengths(t, _pem_spans(t)), default=0)


def _pem_spans(t):
    """private-key from each BEGIN marker to its END (gitleaks' own regex, run here); ls-private-key-begin from each
    BEGIN marker (its own regex, run here); ls-private-key-end from the start of the key-line run before each END
    marker. A BEGIN marker inside the last ls-private-key-begin match is not matched by that rule again: its match
    runs over the same lines after it and ends where that one does, or sooner, so its stretch is shorter (and
    matching every one of many such markers took time growing with their count times the text). Returns the
    [(start, end)] of each, in characters of t (_pem_bound: the longest in bytes)."""
    if not _PEM_ANY.search(t):
        return []
    spans, after = [], -1
    begin = re.compile(_rule_regex("ls-private-key-begin"))
    for m in _PEM_BEGIN.finditer(t):
        got = _PRIVATE_KEY.match(t, m.start())
        if got:
            spans.append((m.start(), got.end()))
        if m.start() >= after:
            got = begin.match(t, m.start())
            if got:
                spans.append((m.start(), got.end()))
                after = got.end()
    for m in _LS_END_MARK.finditer(t):
        s = m.start()
        while s > 0 and t[s - 1] in _PEM_TAIL:
            s -= 1
        spans.append((s, m.end()))
    return spans


def _window_bound(t):
    """The longest stretch of t, in UTF-8 bytes, that gitleaks 8.30.1 with the pinned config needs to see whole to
    report a match it can make in t, read from t's own text: the bounded rules' longest match (three times over, for
    a percent-encoded one); a one-line rule's longest run of RUN_CHARS and its bounded rest (which also bounds a
    base64, hex or backslash-u escape segment, decoded whole); and each of MEASURED_RULES from its anchors or its lines.
    It bounds the stretch a match needs, not the span gitleaks reports for a decoded one: a finding in decoded text
    is reported as the whole encoded segment it lies in, and a percent segment runs from a line's first %XX to its
    last, so that span can be far longer (_item_findings withholds an item where such a finding meets a cut).
    What it can't see is a match the raw text doesn't show: an anchor, a quote or a line break written encoded
    (percent, base64, hex or unicode escapes), the unicode U+XXXX form written with blanks between (seven bytes a
    character), or text encoded more than once. Of such a match crossing a cut, only a part a slice reports shows."""
    g = t.translate(_FOLD_AS_RUN).encode("utf-8")
    run = max(map(len, _RUN.findall(g)), default=0)
    return max(3 * LONGEST_BOUNDED_MATCH, ONE_LINE_REST + run, _curl_bound(t), _user_flag_bound(t),
               _otpauth_bound(t), _url_credential_bound(t), _jwt_base64_bound(t), _pem_body_bound(g), _pem_bound(t))


def _far_in(t):
    """The far keywords t holds, as it's written or without its escapes (_plain), lower-cased as gitleaks does."""
    low = t.translate(_GO_LOWER).lower()
    bare = _ESCAPES.sub("", low)
    return [k for k in _far_keywords() if k in low or k in bare]


def _far_keywords():
    own = [k.lower() for r in R.RULES if r["id"] in _FAR_OWN_RULES for k in (r.get("keywords") or ())]
    return tuple(sorted(set(_FAR_KEYWORDS) | set(own)))


def _slice_prefix(t):
    """The lines every slice of t starts with: each far keyword t holds anywhere (_far_in), then a "#" line, which
    keeps a keyword's line from running into the slice's text."""
    return "".join(k + "\n" for k in _far_in(t)) + "#\n"


def _slices(b, overlap):
    """[(start, end)]: byte ranges of b covering it, each at most SLICE_BYTES long, never cutting a UTF-8 character;
    each after the first starts at least `overlap` bytes before the one before it ends, at the latest line start
    within SLICE_CUT_SEARCH bytes of that, else just after the latest space or tab there."""
    n, a, out = len(b), 0, []
    while True:
        e = min(n, a + SLICE_BYTES)
        while e < n and (b[e] & 0xC0) == 0x80:
            e -= 1
        out.append((a, e))
        if e >= n:
            return out
        hi = e - overlap
        lo = max(a + 1, hi - SLICE_CUT_SEARCH)
        j = b.rfind(b"\n", lo - 1, hi)
        if j < 0:
            j = max(b.rfind(b" ", lo - 1, hi), b.rfind(b"\t", lo - 1, hi))
        if j >= 0:
            a = j + 1
        else:
            a = hi
            while a > lo and (b[a] & 0xC0) == 0x80:
                a -= 1


def _slice_plan(t):
    """How t is staged: None when its UTF-8 text is under FRAGMENT_MIN_BYTES (whole, as always); UNSLICEABLE when
    the overlap _window_bound asks for doesn't fit in half a slice; else its slices, [(start, end, staged text,
    prefix bytes)], each staged text the prefix lines and then the slice."""
    b = t.encode("utf-8")
    if len(b) < FRAGMENT_MIN_BYTES:
        return None
    if len(b) > MAX_ITEM_BYTES:
        raise SecretScanError("an item of %d bytes is over the scan limit" % len(b))
    overlap = max(SLICE_OVERLAP_MIN, 2 * _window_bound(t) + 2)
    if overlap > SLICE_BYTES // 2:
        return UNSLICEABLE
    prefix = _slice_prefix(t)
    return [(a, e, prefix + b[a:e].decode("utf-8"), len(prefix)) for a, e in _slices(b, overlap)]


def _line_starts(b):
    starts, i = [0], b.find(b"\n")
    while i >= 0:
        starts.append(i + 1)
        i = b.find(b"\n", i + 1)
    return starts


def _finding_span(b, starts, f):
    """(start, end) as _spans(b, [f]) gives them for one finding, read on the lines it covers only, so a slice with
    many findings isn't split again for each (starts: _line_starts(b)). Raises _Unmappable as _spans does."""
    sl, el = f["sl"], f["el"]
    if not (1 <= sl <= el <= len(starts)):
        raise _Unmappable()
    lo = starts[sl - 1]
    hi = len(b) if f.get("clip") or el == len(starts) else starts[el] - 1
    more = 1 if sl > 1 else 0                           # line sl is line 1 of the stretch: its columns one less
    g = dict(f, sl=1, el=el - sl + 1, sc=f["sc"] - more)
    if el == sl and not f.get("clip"):                 # a clipped finding's end column means nothing (_own_findings)
        g["ec"] = f["ec"] - more
    (s, e, _r), = _spans(b[lo:hi], [g])
    return lo + s, lo + e


class _LongAtEdge(Exception):
    """A finding met a slice's cut and was longer than the item's window bound, and no finding another slice kept
    covers it; args[0]: the item's rule ids (_item_findings)."""


def _slice_spans(staged, own, pre, size, first, last):
    """(kept, cut): [(start, end, rule)] in the slice's own bytes for its own findings (_own_findings). One in the
    prefix lines is the scan's own and in neither. One touching the slice's first byte (not the item's) or its last
    (not the item's) is cut: the slice before or after holds it whole when it is no longer than the item's window
    bound, and _item_findings decides the rest. Every other one is kept. Raises _Unmappable."""
    b = staged.encode("utf-8")
    starts = _line_starts(b)
    kept, cut = [], []
    for f in own:
        s, e = _finding_span(b, starts, f)
        if s == pre - 1 and first:
            s = pre                     # a context character before the item's first byte: the "#" line's break
        if s < pre or e <= s:
            continue
        span = (s - pre, e - pre, f["rule"])
        (cut if (s == pre and not first) or (e >= pre + size and not last) else kept).append(span)
    return kept, cut


def _once(spans):
    """[(start, end, rule)] in order from [(start, end, rule, slice)]: the spans of one rule from different slices that
    overlap are one finding seen twice (in the overlap, or a decoded one each slice reports as its own part of the
    encoded segment) and become one, their union; spans one slice gave stay as gitleaks gave them."""
    groups = []                                          # [start, end, rule, slices]
    last = {}                                            # rule -> its latest group
    for s, e, rule, j in sorted(spans, key=lambda x: (x[2], x[0], x[1], x[3])):
        g = last.get(rule)
        if g is not None and s < g[1] and j not in g[3]:
            g[1] = max(g[1], e)
            g[3].add(j)
        else:
            g = last[rule] = [s, e, rule, {j}]
            groups.append(g)
    return sorted((s, e, rule) for s, e, rule, _j in groups)


def _uncovered(spans, cuts):
    """The cuts [(start, end, rule)] that don't lie inside what redacting spans removes (their overlapping or touching
    spans joined, as _spans joins them)."""
    import bisect
    joined = []
    for a, b, _r in sorted(spans):
        if joined and a <= joined[-1][1]:
            joined[-1][1] = max(joined[-1][1], b)
        else:
            joined.append([a, b])
    starts = [a for a, _b in joined]
    out = []
    for s, e, rule in cuts:
        k = bisect.bisect_right(starts, s) - 1
        if k < 0 or joined[k][1] < e:
            out.append((s, e, rule))
    return out


def _as_findings(b, spans):
    """Byte spans [(start, end, rule)] of b as gitleaks findings in b's lines and columns (_spans reads them back)."""
    import bisect
    starts = _line_starts(b)
    out = []
    for s, e, rule in spans:
        sl = bisect.bisect_right(starts, s)
        f = {"rule": rule, "sl": sl, "sc": s - starts[sl - 1] + 1 + (1 if sl > 1 else 0)}
        if e >= len(b):
            f.update(el=len(starts), ec=1, clip=True)
        else:
            el = bisect.bisect_right(starts, e - 1)
            f.update(el=el, ec=e - starts[el - 1] + (1 if el > 1 else 0))
        out.append(f)
    return out


def _item_findings(t, plan, units, found):
    """(the item's own findings in its own lines and columns, its canary seen in every file staged for it?). Whole:
    _own_findings, as always. As slices: every slice's own findings mapped to the item, each finding once (_once);
    when a slice's canary is missing, the slices' findings unmapped. Raises _Unmappable(rules) when one can't be
    placed.

    A finding a slice reports at its cut is left to the neighbour, which holds it whole, when it is no longer than
    _window_bound(t): no match a rule makes in t needs more. A longer one can only be a decoded finding, reported as
    its whole encoded segment (a percent segment runs from a line's first %XX to its last): the neighbour may not hold
    its secret at all, or the secret may run on past the cut, as a base64 attachment's private key does. Unless a
    finding another slice kept covers it, this raises _LongAtEdge(rules): nothing shows that slicing found all of it."""
    if plan is None:
        return _own_findings(t, found.get(units[0], []))
    owns, seen = [], True
    for (a, e, staged, pre), u in zip(plan, units):
        own, ok = _own_findings(staged, found.get(u, []))
        owns.append(own)
        seen = seen and ok
    if not seen:
        return [f for own in owns for f in own], False
    kept, cuts = [], []
    try:
        for j, ((a, e, staged, pre), own) in enumerate(zip(plan, owns)):
            k, c = _slice_spans(staged, own, pre, e - a, j == 0, j == len(plan) - 1)
            kept += [(a + s, a + e2, rule, j) for s, e2, rule in k]
            cuts += [(a + s, a + e2, rule) for s, e2, rule in c]
    except _Unmappable:
        raise _Unmappable([f["rule"] for own in owns for f in own])
    spans = _once(kept)
    if cuts:
        w = _window_bound(t)
        left = _uncovered(spans, [c for c in cuts if c[1] - c[0] > w])
        if left:
            raise _LongAtEdge([r for _s, _e, r in spans] + [r for _s, _e, r in left])
    return _as_findings(t.encode("utf-8"), spans), True


# redact_rules' ls-curl-user reports each -u value on its own; gitleaks' curl-auth-user reports a whole curl command
# up to its last one. A finding of the first that lies inside one of the second's is the same secret. Likewise
# redact_rules' ls-url-userinfo reports any URL's user:password@ part, from its :// to its @; gitleaks'
# sidekiq-sensitive-url, the one default rule that reads a URL's userinfo, reports a Sidekiq gems URL from its
# scheme to past its host, so a finding of the first inside one of the second's is that URL's password. So is one
# inside an address of LOGIN_RULES that _to_login leaves whole.
TWINS = (("ls-curl-user", "curl-auth-user"), ("ls-url-userinfo", "sidekiq-sensitive-url"),
         ("ls-url-userinfo", "generic-credential-uri"), ("ls-url-userinfo", "mongodb-connection-string"),
         ("ls-url-user-token", "ls-url-userinfo"), ("ls-url-user-token", "sidekiq-sensitive-url"),
         ("ls-url-user-token", "generic-credential-uri"), ("ls-url-user-token", "mongodb-connection-string"))

# The rules, Betterleaks' alone, that report the whole address of a database or a server for the login in it. Only the
# login goes (_to_login), as with ls-url-userinfo. generic-credential-uri is the one that knows a login by a plain
# password (secret, 1234) or one with a character no address has unescaped (a # or a letter with an accent).
LOGIN_RULES = ("generic-credential-uri", "mongodb-connection-string")
_SCHEME = re.compile(rb"[A-Za-z][A-Za-z0-9+.-]*(?=://)")
_LOGIN = re.compile(rb"://[^:/@\s]*:[^@\s]+@")                 # up to the first @
_AT = re.compile(rb"@|%(?:25)*40")                           # an @, also escaped
_OFF = re.compile(rb"[\s'\"`]|\\[nrt]")                     # what can't belong to an address any more
_HOST_ON = re.compile(rb"[^/\s'\"`\\]*@")                     # up to the last @ before a slash


def _to_login(t, fs):
    """fs, t's findings in its own lines and columns, each of a LOGIN_RULES rule cut down to the login, from the :// to
    the @ before the host, and dropped where ls-url-userinfo's finding is that login. That holds where no @ comes after
    it in the address. With one, a password that holds an @ can't be told from a host: the finding stays whole, and
    reaches to the last such @, since the rule may have taken a piece of the password for the host. One that doesn't
    begin with its scheme is of a line's percent-decoded text, joined with the line's escaped stretch: dropped when
    there's no @ in it but those of the logins found as they're written, else whole. ls-url-userinfo knows no # and no ?
    in a password and stops at an @ before one: its login goes on to the last @ before a slash. fs unchanged when a
    position can't be read (_apply then withholds the item)."""
    if not any(f["rule"] in LOGIN_RULES or f["rule"] == "ls-url-userinfo" for f in fs):
        return fs
    b = t.encode("utf-8")
    starts = _line_starts(b)
    try:
        spans = [_finding_span(b, starts, f) for f in fs]
    except _Unmappable:
        return fs
    own, out, late = {}, [], []
    for (s, e), f in zip(spans, fs):
        if f["rule"] == "ls-url-userinfo" and b[s:s + 3] == b"://":
            on = _HOST_ON.match(b, e)
            own[s] = max(own.get(s, 0), on.end() if on else e)
    logins, begin, end = sorted(own.items()), 0, -1
    for (s, e), f in zip(spans, fs):
        if f["rule"] == "ls-url-userinfo" and own.get(s, 0) > e:
            f = _as_findings(b, [(s, own[s], f["rule"])])[0]
        if f["rule"] not in LOGIN_RULES:
            out.append(f)
            continue
        scheme = _SCHEME.match(b, s, e)
        if scheme is None:
            late.append((s, e, f))
            continue
        a = scheme.end()
        login = _LOGIN.match(b, a, e)
        z = max(login.end() if login else 0, own.get(a, 0))
        if not z:
            out.append(f)
            continue
        if not begin <= z <= end:                        # else the same run as the last find's
            off = _OFF.search(b, z)
            begin, end = z, off.start() if off else len(b)
        other = b.find(b"://", max(z, e), end)               # the next address
        ats = [m.end() for m in _AT.finditer(b, z, max(e, end if other < 0 else other))]
        if ats:
            out += _as_findings(b, [(s, max(e, ats[-1]), f["rule"])])
        elif own.get(a, 0) < z:
            out += _as_findings(b, [(a, z, f["rule"])])
            logins.append((a, z))
    for s, e, f in late:
        inside = [x for x in sorted(logins) if x[0] < e and s < x[1]]
        rest, pos = [], s
        for a, z in inside:
            rest.append(b[pos:max(a, pos)])
            pos = max(pos, z)
        if not inside or _AT.search(b" ".join(rest + [b[pos:e]])):
            out.append(f)
    return out


def _drop_twins(t, fs):
    """fs, t's findings in its own lines and columns, an address cut down to its login (_to_login), without each finding
    of a TWINS rule that lies inside one of its twin's: the text redacted and the counts stay what the twin alone gives,
    and the own rule marks and counts only what the twin lets through. The twin's spans sorted by start, with the
    furthest end any of them reaches so far, so one lookup tells whether one holds a span. fs unchanged when a position
    can't be read (_apply then withholds the item)."""
    fs = _to_login(t, fs)
    drop = set()
    for mine, theirs in TWINS:
        ks = [k for k, f in enumerate(fs) if f["rule"] == mine]
        outer = [f for f in fs if f["rule"] == theirs]
        if not ks or not outer:
            continue
        b = t.encode("utf-8")
        starts = _line_starts(b)
        try:
            spans = sorted(_finding_span(b, starts, f) for f in outer)
            heads, reach, far = [], [], 0
            for a, z in spans:
                far = max(far, z)
                heads.append(a)
                reach.append(far)
            for k in ks:
                s, e = _finding_span(b, starts, fs[k])
                j = bisect.bisect_right(heads, s) - 1
                if j >= 0 and e <= reach[j]:
                    drop.add(k)
        except _Unmappable:
            return fs
    return [f for k, f in enumerate(fs) if k not in drop]


# redact_rules' ls-google-app-password runs on any text holding the words "app password" (its keywords), and its regex,
# four groups of four lowercase letters or sixteen in a row, matches prose: in a chunk that names the words anywhere,
# and in a sliced item or a seam through the prefix lines. Its finding is kept only near one of its keywords, within
# NEAR_RULES' number of characters before or after it with no redaction mark between, or alone on its line: nothing
# but blanks after it up to the line's end or something other than a letter, and before it the line's start or a
# label ending in something other than a letter (Mail:, 2., -, a parenthesis), a redaction mark never counting as either.
# The price, taken knowingly: a real app password mid-sentence, more than that many characters from the words and not
# alone on its line, is stored as it is. Prose four four-letter words or a sixteen-letter word long is far commoner in
# a text that names the words (the steps that make such a password) than a password set apart from them that way.
# In a join's window (_doc_seams) a finding is kept only near one of its keywords: the window reads two chunks' text
# together only for the words of one and the match in the other, and a match alone on its line, past that reach of
# words in another chunk, is stored as it is, as each chunk alone stores it.
NEAR_RULES = {"ls-google-app-password": 100}
NEAR_MATCH = {"ls-google-app-password": 19}     # each one's longest match: four groups of four letters, 3 spaces
# The longest match, in characters, of each of the pinned config's rules whose keywords needn't be in their match
# (_FAR_KEYWORDS), by gitleaks 8.30.1's regexes; test_s_scan_reach reads them from the gitleaks the package runs.
FAR_MATCH = {"airtable-personnal-access-token": 82, "facebook-access-token": 59, "sidekiq-sensitive-url": 52,
             "slack-config-access-token": 178, "slack-webhook-url": 90, "sourcegraph-access-token": 63}
_MARK = re.compile(r"\[redacted: [^\]\n]*\]")
_ALONE_BEFORE = re.compile(r"(?:^|[^A-Za-z \t])[ \t]*$")
_ALONE_AFTER = re.compile(r"[ \t]*(?:$|[^A-Za-z \t])")
_MARK_BEFORE = re.compile(r"\[redacted: [^\]\n]*\][ \t]*$")
_MARK_AFTER = re.compile(r"[ \t]*\[redacted: ")


def _near_keyword(low, t, s, e, kws, n, lo):
    """Whether one of kws starts or ends within n characters of t[s:e] in low (t lower-cased, marks blanked), from lo
    on, with no redaction mark between it and the finding."""
    for kw in kws:
        i = low.find(kw, max(lo, s - n - len(kw)))
        while 0 <= i < e + n:
            j = i + len(kw)
            if j > s - n:
                between = t[j:s] if j <= s else t[e:i] if i >= e else ""
                if "[redacted: " not in between:
                    return True
            i = low.find(kw, i + 1)
    return False


def _alone(t, s, e, lo):
    """Whether t[s:e] stands alone on its line (from lo on): see NEAR_RULES."""
    before = t[max(lo, t.rfind("\n", 0, s) + 1):s]
    end = t.find("\n", e)
    after = t[e:end if end >= 0 else len(t)]
    return bool(_ALONE_BEFORE.search(before) and _ALONE_AFTER.match(after)
                and not _MARK_BEFORE.search(before) and not _MARK_AFTER.match(after))


def _drop_far(t, fs, lo=0, near=False):
    """fs, t's findings in its own lines and columns, without each finding of a NEAR_RULES rule that is neither near
    one of its keywords nor alone on its line (with near, a join's window's: not near one of its keywords), t read
    from character lo on (a seam's or slice's prefix lines before lo are the scan's own). A finding whose place can't
    be read is kept (_apply then withholds the item)."""
    if not any(f["rule"] in NEAR_RULES for f in fs):
        return fs
    low = t.translate(_GO_LOWER).lower()
    if len(low) != len(t):
        return fs
    low = _MARK.sub(lambda m: " " * len(m.group()), low)
    b = t.encode("utf-8")
    starts = _line_starts(b)
    out = []
    for f in fs:
        n = NEAR_RULES.get(f["rule"])
        if n is not None:
            try:
                bs, be = _finding_span(b, starts, f)
            except _Unmappable:
                out.append(f)
                continue
            s, e = len(b[:bs].decode("utf-8")), len(b[:be].decode("utf-8"))
            kws = [k.lower() for r in R.RULES if r["id"] == f["rule"] for k in (r.get("keywords") or ())]
            if not (_near_keyword(low, t, s, e, kws, n, lo) or (not near and _alone(t, s, e, lo))):
                continue
        out.append(f)
    return out


# gitleaks 8.30.1 also scans a line's percent-decoded text and reports a rule again there (tagged decoded:percent), at
# the match joined with the line's whole escaped stretch, from its first %XX to its last. redact_rules' ls-url-userinfo
# and ls-url-user-token read a URL, where escapes are common, so on such a line that copy of the user:password@ part
# gitleaks reports raw beside it would redact the host and the text up to the stretch's end and count the password
# twice.
DECODED_COPY_RULES = ("ls-url-userinfo", "ls-url-user-token")


def _drop_decoded_copies(found):
    """found (_run_scanner's findings by staged file) without each decoded finding of a DECODED_COPY_RULES rule
    that overlaps a raw finding of the same rule in the same file: the raw one covers the user:password@ part. Both
    lie on one line (the rule's classes hold no line break, and an escaped stretch is one line's), so their lines
    and columns compare as they are, its end column inclusive. Should a dropped copy have held another password (a URL
    whose :// and @ are themselves escaped, in the same stretch), the second pass finds it in the redacted text and
    withholds the item (scan_and_redact). Changes found in place and returns it."""
    for i in list(found):
        fs = found[i]
        raw = {}
        for f in fs:
            if f["rule"] in DECODED_COPY_RULES and not f.get("decoded"):
                raw.setdefault(f["rule"], []).append(((f["sl"], f["sc"]), (f["el"], f["ec"])))
        if not raw:
            continue
        found[i] = [f for f in fs
                    if not (f.get("decoded") and any(a <= (f["el"], f["ec"]) and (f["sl"], f["sc"]) <= z
                                                     for a, z in raw.get(f["rule"], ())))]
    return found


def _scanner_version():
    """What the scanner's `version` prints, asked once per path and process; "" when it won't say."""
    return SCANNER.version(_env())


def scan_state():
    """What a text's scan depends on beside hayfind's own code (scanner.Scanner.state)."""
    return SCANNER.state(_env())


def scanned_by():
    """The program, its version and its rules in one short text, "" when it won't say its version. What the index holds
    was read by the one it names (collect._other_scanner)."""
    if not _scanner_version():
        return ""
    return "%s %s" % (SCANNER.name, hashlib.sha256(json.dumps(scan_state()).encode()).hexdigest()[:16])


def _pinned(plans):
    """(plans, n): with every slicing among them made UNSLICEABLE (n of them) when the scanner isn't the version
    its bounds were read from (SCANNER.measured). The bounds a slicing rests on hold for that config only: another
    version may have a longer rule, a rule whose keyword sits outside its match, or a smaller first fragment. The
    scanner is asked only when there is a slicing to keep."""
    n = sum(1 for p in plans if isinstance(p, list))
    if not n or _scanner_version() == SCANNER.measured:
        return plans, 0
    return [UNSLICEABLE if isinstance(p, list) else p for p in plans], n


@contextlib.contextmanager
def time_limit(seconds):
    """Inside, `seconds` count for TIMEOUT_S: for a text that gitleaks couldn't finish with others, tried again."""
    global TIMEOUT_S
    was, TIMEOUT_S = TIMEOUT_S, seconds
    try:
        yield
    finally:
        TIMEOUT_S = was


def _timeout(staged, seams):
    """gitleaks' time limit for one run over staged [(number, text)]: TIMEOUT_S for what the items need, and as much
    again for the seams and the second readings among them (numbers in `seams`) as their share of the
    bytes, at most four times TIMEOUT_S; never less than TIMEOUT_S, nothing staged but the probe included. Seams add to
    what gitleaks reads, about as much again in a batch of long documents, and second readings as much again as the texts
    they are of; they must not take the time the items had."""
    seams = set(seams)
    total = mine = 0
    for i, t in staged:
        size = len(t.encode("utf-8"))
        total += size
        mine += size if i in seams else 0
    return TIMEOUT_S * min(4.0, max(1.0, total / max(1, total - mine)))


def _stage_and_scan(work, name, items, canary, probe, spare, seams=()):
    """items = [(number, text, plan)]. Stages a text staged whole as the file of its number (its item's index, as
    always), each slice as one more file numbered from `spare` on, and the probe, when asked, as file `probe`; runs
    gitleaks once over them and checks its positions. Returns (each text's file numbers, findings by number, without
    the decoded copies _drop_decoded_copies drops). seams: the numbers of the texts that are seams or second
    readings, which gitleaks gets more time for (_timeout)."""
    d = os.path.join(work, name)
    staged, units = [], []
    for i, t, plan in items:
        if plan is UNSLICEABLE:
            units.append([])
        elif plan is None:
            units.append([i])
            staged.append((i, t))
        else:
            units.append(list(range(spare, spare + len(plan))))
            staged += [(spare + j, p[2]) for j, p in enumerate(plan)]
            spare += len(plan)
    _stage(d, staged, canary)
    if probe is not None:
        _stage_probe(d, probe, canary)
    found = _run_scanner(work, d, canary, _timeout(staged, seams))
    if probe is not None:
        _check_probe(found.pop(probe, []), canary)
    if set(found) - set(u for u, _t in staged):
        raise SecretScanError("%s reported a file that wasn't staged" % SCANNER.name)
    _check_canaries(found, dict(staged), canary)
    return units, _drop_decoded_copies(found)

# ------------------------------------------------------------------ windows cut from one text
#
# The files, notes, pages and conversations readers cut a long text into windows (common.windows: WINDOW characters,
# each starting OVERLAP characters before the one before it ends), each chunk its header line and then its window, and
# every chunk is scanned on its own. A secret longer than the overlap that crosses a cut is then whole in no chunk, so
# no chunk reports it, while the chunks beside the cut hold all of it between them; and a secret whole in one chunk
# can leave its first or last part in the overlap of the chunk beside it; and a rule that needs words near its match
# or anywhere in the text (ls-google-app-password, _FAR_KEYWORDS) misses a match whose words the cut left in another
# chunk. So scan_and_redact, told which items are one document's chunks in order (redact_docs tells it), finds the
# chunks that are windows of one text, joins their windows back into that text, and scans it too, cut into seams: the
# whole text when it fits in one, else the stretch around each cut that holds every match across its two edges (the
# window's end and the next window's start; _cut_stretches), the stretches of cuts in a row joined while they fit.
# Every finding of a seam is redacted in every chunk that holds a part of it, the same span in each, as for the one
# text: a chunk's own scan finds most of them too, and adds nothing then. The seams are checked again after
# redacting, like every item, and a finding left withholds the chunks holding it. Where a cut's stretch is over
# SLICE_BYTES (a run of key characters or a long key around it), the two chunks beside it are withheld (UNSLICEABLE);
# with a scanner other than SCANNER.measured, whose bounds aren't known, the seams are cut the same way, such a cut
# gets the bounded rules' reach instead, and the scan logs it. Where a seam's canary is missing, or one of its
# findings can't be placed, or one longer than the bound meets the seam's own edge across one of its cuts, the chunks
# it covers are withheld.
#
# Each view reads a window's edges its own way: a chunk has its header line before its window and nothing after it,
# where the text has the window before and the next one after, and a seam starts and ends mid-text. So a rule that
# reads what lies around its match (a word boundary or a line's start at an edge, words near the match, as
# ls-google-app-password reads them, the card rule's card word, a card word or the app password's words in the
# header) can find a match in one chunk and none in the chunk beside it, which holds the same characters. Every
# finding a chunk keeps is therefore put on every other chunk of its run holding a part of it (_spread): what any
# view finds is redacted in every chunk holding it. The card rule runs outside gitleaks, so it runs here too
# (scan_and_redact's cards): over each chunk, and over the text the windows were cut from, its findings put on every
# chunk holding a part of them; its reach (a number of at most 31 characters and 40 on each side) is far under the
# overlap, so that text holds every number a cut splits or keeps from its word. The card pass after the scan
# (_cards_after), for a number a redaction brought within 40 characters of its word (no card by the rule on the text
# as written), reads each redacted chunk as the scan left it, once, and puts what it finds on every chunk of the run
# holding a part of it.

_Seam = collections.namedtuple("_Seam", "text pre g0 g1 n own members near", defaults=(False,))
# text: the staged text, `pre` characters of prefix lines (_slice_prefix of the run's whole text) and then the run's
# text from character g0 to g1 (of n); own: the edges of the cuts this seam is for; members: (item index, the window's
# start in the run's text, its length, its chunk's header length) for every chunk whose window meets [g0, g1); near:
# a join's window (_doc_seams), where a NEAR_RULES finding is kept only near one of its keywords (_drop_far).


def _cut_runs(texts, idxs):
    """[(run, h)] for idxs, one document's chunks in order (indexes into texts): each run two or more chunks in a row
    that are windows of one text as common.windows cuts it. Every chunk of a run is h characters of header, ending in
    a line break, and then its window; each one but the last has a window of the same length; and each later one has the
    same header and a window starting with the last OVERLAP characters of the one before. The header is a reader's
    header line and, in the pieces of a table's long row (readers/sheets.py: _pieces), what stands in front of each
    piece too, the sheet's name and the table's header: with them each of those is WINDOW characters long, and a row has
    no line break, so they end at the last one (_repeated)."""
    w, o = C.WINDOW, C.OVERLAP
    out, k = [], 0
    while k < len(idxs) - 1:
        a = texts[idxs[k]]
        h, j = len(a) - w, k
        if h >= 1 and a[h - 1] == "\n":
            long, first = len(a), texts[idxs[k + 1]]
            if len(first) > h + o and first.startswith(a[:h]) and first[h:h + o] != a[-o:]:
                h = _repeated(a, first, h)
            head = a[:h]
            while j + 1 < len(idxs):
                prev, b = texts[idxs[j]], texts[idxs[j + 1]]
                if len(prev) != long or len(b) <= h + o or not b.startswith(head) or b[h:h + o] != prev[-o:]:
                    break
                j += 1
        if j > k:
            out.append(([idxs[m] for m in range(k, j + 1)], h))
            k = j + 1
        else:
            k += 1
    return out


def _repeated(a, b, h):
    """Where the window starts if a and the next one b are two pieces of one row, whose header line has h characters:
    behind the last line break of b. Else h. Whether they are, _cut_runs looks at next."""
    at = b.rfind("\n", h, h + C.WINDOW - C.OVERLAP) + 1
    return at if at > h and len(a) - at > C.OVERLAP else h


def _byte_offsets(t, positions):
    """{position: the UTF-8 length of t[:position]} for character positions, from one pass over t."""
    at, off, last = {}, 0, 0
    for i in sorted(set(positions)):
        off += len(t[last:i].encode("utf-8"))
        at[i], last = off, i
    return at


def _measured_spans(t):
    """[(start, end)] in characters of t: every stretch _window_bound measures for MEASURED_RULES, each from the anchor
    its rule's matches start at, so a match of one of those rules lies inside one of them."""
    spans = (_curl_spans(t) + _user_flag_spans(t) + _otpauth_spans(t) + _url_credential_spans(t)
             + _jwt_base64_spans(t) + _pem_spans(t))
    body = _pem_body_spans(t.translate(_FOLD_AS_RUN).encode("utf-8"))       # in bytes: _FOLD_AS_RUN keeps them
    if body:
        b = t.encode("utf-8")
        for a, z in body:
            if z - a > 3 * LONGEST_BOUNDED_MATCH:        # only a longer one can reach past the bound's (_cut_stretches)
                more = 1 if z < len(b) and (b[z] & 0xC0) == 0x80 else 0
                spans.append((len(b[:a].decode("utf-8", "ignore")), len(b[:z].decode("utf-8", "ignore")) + more))
    return spans


_FOLD_AS_ONE = {0x17F: "s", 0x212A: "k", 0x130: "i", 0x131: "i"}    # _FOLD_AS_RUN, one character for one
_RUN_TEXT = re.compile("[%s]+" % re.escape(RUN_CHARS))


def _cut_stretches(t, edges):
    """[(lo, hi)] in characters of t, one for each cut [(c1, c2)] (its two edges: the next window's start and this
    window's end): a stretch of t holding every match gitleaks 8.30.1 with the pinned config can make across either
    edge, by _window_bound's reasoning read around the cut. A bounded rule's match is at most three times
    LONGEST_BOUNDED_MATCH bytes, so it lies within as many characters of the edge it crosses. A one-line rule's match
    is a part of one run of RUN_CHARS and at most ONE_LINE_REST bytes more: when the run is longer than the rest of that
    bound, the match lies within ONE_LINE_REST characters of the run's ends, and the run comes within as much of the
    cut. A match of MEASURED_RULES lies in a stretch _measured_spans gives, one that meets the cut. The stretch is the
    union, a character more on each side, cut to t. So a run of key characters or a long key far from a cut is no
    business of its stretch: one text's runs widen only the stretches of the cuts near them."""
    import bisect
    lb, rest, n = 3 * LONGEST_BOUNDED_MATCH, ONE_LINE_REST, len(t)
    runs = []
    for m in _RUN_TEXT.finditer(t.translate(_FOLD_AS_ONE)):
        a, z = m.span()
        if 3 * (z - a) > lb - rest and len(t[a:z].encode("utf-8")) > lb - rest:
            runs.append((a, z))
    ends = [z for _a, z in runs]
    measured = [(a, z) for a, z in _measured_spans(t) if z - a > lb]
    out = []
    for c1, c2 in edges:
        lo, hi = c1 - lb - 1, c2 + lb + 1
        k = bisect.bisect_right(ends, c1 - rest - 1)
        while k < len(runs) and runs[k][0] < c2 + rest + 1:
            lo, hi = min(lo, runs[k][0] - rest - 1), max(hi, runs[k][1] + rest + 1)
            k += 1
        for a, z in measured:
            if a <= c2 and z >= c1:
                lo, hi = min(lo, a - 1), max(hi, z + 1)
        out.append((max(0, lo), min(n, hi)))
    return out


def _run_seams(texts, run, h):
    """(seams, withheld, unpinned) for one run (_cut_runs): its seams; the item indexes of the chunks no seam covers,
    the two beside each cut whose stretch (_cut_stretches) is over SLICE_BYTES; and how many seams were cut without
    the bounds. A run of SLICE_BYTES or less is one seam, the whole text. A longer one gets a seam for each cut's
    stretch, the stretches of cuts in a row joined while they fit in SLICE_BYTES. When the scanner isn't
    SCANNER.measured the stretches rest on bounds that may not hold for it (_pinned): its seams are cut all the same
    and counted (scan_and_redact logs them), and a cut whose stretch is over SLICE_BYTES gets the bounded rules'
    reach around it instead of having its chunks withheld, so it is never read less than the chunks alone."""
    w, o = len(texts[run[0]]) - h, C.OVERLAP             # the first window's length: WINDOW, or a row's piece
    head = texts[run[0]][:h]
    body = texts[run[0]][h:] + "".join(texts[i][h + o:] for i in run[1:])
    n = len(body)
    starts = [m * (w - o) for m in range(len(run))]
    lens = [len(texts[i]) - h for i in run]
    prefix = _slice_prefix(head + body)

    def seam(g0, g1, cuts):
        return _Seam(prefix + body[g0:g1], len(prefix), g0, g1, n,
                     tuple(sorted(x for m in cuts for x in (starts[m], starts[m] + o))),
                     tuple((run[m], starts[m], lens[m], h) for m in range(len(run))
                           if starts[m] < g1 and starts[m] + lens[m] > g0))

    if len(body.encode("utf-8")) <= SLICE_BYTES:
        return [seam(0, n, range(1, len(run)))], [], 0
    pinned = _scanner_version() == SCANNER.measured
    lb = 3 * LONGEST_BOUNDED_MATCH
    cuts = range(1, len(run))
    stretch = dict(zip(cuts, _cut_stretches(body, [(starts[m], starts[m] + o) for m in cuts])))
    at = _byte_offsets(body, [x for span in stretch.values() for x in span])
    withheld = set()
    for m in cuts:
        lo, hi = stretch[m]
        if at[hi] - at[lo] <= SLICE_BYTES:
            continue
        if pinned:
            del stretch[m]
            withheld.update((run[m - 1], run[m]))
        else:                                            # the bounded rules' reach: at most 4 bytes a character
            stretch[m] = (max(0, starts[m] - lb - 1), min(n, starts[m] + o + lb + 1))
    at = _byte_offsets(body, [x for span in stretch.values() for x in span])
    out, m = [], 1
    while m < len(run):
        if m not in stretch:
            m += 1
            continue
        lo, hi = stretch[m]
        last = m
        while last + 1 in stretch:
            lo2, hi2 = min(lo, stretch[last + 1][0]), max(hi, stretch[last + 1][1])
            if at[hi2] - at[lo2] > SLICE_BYTES:
                break
            lo, hi, last = lo2, hi2, last + 1
        out.append(seam(lo, hi, range(m, last + 1)))
        m = last + 1
    return out, sorted(withheld), 0 if pinned else len(out)


def _plan_seams(texts, runs, gaps=None, owners=None):
    """(seams, withheld, unpinned) for runs, each one document's chunks in order (indexes into texts): every run's
    seams and every document's windows around the joins of its sections (_doc_seams; gaps: None, or one {position:
    [text]} for each run, its document's gaps), {item index: [UNSLICEABLE]} for the chunks no run's seam covers, and
    how many seams were cut, or windows read, on a scanner other than SCANNER.measured (_run_seams, _doc_seams).
    owners: None, or a list each seam's run (its index in runs) is appended to, in the seams' order."""
    seams, withheld, unpinned = [], {}, 0
    for r, idxs in enumerate(runs):
        at = len(seams)
        for run, h in _cut_runs(texts, idxs):
            got, left, u = _run_seams(texts, run, h)
            seams += got
            withheld.update((i, [UNSLICEABLE]) for i in left)
            unpinned += u
        got, u = _doc_seams(texts, idxs, gaps[r] if gaps else None)
        seams += got
        unpinned += u
        if owners is not None:
            owners += [r] * (len(seams) - at)
    return seams, withheld, unpinned


def _doc_text(texts, idxs, gaps=None):
    """(text, members, joins) for one document's chunks in order (idxs), or None when they hold fewer than two
    sections, or none holds any text: the text of each section (a run of windows, _cut_runs, joined back as
    _windows_of joins it, or one chunk's text after its first line, its header), and each of the document's gaps
    (gaps: {position in idxs: [text]}, the text its reader read and put in no chunk, Doc.gaps) before the section
    at its position, all joined by a line break in order; members as _Seam.members holds them, each chunk's place
    in that text; joins, where each line break that joins two parts stands. A reader that cuts a text at its
    headings (or into pages, or turns) keeps a section's words from the next section's chunks, and from a heading it
    put in no chunk, so a rule that needs words near its match, or anywhere, reads them only here. A chunk that is a
    header alone adds nothing."""
    runs = {run[0]: (run, h) for run, h in _cut_runs(texts, idxs)}
    pending = sorted((gaps or {}).items())
    parts, members, joins = [], [], []
    state = {"at": 0, "gap": 0}

    def add(body, mem):
        if parts:
            joins.append(state["at"])
            parts.append("\n")
            state["at"] += 1
        members.extend((j, state["at"] + a, n, hh) for j, a, n, hh in mem)
        parts.append(body)
        state["at"] += len(body)

    def gaps_to(k):                                      # the gaps at a position up to k, in order
        while state["gap"] < len(pending) and pending[state["gap"]][0] <= k:
            for g in pending[state["gap"]][1]:
                add(g, ())
            state["gap"] += 1
    k = 0
    while k < len(idxs):
        gaps_to(k)
        i = idxs[k]
        if i in runs:
            run, h = runs[i]
            body, mem = _windows_of(texts, run, h)
            k += len(run)
        else:
            t = texts[i]
            h = t.find("\n") + 1
            k += 1
            if h == 0 or h >= len(t):
                continue
            body, mem = t[h:], ((i, 0, len(t) - h, h),)
        add(body, mem)
    gaps_to(len(idxs))
    if not joins or not members:
        return None
    return "".join(parts), tuple(members), joins


def _join_reach():
    """How many characters a document's sections are read on each side of a join (_doc_seams): a NEAR_RULES rule's
    reach (its words within that many characters of its match: 100), the longest match of a rule whose words needn't
    be in it (NEAR_MATCH, FAR_MATCH: slack-config-access-token's 178) and the longest far keyword (_far_keywords: 25),
    303. A match of such a rule within 100 characters of its words on the other side of a join, or across a heading
    between (a gap, under 40 characters), lies in the join's window with them and away from its edges: a rule's words
    at the end of one section, or in a heading in no chunk, and its match under the next, which is what the joined
    reading is for. A gitleaks rule's match further from its words than that, across a join, is read as each chunk
    alone reads it, and the app-password rule keeps nothing past its reach in a window (_drop_far)."""
    return (max(NEAR_RULES.values()) + max(list(NEAR_MATCH.values()) + list(FAR_MATCH.values()))
            + max(len(k) for k in _far_keywords()))


def _doc_seams(texts, idxs, gaps=None):
    """(seams, unpinned) for one document's chunks in order: a window of its sections' joined text (_doc_text, with
    its gaps) around each join, _join_reach() characters on each side, read only when it holds a far keyword
    (_far_in), its prefix lines that window's own. Only a rule whose words
    needn't be in its match, which gitleaks runs on a fragment that holds them anywhere, needs the part beside its
    words, and it never runs on text further from them than the window. A rule whose match holds its keyword finds
    more there only in a match across the join itself; with the built-in readers a part after a join starts with a
    heading or a speaker's name, which no such match takes in, and a plug-in reader's joins are read as 0.1.3 read
    every join (not at all) unless a window holds a far keyword. A window's text may start and end mid-line, and a
    NEAR_RULES finding in it is kept only near one of its keywords (near, _drop_far), never as alone on its line;
    own: every join in the window. A window the one before already is (a text shorter than a window) is read once.
    unpinned: how many windows were read on a scanner other than SCANNER.measured, whose rules the far keywords may
    not cover."""
    got = _doc_text(texts, idxs, gaps)
    if got is None:
        return [], 0
    body, members, joins = got
    n, r = len(body), _join_reach()
    out, last = [], None
    for j in joins:
        g0, g1 = max(0, j - r), min(n, j + 1 + r)
        if (g0, g1) == last:
            continue
        text = body[g0:g1]
        if not _far_in(text):
            continue
        last = (g0, g1)
        prefix = _slice_prefix(text)
        out.append(_Seam(prefix + text, len(prefix), g0, g1, n,
                         tuple(x for k in joins if g0 <= k < g1 for x in (k, k + 1)),
                         tuple(m for m in members if m[1] < g1 and m[1] + m[2] > g0),
                         True))
    if not out:
        return [], 0
    return out, 0 if _scanner_version() == SCANNER.measured else len(out)


def _char_spans(t, fs):
    """[(start, end, rule)] in characters of t for t's findings fs (in its lines and columns), each as _spans places
    it alone. Raises _Unmappable."""
    b = t.encode("utf-8")
    starts = _line_starts(b)
    out = []
    for f in fs:
        s, e = _finding_span(b, starts, f)
        out.append((len(b[:s].decode("utf-8")), len(b[:e].decode("utf-8")), f["rule"]))
    return out


def _seam_findings(seam, spans):
    """Of a seam's findings [(start, end, rule)] in characters of its text, those it gives its chunks, as [(start,
    end, rule)] in characters of the run's text: every one, as for the one text the windows were cut from, so a
    finding the cut keeps from a chunk's own scan (a secret across it, or one whose rule needs words the chunk
    doesn't hold: near it, as ls-google-app-password's, or anywhere, as _FAR_KEYWORDS') is redacted in every chunk
    holding a part of it. One in the prefix lines is the scan's own. One at the seam's edge (not the run's) is a
    stretch the seam may not hold whole: another seam holds it, unless it crosses one of this seam's own cuts, which is
    longer than the bound and raises _LongAtEdge (nothing shows all of it was seen). A chunk's window lies inside the
    seam of the cut it starts at (the first chunk's, of the first cut), away from that seam's edges, so every finding
    inside one chunk is given by a seam."""
    kept = []
    for s, e, rule in spans:
        if s < seam.pre:
            if not (s == seam.pre - 1 and seam.g0 == 0 and e > seam.pre):
                continue
            s = seam.pre                                 # a context character before the text: the "#" line's break
        bs, be = seam.g0 + s - seam.pre, seam.g0 + e - seam.pre
        if (bs == seam.g0 and seam.g0 > 0) or (be >= seam.g1 and seam.g1 < seam.n):
            if any(bs < x < be for x in seam.own):
                raise _LongAtEdge([rule])
            continue
        kept.append((bs, be, rule))
    return kept


def _onto_chunks(seam, kept):
    """{item index: [(start, end, rule)]}: each crossing finding (in the run's text) on every chunk holding a part of
    it, in characters of that chunk's text."""
    out = {}
    for bs, be, rule in kept:
        for i, a, length, h in seam.members:
            lo, hi = max(bs, a), min(be, a + length)
            if lo < hi:
                out.setdefault(i, []).append((h + lo - a, h + hi - a, rule))
    return out


def _seam_heading(seam, bs, be):
    """The item index of the chunk whose section starts with the line holding a join window's finding [bs, be) (in
    the run's text): that line the first after a join, the heading a heading section's chunks repeat in their header
    lines; else None, as for a finding in a gap (no chunk starts there) or in any other seam."""
    if not seam.near:
        return None
    t, off = seam.text, seam.pre - seam.g0
    nl = t.rfind("\n", seam.pre, off + bs)
    if nl < 0 or "\n" in t[off + bs:off + be] or nl - off not in seam.own[::2]:
        return None
    return next((i for i, a, _n, _h in seam.members if a == nl - off + 1), None)


def _in_first_line(t, s, e):
    """Whether t[s:e], in a chunk's text, stands in the first line after its header line: the heading a heading
    section's first chunk starts with."""
    h = t.find("\n") + 1
    return 0 < h <= s and "\n" not in t[h:e]


def _windows_of(texts, run, h):
    """(the text a run's windows were cut from, its members: (item index, the window's start in that text, its
    length, its chunk's header length) for each chunk in order, as _Seam.members holds them)."""
    w, o = len(texts[run[0]]) - h, C.OVERLAP             # as _run_seams
    body = texts[run[0]][h:] + "".join(texts[i][h + o:] for i in run[1:])
    return body, tuple((i, m * (w - o), len(texts[i]) - h, h) for m, i in enumerate(run))


def _spread(members, spans):
    """{item index: [(start, end, rule)]}: each of one run's chunks' own findings (spans: {item index: [(start, end,
    rule)]}, in characters of that chunk's text; members: _windows_of's) put on every other chunk of the run holding a
    part of it, at the part it holds, in characters of that chunk's text: a part in a window on the chunks whose
    windows hold it (the one before and the one after, in their overlaps; no other window meets this one), and a part
    in the header, which every chunk of the run starts with, on every other chunk's header."""
    out = {}
    at = {m[0]: k for k, m in enumerate(members)}
    for i, got in spans.items():
        k = at.get(i)
        if k is None:
            continue
        _i, a, n, h = members[k]
        for s, e, rule in got:
            if s < h:
                for j, _a, _n, _h in members:
                    if j != i:
                        out.setdefault(j, []).append((s, min(e, h), rule))
            lo, hi = max(s, h), min(e, h + n)
            if lo >= hi:
                continue
            bs, be = a + lo - h, a + hi - h
            for j, a2, n2, h2 in members[max(0, k - 1):k + 2]:
                x, y = max(bs, a2), min(be, a2 + n2)
                if j != i and x < y:
                    out.setdefault(j, []).append((h2 + x - a2, h2 + y - a2, rule))
    return out


def _mark(text, spans):
    """(text with the character spans [(start, end, rule)] replaced as _apply replaces its, the marks' places): the
    places [(start in the result, end in it, start in text, end in text)] for each mark, in order."""
    merged = []
    for s, e, rule in sorted(spans):
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
            if rule not in merged[-1][2]:
                merged[-1][2].append(rule)
        else:
            merged.append([s, e, [rule]])
    out, places, pos, at = [], [], 0, 0
    for s, e, rules in merged:
        out.append(text[pos:s])
        at += s - pos
        mark = "[redacted: %s]" % "+".join(rules)
        out.append(mark)
        places.append((at, at + len(mark), s, e))
        at += len(mark)
        pos = e
    out.append(text[pos:])
    return "".join(out), places


def _unmark(places, s, e):
    """The span [s, e) of a marked text (_mark) in the text before marking; a span meeting a mark takes in all that
    the mark stands for."""
    def back(p, end):
        shift = 0
        for ms, me, os_, oe in places:
            if p < ms or (end and p == ms):
                break
            if p < me or (end and p == me):
                return oe if end else os_
            shift = oe - me
        return p + shift
    return back(s, False), back(e, True)


def _more_spans(text, findings, more):
    """[(start byte, end byte, rule)] of the spans `more` ([(start, end, rule)] in characters of text) that the
    findings' own spans (_spans) don't already cover, each once."""
    if not more:
        return []
    b = text.encode("utf-8")
    have = [(s, e) for s, e, _r in _spans(b, findings)] if findings else []
    at = _byte_offsets(text, [x for s, e, _r in more for x in (s, e)])
    out = []
    for s, e, rule in sorted(more):
        bs, be = at[s], at[e]
        if any(a <= bs and be <= z for a, z in have):
            continue
        out.append((bs, be, rule))
        have.append((bs, be))
    return out


def _apply_more(text, findings, more):
    """(redacted text, n, rules): text with its own findings and the spans `more` adds (_more_spans) replaced, the
    rules one per finding and one per added span. Raises _Unmappable as _apply does."""
    red, places, rules = _apply_placed(text, findings, more)
    return red, len(places), rules


def _apply_placed(text, findings, more):
    """(redacted text, places, rules): _apply_more's text and rules, or with `more` None _apply's (its spans as _spans
    gives them, none merged again), and each mark's place [(start in the result, end in it, start in text, end in
    text)] in characters, in order, as _mark gives them (_unmark reads them). Raises _Unmappable as _apply does."""
    b = text.encode("utf-8")
    if more is None:
        added, merged = [], (_spans(b, findings) if findings else [])
    else:
        added = _more_spans(text, findings, more)
        spans = (_spans(b, findings) if findings else []) + [[s, e, [r]] for s, e, r in added]
        spans.sort()
        merged = []
        for s, e, rules in spans:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
                merged[-1][2] += [r for r in rules if r not in merged[-1][2]]
            else:
                merged.append([s, e, list(rules)])
    out, places, pos, at, ch = [], [], 0, 0, 0
    for s, e, rules in merged:
        keep = b[pos:s].decode("utf-8")
        mark = "[redacted: %s]" % "+".join(rules)
        gone = len(b[s:e].decode("utf-8"))
        out += [keep, mark]
        at += len(keep)
        ch += len(keep)
        places.append((at, at + len(mark), ch, ch + gone))
        at += len(mark)
        ch += gone
        pos = e
    out.append(b[pos:].decode("utf-8"))
    return "".join(out), places, [f["rule"] for f in findings] + [r for _s, _e, r in added]


class _Found(dict):
    """scan_and_redact's result, {key: (redacted_text, n_redactions, rule_ids)}, and as `found` one dict for each of
    its runs, {text: [rule ids]}: the text of every finding the scan kept in the run's chunks and in its seams (one
    in a gap among them), as the scan read it; as `heads` one dict for each run, {text: {item keys}}: the text of each
    NEAR_RULES finding that stands in a section's first line, its heading (_seam_heading, _in_first_line), and the
    key of the chunk that section starts with; and as `digits`, when it ran the card rule, one set for each run: the
    digits of every number the card rule found in it (_card_findings), else None."""
    found = ()
    heads = ()
    digits = None


def scan_and_redact(items, staging_dir, runs=(), cards=None):
    """items = [(key, text)] → {key: (redacted_text, n_redactions, rule_ids)}.

    redacted_text is None when the item had a finding that couldn't be located, or still had one after
    redaction: the caller must then store nothing of that item's text (redact_docs writes the generic
    withheld line for a chunk and refuses a document whose meta item comes back None, unless it came back
    withheld as UNSLICEABLE and the document's path line, scanned alone, is clean). rule_ids has one
    entry per finding kept (where the item is redacted, a twin inside its default rule's finding and an
    ls-url-userinfo decoded copy beside its raw finding are dropped first: _drop_twins, _drop_decoded_copies).
    Raises SecretScanError on any gitleaks failure, and when gitleaks reports an item's canary or the probe's canary
    another way than 8.30.1, or not the probe's at all (_check_canaries, _check_probe); stores nothing itself.

    An item whose UTF-8 text is under FRAGMENT_MIN_BYTES is staged whole, one file, in both passes, as it always was
    (even when redacting it made it longer). A longer one is staged as overlapping slices (_slice_plan), each under
    FRAGMENT_MIN_BYTES with its prefix lines and canary tail, so gitleaks 8.30.1 reads each as one fragment; every
    finding is mapped back to the item and counted once, and every slice's canary must come back, or the item is
    withheld (ls-unscanned). Its second pass slices the redacted text afresh. It comes back None with the rule id
    ls-unsliceable, since no slicing is shown safe for it, when its slices would need more overlap than half a slice,
    when a finding longer than its window bound meets a cut and no other slice's finding covers it (_item_findings),
    or when the scanner isn't SCANNER.measured (_pinned).

    An item that holds a Markdown escape, or punctuation after what may be a key, is scanned a second time without
    the one and with blanks for the other (_plain), and so is a seam: what is found only there is redacted where it stands
    in the text as written, one rule id more for each, and a text whose second reading failed, or still has a finding once
    redacted, is withheld as for the text itself.

    runs: lists of item keys, each one document's chunks in order (redact_docs passes them), with a _Gap among them
    for each text its reader read and put in no chunk (Doc.gaps), where it comes: a gap is read in the document's
    sections' joined text alone (_doc_seams), never staged, stored or returned itself. The chunks among them
    that are windows of one text are scanned joined as well, in seams staged beside the items in both passes, and
    every finding of a seam is redacted in every chunk holding a part of it, one rule id more for each chunk it adds a
    span to that the chunk's own findings don't cover (the section "windows cut from one text"). Such a chunk comes
    back None with ls-unsliceable when it is beside a cut no seam can hold (_run_seams), or a seam's finding longer
    than the bound meets the seam's edge across one of its cuts; with ls-unscanned when a seam's canary is missing;
    with the seam's rules when a seam's finding can't be placed; and with the rules of what is left when the seam,
    redacted, still has a finding in the chunk. Seams cut without the bounds (another gitleaks) are logged as
    scan-bounds-unpinned. Every finding a chunk among them keeps is also redacted in every other chunk of its run
    holding a part of it (_spread), one rule id more for each chunk it adds a span to, as for a seam's.

    cards: None, or one tuple of card-exempt keys for each of runs (its document's reader's): the card rule
    (redact_cards) then runs on every chunk of runs and on the text each run of windows was cut from (_card_findings),
    and its findings are redacted like the scan's, rule id card-number, one per span added; a chunk with nothing
    else to redact then goes through the second pass too.

    The result's `found` (_Found) holds, for each of runs, the text of every finding a chunk of it kept and every
    finding of its seams, a finding in a gap included, with its rule ids (redact_docs redacts it elsewhere in the
    document); the card rule's are not among them. Its `heads` holds, for each of runs, the text of every NEAR_RULES
    finding in the first line of a section, its heading, and the chunk that section starts with."""
    keys = [k for k, _ in items]
    if len(set(keys)) != len(keys):
        raise ValueError("scan_and_redact: duplicate item keys")
    if cards is not None and len(cards) != len(runs):
        raise ValueError("scan_and_redact: cards needs one entry for each run")
    texts = [_clean(t) for _, t in items]
    if not texts:
        return {}
    index = {k: i for i, k in enumerate(keys)}
    staging_dir = Path(staging_dir)
    staging_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    work = tempfile.mkdtemp(prefix="scan-", dir=str(staging_dir))
    canary = "lscanary" + os.urandom(16).hex()
    try:
        plans, unpinned = _pinned([_slice_plan(t) for t in texts])
        if unpinned:
            C.log_event("scan-bounds-unpinned", items=unpinned, version=_scanner_version()[:40],
                        bounds=SCANNER.measured)
        run_idx, run_gaps = [], []
        for run in runs:                                 # a run's item keys, and its gaps by their place among them
            idxs, gaps = [], {}
            for k in run:
                if isinstance(k, _Gap):
                    gaps.setdefault(len(idxs), []).append(_clean(k.text))
                else:
                    idxs.append(index[k])
            run_idx.append(idxs)
            run_gaps.append(gaps)
        owner = []                                       # each seam's run
        seams, withheld, loose = _plan_seams(texts, run_idx, run_gaps, owner)
        finds = [{} for _r in run_idx]                   # each run's finding texts (_Found.found)
        heads = [{} for _r in run_idx]                   # each run's NEAR_RULES texts in a heading (_Found.heads)

        def note(r, text, rule, head=None):              # a finding's text, for _Found.found, as it's written and
            for x in {text, _ESCAPES.sub("", text)}:     # without its escapes; head: the chunk whose section's first
                rules = finds[r].setdefault(x, [])       # line, its heading, holds it
                if rule not in rules:
                    rules.append(rule)
                if head is not None and rule in NEAR_RULES:
                    heads[r].setdefault(x, set()).add(keys[head])
        if loose:                                        # seams cut on bounds this gitleaks may not hold to
            C.log_event("scan-bounds-unpinned", seams=loose, version=_scanner_version()[:40],
                        bounds=SCANNER.measured)
        n_items = len(texts)
        staged = list(zip(range(n_items), texts, plans)) + [(n_items + j, s.text, None) for j, s in enumerate(seams)]
        views = {}                                       # number of a text that is read twice -> (its _Plain, its own
        for n, t, _plan in list(staged):                 # number, its plan)
            v = _plain(t)
            if v is not None:
                views[n] = (v, len(staged), _pinned([_slice_plan(v.text)])[0][0])
                staged.append((views[n][1], v.text, views[n][2]))
        seam_files = range(n_items, len(staged))
        units, found = _stage_and_scan(work, "chunks", staged, canary, len(staged), len(staged) + 1, seam_files)

        def without_escapes(n, *near):                   # _plain_spans of the text of number n
            if n not in views:
                return [], True
            v, at, plan = views[n]
            return _plain_spans(v, plan, units[at], found, *near)

        def withhold(seam, rules):
            for i, _a, _n, _h in seam.members:
                withheld.setdefault(i, [])
                withheld[i] += [r for r in rules if r not in withheld[i]]

        more, marked = {}, []
        for j, s in enumerate(seams):
            fs, seen = _item_findings(s.text, None, units[n_items + j], found)
            fs = _drop_far(s.text, _drop_twins(s.text, fs), s.pre, s.near)
            rules = [f["rule"] for f in fs]
            if not seen:                                 # gitleaks never read the seam: its chunks are withheld
                withhold(s, rules + [UNSCANNED])
                continue
            try:
                kept = _seam_findings(s, _char_spans(s.text, fs))
                got, seen = without_escapes(n_items + j, s.pre, s.near)
                kept += _beside(_seam_findings(s, got), kept)
            except _LongAtEdge as e:
                withhold(s, list(e.args[0]) + [UNSLICEABLE])
                continue
            except _Unmappable:
                withhold(s, rules)
                continue
            if not seen:
                withhold(s, rules + [UNSCANNED])
                continue
            for a, z, rule in kept:                      # one wholly in a gap included: no chunk holds it
                note(owner[j], s.text[s.pre + a - s.g0:s.pre + z - s.g0], rule,
                     _seam_heading(s, a, z) if rule in NEAR_RULES else None)
            if kept:
                for i, spans in _onto_chunks(s, kept).items():
                    more.setdefault(i, []).extend(spans)
                marked.append((j, s, kept))
        own = {}                                         # item index -> (its findings, read?), or what it raised
        bare = {}                                        # item index -> what only its second reading shows
        for i, t in enumerate(texts):
            if i in withheld or plans[i] is UNSLICEABLE:
                continue
            try:
                fs, seen = _item_findings(t, plans[i], units[i], found)
                fs = _drop_far(t, _drop_twins(t, fs))
                if i in views and seen:
                    got, seen = without_escapes(i)
                    if got:
                        try:
                            got = _beside(got, _char_spans(t, fs))
                        except _Unmappable:
                            pass                         # that chunk is withheld below (_apply)
                        bare[i] = got
                        more.setdefault(i, []).extend(got)
            except (_LongAtEdge, _Unmappable) as e:
                own[i] = e
                continue
            own[i] = (fs, seen)
        cuts = [_cut_runs(texts, idxs) for idxs in run_idx]
        for r, idxs in enumerate(run_idx):               # each run's chunks' own findings, for _Found.found
            inside = {i for run, _h in cuts[r] for i in run[1:]}     # a window that starts inside its section
            for i in idxs:
                got = own.get(i)
                if isinstance(got, tuple) and (got[0] or bare.get(i)) and got[1]:
                    try:
                        for a, z, rule in _char_spans(texts[i], got[0]) + bare.get(i, []):
                            note(r, texts[i][a:z], rule, i if rule in NEAR_RULES and i not in inside
                                 and _in_first_line(texts[i], a, z) else None)
                    except _Unmappable:
                        pass                             # that chunk is withheld below (_apply)
        card_digits = [set() for _r in run_idx] if cards is not None else None
        found_cards = _card_findings(texts, run_idx, cards, card_digits, run_gaps) if cards is not None else {}
        for i, spans in found_cards.items():
            more.setdefault(i, []).extend(spans)
        for run_cuts in cuts:                            # what one chunk keeps goes onto the chunks holding it too
            for run, h in run_cuts:
                _body, members = _windows_of(texts, run, h)
                kept = {}
                for i, _a, _n, _h in members:
                    got, spans = own.get(i), list(found_cards.get(i, ())) + bare.get(i, [])
                    if isinstance(got, tuple) and got[0] and got[1]:
                        try:
                            spans += _char_spans(texts[i], got[0])
                        except _Unmappable:
                            pass                         # that chunk is withheld below (_apply)
                    if spans:
                        kept[i] = spans
                for i, spans in _spread(members, kept).items():
                    more.setdefault(i, []).extend(spans)
        out = _Found()
        out.found = finds
        out.heads = heads
        out.digits = card_digits
        redone = []
        skipped = unsliceable = 0
        for i, (k, t) in enumerate(zip(keys, texts)):
            if i in withheld:
                out[k] = (None, 0, list(withheld[i]))
                unsliceable += UNSLICEABLE in withheld[i]
                skipped += UNSCANNED in withheld[i]
                continue
            if plans[i] is UNSLICEABLE:
                out[k] = (None, 0, [UNSLICEABLE])
                unsliceable += 1
                continue
            got = own[i]
            if isinstance(got, _LongAtEdge):
                out[k] = (None, len(got.args[0]), list(got.args[0]) + [UNSLICEABLE])
                unsliceable += 1
                continue
            if isinstance(got, _Unmappable):
                out[k] = (None, len(got.args[0]), list(got.args[0]))
                continue
            fs, seen = got
            if not seen:                                 # gitleaks never read it: store none of it
                out[k] = (None, len(fs), [f["rule"] for f in fs] + [UNSCANNED])
                skipped += 1
                continue
            if not fs and not more.get(i):
                out[k] = (t, 0, [])
                continue
            rules = [f["rule"] for f in fs]
            try:
                if more.get(i):
                    red, n, rules = _apply_more(t, fs, more[i])
                else:
                    red, n = _apply(t, fs)
            except _Unmappable:
                out[k] = (None, len(fs), rules)
                continue
            out[k] = (red, n, rules)
            redone.append(i)
        if cards is not None:                            # the card rule again over the redacted chunks
            _cards_after(texts, keys, run_idx, cards, own, more, out, redone)
        if redone or marked:                             # the second pass: nothing may be left
            reds = [out[keys[i]][0] for i in redone]
            # an item staged whole the first time is staged whole again, as it always was, even when redacting it
            # made it longer than FRAGMENT_MIN_BYTES
            plans2, _n = _pinned([None if plans[i] is None else _slice_plan(r) for i, r in zip(redone, reds)])
            checks = [_mark(s.text, [(s.pre + a - s.g0, s.pre + z - s.g0, r) for a, z, r in kept])
                      for _j, s, kept in marked]
            staged2 = list(zip(redone, reds, plans2)) + [(n_items + j, c[0], None)
                                                         for (j, _s, _k), c in zip(marked, checks)]
            views2 = {}                                  # as views, of the redacted texts
            for n, t, plan in list(staged2):
                v = _plain(t) if n in views and plan is not UNSLICEABLE else None
                if v is not None:
                    plan = None if views[n][2] is None else _pinned([_slice_plan(v.text)])[0][0]
                    views2[n] = (v, len(staged2), plan)
                    staged2.append((views[n][1], v.text, plan))
            units2, again = _stage_and_scan(work, "check", staged2, canary, None, len(staged), seam_files)

            def still(n, *near):                         # what the second reading of number n still has
                if n not in views2:
                    return [], True
                v, at, plan = views2[n]
                return _plain_spans(v, plan, units2[at], again, *near)
            for j, i in enumerate(redone):
                k = keys[i]
                red, n, rules = out[k]
                if plans2[j] is UNSLICEABLE:
                    out[k] = (None, n, rules + [UNSLICEABLE])
                    unsliceable += 1
                    continue
                try:
                    fs, seen = _item_findings(red, plans2[j], units2[j], again)
                    fs = _drop_far(red, fs)
                    if seen:
                        left, seen = still(i)
                        fs = fs + [{"rule": r} for _a, _z, r in left]
                except _LongAtEdge as e:
                    fs, seen = [{"rule": r} for r in e.args[0] + [UNSLICEABLE]], True
                    unsliceable += 1
                except _Unmappable as e:
                    fs, seen = [{"rule": r} for r in e.args[0]], True
                if fs or not seen:
                    out[k] = (None, n, rules + [f["rule"] for f in fs] + ([] if seen else [UNSCANNED]))
                    skipped += 0 if seen else 1
            for c, ((_j, s, _kept), (text, places)) in enumerate(zip(marked, checks)):
                fs, seen = _item_findings(text, None, units2[len(redone) + c], again)
                fs = _drop_far(text, _drop_twins(text, fs), s.pre, s.near)
                bad = {}                                 # item index -> the rules that withhold it
                every = [i for i, _a, _n, _h in s.members]
                try:
                    left, read = still(n_items + _j, s.pre, s.near) if seen else ([], False)
                    seen = seen and read
                    left = _seam_findings(s, [_unmark(places, a, z) + (r,)
                                              for a, z, r in _char_spans(text, fs) + left])
                except _LongAtEdge as e:
                    bad = dict.fromkeys(every, list(e.args[0]) + [UNSLICEABLE])
                except _Unmappable:
                    bad = dict.fromkeys(every, [f["rule"] for f in fs])
                else:                                    # a finding left withholds the chunks holding a part of it
                    bad = {i: [r for _a, _z, r in spans] for i, spans in _onto_chunks(s, left).items()}
                if not seen:                             # the seam isn't shown read: none of its chunks is clean
                    bad = {i: bad.get(i, []) + [UNSCANNED] for i in every}
                for i, rules in sorted(bad.items()):
                    k = keys[i]
                    if out[k][0] is None:
                        continue
                    out[k] = (None, out[k][1], out[k][2] + rules)
                    unsliceable += UNSLICEABLE in rules
                    skipped += UNSCANNED in rules
        if skipped:
            C.log_event("scan-skipped", items=skipped)   # gitleaks didn't read them: withheld or refused
        if unsliceable:
            C.log_event("scan-unsliceable", items=unsliceable)
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)

# ------------------------------------------------------------------ card numbers

# The word for "card" in Dutch, English, French, German, Hungarian, Italian, Portuguese, Spanish and Thai, with the
# Portuguese plural, which doesn't hold the singular, and the Thai word written as escapes, as the tests write it;
# for Danish, Norwegian and Swedish, their compounds that name a card, since "kort" alone also means "short".
CARD_WORDS = ("card", "visa", "mastercard", "amex", "credit", "debit", "kreditkarte", "karte", "kártya",
              "carte", "tarjeta", "carta", "cartão", "cartões", "cartoes", "kaart",
              "bankkort", "betalingskort", "betalkort", "dankort", "debetkort", "kortnummer", "kreditkort",
              "kredittkort",
              "\u0e1a\u0e31\u0e15\u0e23")
# A number of 15 or 16 digits, one space or hyphen allowed between two, with no digit (nor a digit and a space or
# hyphen) right before it or after it. The checks on what comes before it are made after its first digit, so the
# pattern starts with a digit, and re skips ahead to one instead of trying every place in the text: the same matches.
_CARD = re.compile(r"([0-9](?<![0-9][0-9])(?<![0-9][ -][0-9])(?:[ -]?[0-9]){14,15})(?![ -]?[0-9])")


def _exempt_line(keys):
    """The pattern a line exempt from the card rule starts with: one of `keys`, then a colon (any case, spaces
    allowed around the key); None for no keys."""
    keys = tuple(k for k in keys or () if isinstance(k, str) and k)
    if not keys:
        return None
    return re.compile(r"\s*(?:%s)\s*:" % "|".join(re.escape(k) for k in keys), re.I)


def _luhn(digits):
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = ord(ch) - 48
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _card_prefix_ok(d):
    if d[:2] in ("34", "37"):
        return len(d) == 15
    if len(d) != 16:
        return False
    return (d[0] == "4" or 51 <= int(d[:2]) <= 55 or 2221 <= int(d[:4]) <= 2720
            or d[:4] == "6011" or d[:2] == "65")


def redact_cards(text, exempt=()):
    """(text, n): a 15–16-digit number (spaces or hyphens allowed between digits) that passes Luhn, starts
    with a card prefix at the right length, and has a card word within 40 characters, becomes
    [redacted: card-number]. A line that starts with one of the keys in `exempt` and a colon (a reader's
    card_exempt_keys: its id columns, since Luhn alone passes many order numbers) is left alone; the pattern
    is built for each call. The 40 characters are counted in the text as written, and the words are looked for
    in that stretch casefolded, then, if none is there, in the same stretch put in NFC and casefolded: a word
    whose accent comes as a letter and a combining mark (as a PDF's text layer often gives it) counts as its
    composed form, and a word found as written counts as before. The text itself comes back as written, but
    for the numbers redacted."""
    if not text:
        return text, 0
    hits = _card_hits(text, _exempt_line(exempt))
    for s, e in reversed(hits):
        text = text[:s] + "[redacted: %s]" % CARD_RULE + text[e:]
    return text, len(hits)


def _card_hits(text, exempt_line):
    """[(start, end)] in characters of text: each number redact_cards redacts there, in order (exempt_line: the
    pattern _exempt_line built, or None)."""
    hits = []
    for m in _CARD.finditer(text):
        s, e = m.span(1)
        digits = re.sub(r"[ -]", "", m.group(1))
        if not (_card_prefix_ok(digits) and _luhn(digits)):
            continue
        near = text[max(0, s - 40):e + 40]
        folded = near.casefold()
        if not any(w in folded for w in CARD_WORDS):
            folded = C.nfc(near).casefold()          # the same stretch with every accent composed
            if not any(w in folded for w in CARD_WORDS):
                continue
        if exempt_line is not None:
            ls = text.rfind("\n", 0, s) + 1
            if exempt_line.match(text, ls):
                continue
        hits.append((s, e))
    return hits


def _card_findings(texts, runs, exempts, digits=None, gaps=None):
    """{item index: [(start, end, CARD_RULE)]} in characters of each item's text: the card rule (redact_cards) over
    every chunk of runs (lists of item indexes into texts, each one document's chunks in order), with that document's
    exempt keys (exempts: one tuple per run), over the text each run of windows among them was cut from (_cut_runs),
    and over the text of a document's sections joined (_doc_text, with its gaps: None, or one {position: [text]} for
    each run), every number found there put on each chunk holding a part of it, the part it holds. A number a cut
    splits is whole only there, and a card word the cut left in the chunk before, the section before or a heading in
    no chunk, is near it only there. digits: None, or one set for each run, which gets the digits of every number
    found for it."""
    out = {}

    def add(i, span):
        if span not in out.setdefault(i, []):
            out[i].append(span)
    for r, (idxs, keys) in enumerate(zip(runs, exempts)):
        line = _exempt_line(keys)
        seen = digits[r] if digits is not None else set()
        for i in idxs:
            for s, e in _card_hits(texts[i], line):
                add(i, (s, e, CARD_RULE))
                seen.add(re.sub(r"[ -]", "", texts[i][s:e]))
        views = [_windows_of(texts, run, h) for run, h in _cut_runs(texts, idxs)]
        whole = _doc_text(texts, idxs, gaps[r] if gaps else None)
        if whole is not None:
            views.append(whole[:2])
        for body, members in views:
            for s, e in _card_hits(body, line):
                seen.add(re.sub(r"[ -]", "", body[s:e]))
                for i, a, n, hh in members:
                    lo, hi = max(s, a), min(e, a + n)
                    if lo < hi:
                        add(i, (hh + lo - a, hh + hi - a, CARD_RULE))
    return {i: spans for i, spans in out.items() if spans}


def _cards_after(texts, keys, runs, exempts, own, more, out, redone):
    """The card rule again over each redacted chunk of runs, as the scan left it, for a number a redaction brought
    within 40 characters of its card word (or that a card mark, which holds the word, did): what the card pass after
    the scan always found, chunk by chunk. Each number found is put, as a span of the chunk's own text, on that chunk
    and on every other chunk of its run of windows holding a part of it (_spread), and those chunks are redacted
    again, one rule id CARD_RULE more for each span added. One pass: a number near only a mark this pass makes is no
    card (redact_docs' last card pass doesn't read a mark's words either). Changes more, out and redone in place
    (scan_and_redact's)."""
    for idxs, ex in zip(runs, exempts):
        line = _exempt_line(ex)
        members_of = {}
        for run, h in _cut_runs(texts, idxs):
            members = _windows_of(texts, run, h)[1]
            for i in run:
                members_of[i] = members
        new = {}
        for i in idxs:
            red = out[keys[i]][0]
            if red is None or red == texts[i]:           # stored as written: the scan's card rule read just that
                continue
            hits = _card_hits(red, line)
            if not hits:
                continue
            try:
                _red, places, _rules = _apply_placed(texts[i], own[i][0], more.get(i) or None)
            except _Unmappable:
                continue
            spans = [_unmark(places, s, e) + (CARD_RULE,) for s, e in hits]
            new.setdefault(i, []).extend(spans)
            if i in members_of:
                for j, more_j in _spread(members_of[i], {i: spans}).items():
                    new.setdefault(j, []).extend(more_j)
        for i, spans in new.items():
            k = keys[i]
            if out[k][0] is None:
                continue
            more.setdefault(i, []).extend(spans)
            fs = own[i][0]
            try:
                out[k] = _apply_more(texts[i], fs, more[i])
            except _Unmappable:
                out[k] = (None, len(fs), [f["rule"] for f in fs])
                continue
            if i not in redone:
                redone.append(i)


_REDACTION_MARK = re.compile(r"\[redacted: [^\]\n]*\]")


def _cards_in_stored(text, exempt=()):
    """(text, n): redact_cards over a chunk's stored text with the words inside its redaction marks not read (each
    mark written over, at its length, for the check alone), so a number near only a mark's "card" stays as it is."""
    if not text:
        return text, 0
    blind = _REDACTION_MARK.sub(lambda m: "[" + "." * (len(m.group(0)) - 2) + "]", text)
    hits = _card_hits(blind, _exempt_line(exempt))
    for s, e in reversed(hits):
        text = text[:s] + "[redacted: %s]" % CARD_RULE + text[e:]
    return text, len(hits)

# ------------------------------------------------------------------ URLs

def _cred_param(name):
    n = urllib.parse.unquote(name).strip().lower()
    return (n in R.URL_PARAM_EXACT or any(p in n for p in R.URL_PARAM_PARTS)
            or n.startswith(R.URL_PARAM_PREFIXES))


_URL_VALUE = re.compile(r"[%s]{4,}" % R.URL_VALUE_CHARS)


def _redact_params(qs):
    """(qs with each credential's value replaced by [redacted], changed?). A parameter is a piece between & and ;.
    A credential named right after a ? or # inside a piece (a second ? in the query, a second # in the fragment, or
    a link inside a value) is the value of the parameter before it to a parser, and where the chunk rule
    (ls-url-credential) starts a match: when its value is one that rule takes (four characters or more of
    redact_rules.URL_VALUE_CHARS), it is redacted from there to the piece's end."""
    pieces = re.split(r"([&;])", qs)
    changed = False
    for i in range(0, len(pieces), 2):
        name, eq, value = pieces[i].partition("=")
        if eq and value and value != "[redacted]" and _cred_param(name):
            pieces[i] = name + "=[redacted]"
            changed = True
            continue
        for m in re.finditer(r"[?#]", pieces[i]):
            q = m.start()
            name, eq, value = pieces[i][q + 1:].partition("=")
            if eq and _URL_VALUE.match(value) and _cred_param(name):
                pieces[i] = pieces[i][:q + 1] + name + "=[redacted]"
                changed = True
                break
    return "".join(pieces), changed


def redact_url(url):
    """(url with credential-like values replaced by [redacted], had_credentials). Query and fragment values
    named like a credential (redact_rules' URL_PARAM_* lists: token, key, sig, signature, auth, code,
    password, secret, session, access_token, X-Amz-* …), one named after a ? or # inside a parameter too, with a
    value the chunk rule takes (_redact_params), and any user:password@ part. The URL keeps its
    shape, so the same URL always gives the same key. A URL that already carries a [redacted marker (from
    here or from the gitleaks pass over links) reports had_credentials=True too: such a link is never
    fetched."""
    if not url:
        return url, False
    had = "[redacted" in url
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return url, had
    netloc = parts.netloc
    userinfo, at, host = netloc.rpartition("@")
    if at and userinfo:
        had = True                                       # any user[:password]@ part: never fetched
        # no brackets here: Python 3.11+ urlsplit reads [..] in the netloc as an IPv6 host and raises
        netloc = "redacted@" + host
    query, cq = _redact_params(parts.query)
    frag, cf = _redact_params(parts.fragment) if "=" in parts.fragment else (parts.fragment, False)
    path, cp = parts.path, False
    if ";" in path:                                      # path parameters: /item;jsessionid=…
        head, _, params = path.partition(";")
        params, cp = _redact_params(params)
        path = head + ";" + params
    if netloc == parts.netloc and not cq and not cf and not cp:
        return url, had
    out = "%s://%s%s" % (parts.scheme, netloc, path) if parts.scheme else netloc + path
    if parts.query or "?" in url.split("#", 1)[0]:
        out += "?" + query
    if parts.fragment or url.endswith("#"):
        out += "#" + frag
    return out, True

# ------------------------------------------------------------------ the meta item

def _esc(s):
    """s on one line: a backslash doubled, a line break written as \\n, a carriage return as \\r (both as \\r\\n), and
    a space after each such escape, so a rule that wants a word boundary or a blank before a key still sees one
    after a line break (the escape's letter would hide it). _unesc reads it back."""
    return (s.replace("\\", "\\\\").replace("\r\n", "\\r\\n ").replace("\r", "\\r ")
            .replace("\n", "\\n "))


def _unesc(s):
    """_esc read back: each escape, and the space after a line break's (when a redaction didn't take it)."""
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s) and s[i + 1] in "\\nr":
            out.append({"\\": "\\", "n": "\n", "r": "\r"}[s[i + 1]])
            i += 2
            if s[i - 1] in "nr" and s[i:i + 1] == " ":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _path(doc):
    """What a finding refuses the document for: its path, and that of a file in an archive goes on inside."""
    return members.shown(doc.doc_id, doc.path or "")


def _meta_lines(doc):
    """[(kind, key, line)]: path first (a finding there refuses the document), then the title, every string
    value in extra, every link and every session-file path, then every name in its places, once. extra may carry
    only the keys its reader's spec lists (extra_keys); a source no installed reader serves is refused."""
    from hayfind import sources
    keys = sources.extra_keys(doc.source)
    if keys is None:
        raise ValueError("unknown source %r" % doc.source)
    unknown = sorted(set(doc.extra) - set(keys))
    if unknown:
        raise ValueError("%s extra carries keys outside its reader's extra_keys: %s" % (doc.source, unknown))
    lines = [("path", None, "path: " + _esc(_path(doc))), ("title", None, "title: " + _esc(doc.title or ""))]
    for k in keys:
        v = doc.extra.get(k)
        if isinstance(v, str):
            lines.append(("extra", k, "extra.%s: %s" % (k, _esc(v))))
    for j, l in enumerate(doc.links):
        lines.append(("link", j, "link: " + _esc(l.url_norm)))
    for j, f in enumerate(doc.files):
        lines.append(("file", j, "file: " + _esc(f.path)))
    for name in dict.fromkeys(places.names(ch.place for ch in doc.chunks)):
        lines.append(("place", name, "place: " + _esc(name)))
    return lines


def meta_item(doc):
    """The document's non-chunk text as tagged lines, newlines inside a value escaped as \\n."""
    return "".join(line + "\n" for _, _, line in _meta_lines(doc))


def _spec(source):
    """The installed reader's spec for `source`, else None."""
    from hayfind import sources
    return sources.spec(source)


def _short(doc):
    """What a withheld document's title shows after its label: its file name when its reader's withheld_title
    is "path", a page's host, else its doc id's tail (cut to 8 characters when longer than 12)."""
    tail = doc.doc_id.split(":", 1)[-1]
    spec = _spec(doc.source)
    if doc.path and spec is not None and spec.withheld_title == "path":
        return os.path.basename(_path(doc))[:60]
    if doc.source == "page" and doc.path:
        return (urllib.parse.urlsplit(doc.path).hostname or tail)[:60]
    return tail[:8] if len(tail) > 12 else tail


def _renamed(doc, to):
    """doc with the names in its places as `to` ({name: name}) has them. One that isn't in it, or is empty there, goes,
    and the place's numbers stay."""
    def renamed(ch):
        if ch.place is None or not ch.place.name or to.get(ch.place.name) == ch.place.name:
            return ch
        return dataclasses.replace(ch, place=places.named_as(ch.place, to.get(ch.place.name)))
    return dataclasses.replace(doc, chunks=[renamed(ch) for ch in doc.chunks])


def _withheld(doc):
    return dataclasses.replace(
        _renamed(doc, {}), title="%s %s" % (_label(doc.source), _short(doc)),
        extra={k: v for k, v in doc.extra.items() if not isinstance(v, str)}, links=[], files=[])


def _known_cards(text, digits):
    """(text, n): each number in text of a card's shape (_CARD) whose digits are among `digits` (numbers the card
    rule found in the document's chunks) becomes [redacted: card-number]."""
    if not text or not digits:
        return text, 0
    hits = [m.span(1) for m in _CARD.finditer(text) if re.sub(r"[ -]", "", m.group(1)) in digits]
    for s, e in reversed(hits):
        text = text[:s] + "[redacted: %s]" % CARD_RULE + text[e:]
    return text, len(hits)


def _meta_cards(text, digits):
    """(text, n): the card rule over one meta value alone (redact_cards), then the numbers its chunks showed to be
    cards (_known_cards)."""
    text, n = redact_cards(text)
    text, m = _known_cards(text, digits)
    return text, n + m


def _apply_meta(doc, redacted, digits=()):
    """(doc or None, withheld?). digits: the numbers the card rule found in the document's chunks (_Found.digits);
    the card rule runs over the title, every extra string, link and session-file path alone, and a number of digits
    is redacted in them too. A card number in the path (also the document's id) refuses it."""
    if redacted is None:
        return None, False                               # can't tell where the secret was: it may be the path
    if doc.path and (_card_hits(_path(doc), None) or _known_cards(_path(doc), digits)[1]):
        return None, False                               # a card number in the path: refuse it, as any finding there
    lines = _meta_lines(doc)
    new = redacted.split("\n")
    if new and new[-1] == "":
        new.pop()
    own = [line for line in lines if line[0] != "place"]
    if len(new) != len(lines) and new[:len(own)] == [text for _, _, text in own]:
        doc, lines, new = _renamed(doc, {}), own, new[:len(own)]     # a span crossed the places' names alone
    if len(new) != len(lines):                           # a span crossed lines
        if not new or new[0] != lines[0][2]:
            return None, False
        return _withheld(doc), True
    title, extra = doc.title, dict(doc.extra)
    links, files = list(doc.links), list(doc.files)
    names = {key: key for kind, key, _ in lines if kind == "place"}
    for (kind, key, orig), got in zip(lines, new):
        if got == orig:
            continue
        tag = orig.split(": ", 1)[0] + ": "
        if kind == "path":
            return None, False                           # the path is also the id: refuse the document
        if kind == "place":
            names[key] = _unesc(got[len(tag):]) if got.startswith(tag) else None
            continue
        if not got.startswith(tag):                      # the label itself was redacted: a span we can't place
            return _withheld(doc), True
        value = _unesc(got[len(tag):])
        if kind == "title":
            title = value
        elif kind == "extra":
            extra[key] = value
        elif kind == "link":
            links[key] = dataclasses.replace(links[key], url_norm=value)
        elif kind == "file":
            files[key] = dataclasses.replace(files[key], path=value)
    title, _ = _meta_cards(title, digits)
    for k, v in list(extra.items()):
        if isinstance(v, str):
            extra[k], _ = _meta_cards(v, digits)
    for j, link in enumerate(links):
        url, n = _meta_cards(link.url_norm, digits)
        if n:
            links[j] = dataclasses.replace(link, url_norm=url)
    for j, f in enumerate(files):
        path, n = _meta_cards(f.path, digits)
        if n:
            files[j] = dataclasses.replace(f, path=path)
    if names:
        doc = _renamed(doc, {k: _meta_cards(v or "", digits)[0] for k, v in names.items()})
    return dataclasses.replace(doc, title=title, extra=extra, links=links, files=files), False


def apply_meta(doc, redacted, n):
    """Writes the redacted meta values back into a copy of doc. None = refuse the document: the finding was
    in its path, or couldn't be placed. When a span crossed lines (or covered a label), the title becomes
    `<Source> <short id>` and extra strings, links and session-file paths are dropped."""
    return _apply_meta(doc, redacted)[0]

# ------------------------------------------------------------------ a whole batch

def _label(source):
    """How the source names itself in a withheld title or chunk line: its reader's label, else its name."""
    from hayfind import sources
    return sources.label(source)


def withheld_line(doc):
    return "%s · %s [chunk withheld: secret scan]" % (_label(doc.source), doc.doc_id)


def _doc_card_digits(docs, exempts):
    """[set of digits] for each of docs: every number the card rule finds in its chunks, read as the scan reads them
    (each chunk, the text its windows were cut from, its sections joined; _card_findings), with its reader's exempt
    keys. _apply_meta redacts them in the document's title, extra strings, links and session-file paths too.
    redact_docs reads them here only when its scan gave none (_Found.digits; a stand-in scan)."""
    texts, runs = [], []
    for d in docs:
        runs.append(list(range(len(texts), len(texts) + len(d.chunks))))
        texts += [_clean(ch.text) for ch in d.chunks]
    digits = [set() for _d in docs]
    _card_findings(texts, runs, exempts, digits,
                   [{p: [_clean(g) for g in gs] for p, gs in _gap_map(d).items()} for d in docs])
    return digits


_Gap = collections.namedtuple("_Gap", "text")
# In a run scan_and_redact gets: text a document's reader read and put in no chunk (Doc.gaps), where it comes.


def _gap_map(doc):
    """{position among the document's chunks: [text]} for its gaps (Doc.gaps: (seq, text), seq the chunk's it comes
    before; past the last chunk, after it), in order; an entry that isn't an int and a text is left out."""
    out, n = {}, len(doc.chunks)
    for g in getattr(doc, "gaps", None) or ():
        try:
            seq, text = g
        except (TypeError, ValueError):
            continue
        if isinstance(seq, int) and not isinstance(seq, bool) and isinstance(text, str) and text:
            out.setdefault(min(max(seq, 0), n), []).append(text)
    return out


def _doc_run(di, doc):
    """[item key or _Gap]: redact_docs' keys of one document's chunks (c<di>.<ci>) in order, each of its gaps
    (_gap_map) before the chunk at its position, and those past the last chunk after it."""
    at, run = _gap_map(doc), []
    for ci in range(len(doc.chunks)):
        run += [_Gap(t) for t in at.get(ci, ())]
        run.append("c%d.%d" % (di, ci))
    return run + [_Gap(t) for t in at.get(len(doc.chunks), ())]


FOUND_TEXT_MIN = 8
# The shortest finding text redact_docs looks for in the rest of its document (_known_texts): a shorter one could be
# an ordinary word there.


def _known_texts(found, heading=()):
    """(pattern, {text: rule ids}) for one document's finding texts (_Found.found: {text: [rule ids]}) of
    FOUND_TEXT_MIN characters or more, the longest first, or None when it has none. A NEAR_RULES rule's text has the
    shape of ordinary words (four short ones, or one long one), so it counts only where it is among `heading`: the
    texts found in the heading a header line repeats (_Found.heads)."""
    by = {}
    for t, rules in (found or {}).items():
        rules = [r for r in rules if r not in NEAR_RULES or t in heading]
        if rules and len(t.strip()) >= FOUND_TEXT_MIN:
            by[t] = rules
    if not by:
        return None
    return re.compile("|".join(re.escape(t) for t in sorted(by, key=len, reverse=True))), by


def _redact_known(text, known, keep=()):
    """(text, n, rule ids): each of a document's finding texts (_known_texts) where it stands in text becomes
    [redacted: <its rule ids>], n the number of them, their rule ids one each; one that lies wholly inside a copy of
    one of `keep` (the document's path and title) in text stays as it is there."""
    if not text or known is None:
        return text, 0, []
    pattern, by = known
    kept = [(i, i + len(k)) for k in keep if k for i in _positions_of(text, k)]
    got = []

    def mark(m):
        if any(a <= m.start() and m.end() <= z for a, z in kept):
            return m.group(0)
        got.append(by[m.group(0)])
        return "[redacted: %s]" % "+".join(by[m.group(0)])
    text = pattern.sub(mark, text)
    return text, len(got), [r for rules in got for r in rules]


def _positions_of(text, part):
    """Where part starts in text, overlapping copies included."""
    out, i = [], text.find(part)
    while i >= 0:
        out.append(i)
        i = text.find(part, i + 1)
    return out


def _header_line(text):
    """A chunk's first line, its header line."""
    i = text.find("\n")
    return text if i < 0 else text[:i]


def _heading_known(doc, di, found, heads):
    """{header line: _known_texts}: for one document (redact_docs' di-th), the header line of each chunk a section
    starts with whose heading holds a NEAR_RULES finding's text (heads: _Found.heads' {text: {item keys}}), and the
    finding texts (found: _Found.found's) redacted in every header line that is the same, that one's included."""
    if not heads:
        return {}
    lines = {"c%d.%d" % (di, ci): _header_line(ch.text) for ci, ch in enumerate(doc.chunks)}
    under = {}
    for text, keys in heads.items():
        for k in keys:
            if k in lines:
                under.setdefault(lines[k], set()).add(text)
    return {line: _known_texts(found, texts) for line, texts in under.items()}


def _meta_known(doc, known, keep=()):
    """(doc, n, rule ids): a document's finding texts (_known_texts, none of a NEAR_RULES rule) redacted in its extra
    strings, links, session-file paths and the names in its places, except inside a copy of `keep` (its path and
    title as the reader gave them; _redact_known). The title is left as it is: a finding's text in it, as in the path, may
    be ordinary words there (an app password's shape is four short words or one long one), and the meta scan has read
    it with the rules that apply to it alone."""
    if known is None:
        return doc, 0, []
    n, rules = 0, []

    def red(text):
        out, k, r = _redact_known(text, known, keep)
        rules.extend(r)
        return out, k
    extra = dict(doc.extra)
    for key, v in doc.extra.items():
        if isinstance(v, str):
            extra[key], k = red(v)
            n += k
    links, files = list(doc.links), list(doc.files)
    for j, link in enumerate(links):
        url, k = red(link.url_norm)
        if k:
            links[j] = dataclasses.replace(link, url_norm=url)
            n += k
    for j, f in enumerate(files):
        path, k = red(f.path)
        if k:
            files[j] = dataclasses.replace(f, path=path)
            n += k
    names = {}
    for name in dict.fromkeys(places.names(ch.place for ch in doc.chunks)):
        names[name], k = red(name)
        n += k
    if not n:
        return doc, 0, []
    return dataclasses.replace(_renamed(doc, names), extra=extra, links=links, files=files), n, rules


def redact_docs(docs, staging_dir):
    """The secret-scan pass for one batch of Docs: their chunks and meta items through gitleaks, cards over chunk
    text, withheld lines, withheld meta, refused paths. Returns (docs to store, counters): refused documents
    are left out; each kept chunk carries its own count in ChunkIn.redactions. The counters use the
    STAT_KEYS names redactions, chunks_withheld, meta_withheld and refused_secret_path, plus
    "redactions.<RuleID>" per rule. Raises SecretScanError (store nothing) if gitleaks can't run.

    A meta item of FRAGMENT_MIN_BYTES or more has its path line scanned alone as well, where the scan slices big
    items: when no slicing is safe for the meta item (it comes back withheld, rule UNSLICEABLE) and that line
    comes back clean, the document is kept with its meta withheld, as when a finding in it can't be placed; a
    finding in the path, or a path line the scan didn't read, still refuses it.

    Each document's chunks go to the scan as one run, in order, with its reader's card-exempt keys: a secret its
    reader's windows cut, a card number among them, is redacted in every chunk that holds a part of it, and so is what
    one chunk's view of a window's edge finds (scan_and_redact, "windows cut from one text"); a rule's words in one
    section and its match in the next, or in a heading its reader put in no chunk (Doc.gaps), are read together
    (_doc_seams, in a window around each join); and a number a redaction brought within 40
    characters of its card word is redacted in every chunk holding a part of it (_cards_after). The card rule runs
    once more over each kept chunk's redacted text alone, the words inside its marks not read (_cards_in_stored),
    which finds nothing after those. The numbers the card rule
    found in a document's chunks are redacted in its title, extra strings, links, session-file paths and each kept
    chunk's first line (its header) as well, and the rule reads each of the first four alone; one in its path refuses it
    (_apply_meta). The text of every other finding the scan kept in a document's chunks, or in the windows of its sections read joined (a heading in no chunk included),
    of FOUND_TEXT_MIN characters or more, is redacted where it stands in its extra strings, links, session-file paths
    and each kept chunk's first line (its header) too, except inside a copy of its path or title there (_meta_known,
    _redact_known); a NEAR_RULES finding's, which has the shape of ordinary words, only in the header lines of the
    chunks under a heading it was found in (_heading_known). Such a text never changes the title or refuses the
    document. The names in the chunks' places go the same way as its extra strings, and a name its own chunk's text no
    longer says goes from all its chunks (places.still_named). Every Doc returned has empty gaps."""
    unsliceable = globals().get("UNSLICEABLE")          # the slicing's rule id; None on a tree that doesn't slice
    stats = collections.Counter()
    specs = [_spec(d.source) for d in docs]
    exempts = [spec.card_exempt_keys if spec is not None else () for spec in specs]
    items = []
    for di, d in enumerate(docs):
        for ci, ch in enumerate(d.chunks):
            items.append(("c%d.%d" % (di, ci), ch.text))
        meta = meta_item(d)
        items.append(("m%d" % di, meta))
        if unsliceable and len(meta.encode("utf-8")) >= FRAGMENT_MIN_BYTES:   # should no slicing be safe for it
            items.append(("p%d" % di, _meta_lines(d)[0][2] + "\n"))           # its path line alone
    res = scan_and_redact(items, staging_dir, runs=[_doc_run(di, d) for di, d in enumerate(docs)], cards=exempts)
    found = getattr(res, "found", None) or [{} for _d in docs]   # a stand-in scan may give none
    heads = getattr(res, "heads", None)
    if not heads or len(heads) != len(docs):
        heads = [{} for _d in docs]
    digits = getattr(res, "digits", None)               # the scan's card numbers, read again only when it gave none
    if digits is None or len(digits) != len(docs):
        digits = _doc_card_digits(docs, exempts)
    kept = []
    for di, d in enumerate(docs):
        exempt = exempts[di]
        known = _known_texts(found[di])
        red, mn, mrules = res["m%d" % di]
        nd, withheld = _apply_meta(d, red, digits[di])
        if nd is None and unsliceable and unsliceable in mrules \
                and res.get("p%d" % di, (None, 1, []))[1:] == (0, []):
            nd, withheld = _withheld(d), True            # the path is clean: keep the document, its meta withheld
        if nd is not None and d.path and (_card_hits(_path(d), None) or _known_cards(_path(d), digits[di])[1]):
            nd = None                                    # a card number in its path, also its id
        if nd is None:
            stats["refused_secret_path"] += 1
            continue
        if withheld:
            stats["meta_withheld"] += 1
        keep = tuple(x for x in (_path(d), d.title) if x)  # a finding's text is never looked for in these
        nd, fn, frules = _meta_known(nd, known, keep)
        under, line = _heading_known(d, di, found[di], heads[di]), _exempt_line(exempt)
        stats["redactions"] += mn + fn
        for r in mrules + frules:
            stats["redactions." + r] += 1
        chunks = []
        for ci, ch in enumerate(nd.chunks):              # the text is d's still, the names in the places are done
            t, n, rules = res["c%d.%d" % (di, ci)]
            if t is None:
                t = withheld_line(d)
                stats["chunks_withheld"] += 1
            else:                                        # the card rule ran in the scan, after it too (_cards_after);
                t, nc = _cards_in_stored(t, exempt)      # once more here, on this chunk alone, should one be left
                head = t.find("\n") + 1 or len(t)        # its header: a heading or path a finding text may be in
                h, nh = t[:head], 0                      # and a card number the chunks around it show to be one
                if not (line and line.match(h)):
                    h, nh = _known_cards(h, digits[di])
                nc += nh
                h, nk, kr = _redact_known(h, under.get(_header_line(ch.text), known) if under else known, keep)
                t = h + t[head:]
                n += nc + nk
                rules = rules + [CARD_RULE] * nc + kr
            stats["redactions"] += n
            for r in rules:
                stats["redactions." + r] += 1
            place = places.still_named(ch.place, ch.text, t)
            chunks.append(dataclasses.replace(ch, text=t, redactions=n, place=place))
        gone = places.dropped([ch.place for ch in nd.chunks], [ch.place for ch in chunks])
        if gone:
            chunks = [dataclasses.replace(ch, place=places.without(ch.place, gone)) for ch in chunks]
        kept.append(dataclasses.replace(nd, chunks=chunks, gaps=[]))   # gaps are read, never handed on
    return kept, stats
