"""_rule_regexes.py: the secret scanners' rules, read as data: the configs inside the programs, how long a match of a
rule can get, and invented examples for a rule, made when a test runs.

Neither config is in this repo: gitleaks' is read from the gitleaks on this Mac, Betterleaks' is what it prints.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import warnings

try:                                                         # Python 3.11 and later
    from re import _constants as RC, _parser as RP
except ImportError:                                          # 3.9
    import sre_constants as RC
    import sre_parse as RP

from hayfind import redact as X
from hayfind import scanner as S

HEADER = b"# This file has been auto-generated. Do not edit manually."
# POSIX's classes, as Python writes them.
POSIX = {"alnum": "A-Za-z0-9", "alpha": "A-Za-z", "digit": "0-9", "lower": "a-z", "upper": "A-Z", "xdigit": "0-9A-Fa-f",
         "word": "A-Za-z0-9_", "space": " \\t\\n\\r\\f\\v", "punct": "!-/:-@\\[-`{-~"}


# ------------------------------------------------------------------ the two configs

_BLANK = re.compile(r"(?:[ \t\r\n]+|#[^\n]*)*")
_HEAD = re.compile(r"(\[\[?)([\w.]+)\]\]?")
_KEY = re.compile(r"([\w-]+)[ \t]*=[ \t]*")
_PLAIN = re.compile(r"[\w.+-]+")


def _value(t, i):
    """(the TOML value at t[i], where it ends): a string, a list, a table in
    braces, a number or a bool: all these configs hold."""
    i = _BLANK.match(t, i).end()
    for q in ("\'\'\'", '"""', "'", '"'):
        if t.startswith(q, i):
            j = i + len(q)
            while not t.startswith(q, j):
                j += 2 if q[0] == '"' and t[j] == "\\" else 1
            while len(q) == 3 and t.startswith(q, j + 1):            # a quote right before the closing three is text
                j += 1
            s = t[i + len(q):j]
            if len(q) == 3 and s.startswith("\n"):
                s = s[1:]
            return (json.loads('"%s"' % s.replace("\n", "\\n")) if q[0] == '"' else s), j + len(q)
    if t[i] == "[":
        out, i = [], _BLANK.match(t, i + 1).end()
        while t[i] != "]":
            v, i = _value(t, i)
            out.append(v)
            i = _BLANK.match(t, i).end()
            if t[i] == ",":
                i = _BLANK.match(t, i + 1).end()
        return out, i + 1
    if t[i] == "{":
        out, i = {}, _BLANK.match(t, i + 1).end()
        while t[i] != "}":
            m = _KEY.match(t, i)
            out[m.group(1)], i = _value(t, m.end())
            i = _BLANK.match(t, i).end()
            if t[i] == ",":
                i = _BLANK.match(t, i + 1).end()
        return out, i + 1
    m = _PLAIN.match(t, i)
    return {"true": True, "false": False}.get(m.group(), None if m.group()[0].isalpha() else m.group()), m.end()


def read_config(t):
    """The config t (TOML, as far as these two use it) as dicts and lists."""
    root = cur = {}
    i = _BLANK.match(t, 0).end()
    while i < len(t):
        m = _HEAD.match(t, i)
        if m:
            cur, names = root, m.group(2).split(".")
            for name in names[:-1]:
                cur = cur[name][-1] if isinstance(cur.get(name), list) else cur.setdefault(name, {})
            if m.group(1) == "[[":
                cur.setdefault(names[-1], []).append({})
                cur = cur[names[-1]][-1]
            else:
                cur = cur.setdefault(names[-1], {})
            i = m.end()
        else:
            m = _KEY.match(t, i)
            cur[m.group(1)], i = _value(t, m.end())
        i = _BLANK.match(t, i).end()
    return root


def gitleaks_rules(path):
    """The rules of the config inside the gitleaks at `path`, or None when it holds none this can read."""
    with open(path, "rb") as f:
        data = f.read()
    i = data.find(HEADER)
    if i < 0:
        return None
    j = i
    while j < len(data) and (32 <= data[j] < 127 or data[j] in (9, 10, 13)):
        j += 1
    text = data[i:j].decode("ascii")
    return read_config(text[:text.rindex("\n")])["rules"]


def betterleaks_rules(path, work):
    """The rules of the config inside the Betterleaks at `path`, printed by it behind the wall; `work` a folder of the
    test's."""
    cmd = S._walled([path, "config", "show", "toml"])
    r = subprocess.run(cmd, capture_output=True, timeout=60, env=S._bare(os.environ, work), check=True)
    return read_config(r.stdout.decode("utf-8"))["rules"]


# ------------------------------------------------------------------ how long a match can get

