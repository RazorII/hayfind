"""cuts.py: where a text that is longer than a limit ends, so that no part of a key or a password stays in front of it.

The secret scan (redact.py) finds a key by its whole shape: the first half of one says nothing. So whatever is
shortened before the scan is shortened here.

  text(s, most)     `s` in at most `most` characters
  ended(s)          `s` when it was cut at its end already and nobody knows what came next

A cut in the middle of an ordinary word stays there. One in a longer run of ASCII characters without a blank, in a number
in groups or in groups of four letters goes back to where that starts, and one behind a key's BEGIN line whose END didn't
come goes back to that line. One a few characters behind a number as long as a card's goes back to that number: the word
that says it is a card's may come after the cut. Only ASCII counts: a writing without blanks between words is cut as it
stands.

stdlib only, and nothing of hayfind: the readers' own process uses it too. Runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import re

WORD = 10                           # a shorter word is cut where the limit is: no rule takes so short a key
LONG, FAR = 4_000, 100_000          # a run without a blank over LONG is data with quotes in it, over FAR no key: _start
NEAR = 20_000                       # characters before the cut a BEGIN line, or a quote in such a run, is looked for in
_BLANK = re.compile(r"[^!-~]")
_QUOTE = re.compile("[\"'`,;<>(){}\\[\\]|]")
_GROUPS = re.compile(r"(?<![0-9])[0-9](?:[ -]?[0-9]){12,}|(?<![a-z])[a-z]{4}(?: [a-z]{4}){3}(?![a-z])")
_CARD = re.compile(r"(?<![0-9])[0-9](?:[ -]?[0-9]){14,15}(?![ -]?[0-9])")
_NEAR_CARD = 40                     # so many characters from a card's number its word may stand (redact.redact_cards)
_REACH = 64                         # characters on each side of the cut in which _GROUPS are looked for
_BEGIN, _END = "-----BEGIN", re.compile("-----END[A-Z0-9 ]{0,40}-----")


def _start(s, at):
    """Where the run of ASCII characters without a blank that s[at - 1] stands in starts. In one over LONG characters,
    behind its last quote, comma or bracket before `at`; in one over FAR without any, `at`."""
    size, low, start = 256, max(0, at - FAR), None
    while True:                                          # from the back, in growing steps: most words are short
        a = max(low, at - size)
        last = -1
        for m in _BLANK.finditer(s, a, at):
            last = m.end()
        if last >= 0 or a == low:
            start = last if last >= 0 else 0 if low == 0 else None
            break
        size *= 4
    if start is not None and at - start <= LONG:
        return start
    quote = None
    for m in _QUOTE.finditer(s, max(start or 0, at - NEAR), at):
        quote = m.end()
    return quote if quote is not None else at if start is None else start


def _back(s, at, known, since=0):
    """The place at or before `at` where s can end. `known`: what stands behind `at` in s is what came next."""
    for m in _GROUPS.finditer(s, max(0, at - _REACH), min(len(s), at + _REACH)):
        if m.start() < at < m.end():
            at = m.start()
            break
    m = next((m for m in _CARD.finditer(s, max(0, at - _NEAR_CARD - 31), at) if m.end() > at - _NEAR_CARD), None)
    if m:
        at = m.start()
    if at and at > since and "!" <= s[at - 1] <= "~" and (not known or "!" <= s[at:at + 1] <= "~"):
        a = max(since, _start(s, at))
        end = _BLANK.search(s, at, at + WORD) if known else None
        if not known or (end.start() if end else min(len(s), at + WORD)) - a >= WORD:
            at = a
    begin = s.rfind(_BEGIN, max(0, at - NEAR), at + len(_BEGIN) - 1)
    if 0 <= begin < at and not _END.search(s, begin, at):
        at = begin
    return at


def text(s, most):
    """`s` in at most `most` characters, all of it when it fits."""
    return s if len(s) <= most else s[:_back(s, max(0, most), True)]


def ended(s, since=0):
    """`s` without the last word: it was cut there, and what came next is gone. since: where that word starts at the
    earliest, in a page behind its last tag."""
    at = _back(s, len(s), False, since)
    m = re.search(r"(?<![0-9A-Za-z])(?:[a-z]{4} |[0-9]{1,6}[ -]){1,19}\Z", s[max(0, at - 128):at])
    return s[:at - len(m.group(0))] if m else s[:at]