def py(rx):
    """Go RE2 to Python for parsing only: POSIX classes spelt out, \\z as \\Z, and Go's (?i), which holds to the
    end of its group, as a scoped (?i:...)."""
    r = re.sub(r"\[:(\w+):\]", lambda m: POSIX[m.group(1)], rx).replace("\\z", "\\Z")
    while "(?i)" in r:
        p = r.index("(?i)")
        depth, i, in_cls = 0, p + 4, False
        while i < len(r):
            c = r[i]
            if c == "\\":
                i += 2
                continue
            if in_cls:
                in_cls = c != "]"
            elif c == "[":
                in_cls = True
                if r[i + 1:i + 2] == "]":
                    i += 1
                elif r[i + 1:i + 3] == "^]":
                    i += 2
            elif c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    break
                depth -= 1
            i += 1
        r = r[:p] + "(?i:" + r[p + 4:i] + ")" + r[i:]
    return r


def parse(rx):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        p = RP.parse(py(rx))
    return p, bool(p.state.flags & re.I) if hasattr(p, "state") else bool(p.pattern.flags & re.I)


INF = float("inf")
REPEATS = tuple(getattr(RC, n) for n in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT") if hasattr(RC, n))
FOLD_BYTES = {"k": 3, "s": 2}                                # Go's (?i): k with U+212A, s with U+017F


def char_bytes(c, ci):
    if c < 128:
        return FOLD_BYTES.get(chr(c).lower(), 1) if ci else 1
    return 4


def class_bytes(items, ci):
    if any(op is RC.NEGATE for op, _ in items):
        return 4
    w = 1
    for op, av in items:
        if op is RC.LITERAL:
            w = max(w, char_bytes(av, ci))
        elif op is RC.RANGE:
            if av[1] >= 128:
                return 4
            w = max([w] + [char_bytes(c, ci) for c in range(av[0], av[1] + 1)])
        elif op is RC.CATEGORY:
            if av in (RC.CATEGORY_NOT_DIGIT, RC.CATEGORY_NOT_SPACE, RC.CATEGORY_NOT_WORD):
                return 4
            if av is RC.CATEGORY_WORD and ci:
                w = max(w, 3)
    return w


def sub_ci(av, ci):
    _g, add, dele, _p = av
    return (ci or bool(add & re.I)) and not bool(dele & re.I)


def width(seq, ci, unbounded_as=INF):
    """The most UTF-8 bytes a match of seq can take, counting every repeat without a bound as unbounded_as."""
    total = 0
    for op, av in seq:
        if op is RC.LITERAL:
            total += char_bytes(av, ci)
        elif op in (RC.NOT_LITERAL, RC.ANY):
            total += 4
        elif op is RC.IN:
            total += class_bytes(av, ci)
        elif op is RC.SUBPATTERN:
            total += width(av[-1], sub_ci(av, ci), unbounded_as)
        elif op is RC.BRANCH:
            total += max(width(b, ci, unbounded_as) for b in av[1])
        elif op in REPEATS:
            lo, hi, sub = av
            w = width(sub, ci, unbounded_as)
            total += (unbounded_as if w else 0) if hi == RC.MAXREPEAT else hi * w
        elif op in (RC.AT, RC.ASSERT, RC.ASSERT_NOT):
            pass
        else:
            raise ValueError("unhandled %s" % op)
    return total


def within_run(seq, ci):
    """Can every character a match of seq takes only be one of RUN_CHARS (Go's case folds of a letter included)?"""
    run = set(X.RUN_CHARS)
    for op, av in seq:
        if op is RC.LITERAL:
            if chr(av) not in run:
                return False
        elif op is RC.IN:
            for o, a in av:
                if o is RC.LITERAL and chr(a) in run:
                    continue
                if o is RC.RANGE and all(chr(c) in run for c in range(a[0], a[1] + 1)):
                    continue
                if o is RC.CATEGORY and a in (RC.CATEGORY_DIGIT, RC.CATEGORY_WORD):
                    continue
                return False
        elif op is RC.SUBPATTERN:
            if not within_run(av[-1], sub_ci(av, ci)):
                return False
        elif op is RC.BRANCH:
            if not all(within_run(b, ci) for b in av[1]):
                return False
        elif op in REPEATS:
            if not within_run(av[2], ci):
                return False
        elif op in (RC.AT,):
            continue
        else:
            return False
    return True


def unbounded(seq, ci):
    """How many repeats without a bound a path through seq can pass (branches: the most along one)."""
    n = 0
    for op, av in seq:
        if op is RC.SUBPATTERN:
            n += unbounded(av[-1], sub_ci(av, ci))
        elif op is RC.BRANCH:
            n += max(unbounded(b, ci) for b in av[1])
        elif op in REPEATS:
            n += (1 if av[1] == RC.MAXREPEAT else 0) + unbounded(av[2], ci)
    return n


def one_run(seq, ci):
    """Do all of a path's repeats without a bound fall in one run of RUN_CHARS? True when a path passes at most one,
    else when the stretch of seq from the first item holding one to the last is within_run (looking inside the one
    item that holds them all)."""
    if unbounded(seq, ci) <= 1:
        return True
    items = list(seq)
    holds = [k for k, (op, av) in enumerate(items) if unbounded([(op, av)], ci)]
    if len(holds) == 1:
        op, av = items[holds[0]]
        if op is RC.SUBPATTERN:
            return one_run(av[-1], sub_ci(av, ci))
        if op is RC.BRANCH:
            return all(one_run(b, ci) for b in av[1])
        return within_run([(op, av)], ci)
    return within_run(items[holds[0]:holds[-1] + 1], ci)


def runs_are_key_characters(seq, ci):
    """Does every repeat of seq without a bound take characters of RUN_CHARS only?"""
    for op, av in seq:
        if op is RC.SUBPATTERN:
            ok = runs_are_key_characters(av[-1], sub_ci(av, ci))
        elif op is RC.BRANCH:
            ok = all(runs_are_key_characters(b, ci) for b in av[1])
        elif op in REPEATS:
            ok = runs_are_key_characters(av[2], ci) and (av[1] != RC.MAXREPEAT or within_run(av[2], ci))
        else:
            ok = True
        if not ok:
            return False
    return True


def keyword_in_match(seq, kws):
    """Does every match of seq hold one of kws, shown by a run of single characters it must take?"""
    cur = ""
    for op, av in list(seq) + [(None, None)]:
        ch = None
        if op is RC.LITERAL:
            ch = chr(av).lower()
        elif op is RC.IN:
            lits = set(chr(a).lower() for o, a in av if o is RC.LITERAL)
            if len(lits) == 1 and all(o is RC.LITERAL for o, _ in av):
                ch = lits.pop()
        if ch is not None:
            cur += ch
            continue
        if any(k in cur for k in kws):
            return True
        cur = ""
        if op is RC.SUBPATTERN and keyword_in_match(av[-1], kws):
            return True
        if op is RC.BRANCH and all(keyword_in_match(b, kws) for b in av[1]):
            return True
        if op in REPEATS and av[0] >= 1 and keyword_in_match(av[2], kws):
            return True
    return False


# ------------------------------------------------------------------ invented examples

_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"        # no l or L: no "null", "false" or "example"
_DIGITS = "0123456789"
_OF_CATEGORY = {RC.CATEGORY_DIGIT: _DIGITS, RC.CATEGORY_WORD: _LETTERS + _DIGITS, RC.CATEGORY_SPACE: " ",
                RC.CATEGORY_NOT_SPACE: _LETTERS + _DIGITS, RC.CATEGORY_NOT_WORD: " ",
                RC.CATEGORY_NOT_DIGIT: _LETTERS}


def _one_of(items):
    """The characters to choose from for a class: letters and digits where it takes enough of them."""
    got, no = [], False
    for op, av in items:
        if op is RC.NEGATE:
            no = True
        elif op is RC.LITERAL:
            got.append(chr(av))
        elif op is RC.RANGE:
            got += [chr(c) for c in range(av[0], min(av[1], 126) + 1)]
        elif op is RC.CATEGORY:
            got += _OF_CATEGORY[av]
    if no:
        return [c for c in _LETTERS + _DIGITS if c not in got] or ["-"]
    plain = [c for c in got if c.isalnum() and c not in "lL"]
    return plain if len(plain) > 9 else got


def example(rx, group, rng):
    """(a text the regex rx, in Go's syntax, matches, the part its group `group` takes; the whole for 0), made from rx
    with rng. The text may miss a word boundary rx asks for."""
    held = []

    def make(seq):
        out = []
        for op, av in seq:
            if op is RC.LITERAL:
                out.append(chr(av))
            elif op is RC.NOT_LITERAL:
                out.append("x" if av != 120 else "y")
            elif op is RC.ANY:
                out.append(rng.choice(_LETTERS + _DIGITS))
            elif op is RC.IN:
                out.append(rng.choice(_one_of(av)))
            elif op is RC.BRANCH:
                out.append(make(rng.choice(av[1])))
            elif op is RC.SUBPATTERN:
                s = make(av[-1])
                if av[0] == group:
                    held.append(s)
                out.append(s)
            elif op in REPEATS:
                lo, hi, sub = av
                n = lo if hi == lo else rng.randint(lo, lo + 3 if hi == RC.MAXREPEAT else min(hi, lo + 3))
                out += [make(sub) for _ in range(n)]
        return "".join(out)
    text = make(parse(rx)[0])
    return text, held[-1] if group and held else text
