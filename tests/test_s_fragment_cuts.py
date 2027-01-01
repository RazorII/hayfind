"""test_s_fragment_cuts.py: an item of FRAGMENT_MIN_BYTES or more is scanned as overlapping slices, so a secret
across one of the cuts gitleaks 8.30.1 reads a big file in is redacted like any other.

    scripts/run-tests.sh test_s_fragment_cuts

gitleaks 8.30.1 reads a file in fragments (the first ending at least 100,000 bytes in, 125,000 when no blank line
ends it sooner, each later one 28,672 bytes when none does) and never reports a secret across a cut. scan_and_redact
therefore stages an item of FRAGMENT_MIN_BYTES or more as slices, each under that size with its prefix lines and
canary tail, overlapping by more than twice the longest stretch any rule needs to see whole in that item, and maps
each finding back to the item once.

TestSlices checks the slicing itself, without gitleaks: the slices cover the item, overlap as asked, never cut a
character, start at a line start or after a space when one is near, and stay under the fragment size; the window
bound reads runs and anchors, its helpers answer as the plain ones did, in time that grows with the item; findings of
one rule from two slices become one, and a cut finding is covered only by what redacting the rest removes.
TestStagedSlicesAreReadWhole proves, with gitleaks, that a file of a staged slice's size is read in one fragment.
TestSecretsAcrossCuts: a fake key across byte 125,000 and across 153,672 of a 200 KB item of short lines comes back
redacted (and staged whole, the control, it doesn't); items under the size are staged byte for byte as before, in
both passes, even one redacting makes longer; a key inside an overlap, across a slice's start or across its end, is
counted once at its right offsets; a far keyword reaches every slice; a long match across a cut is redacted whole; a
key decoded from a percent-encoded line at a cut, and a private key in a base64 attachment across one, withhold their
item (no slice shows all of it), and a decoded key in an overlap is counted once; a slice whose canary is missing
withholds its item alone; the second pass rescans the slices; an item no overlap fits is withheld; another gitleaks
slices nothing; and a document's big meta item keeps its links, the one with a token redacted.
TestTheBoundsComeFromThePinnedConfig reads gitleaks' default rules from the binary the package runs and derives every
bound redact.py states, checks each bound against gitleaks' own findings on long matches, and shows a decoded finding
reported as its whole encoded segment, longer than the bound. The classes that run gitleaks skip without it, as the
other gitleaks tests do. The texts are invented and the keys random: never a real secret. Every key marker and the
Slack prefix are made at run time (pem_marker, slack_prefix), so no line of this file spells one out.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import random
import re
import base64
import secrets
import shlex
import shutil
import string
import subprocess
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-fc-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_fragment_cuts")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind import redact_rules as R      # noqa: E402

import _scanners as SC                     # noqa: E402

REAL = SC.GITLEAKS.path                    # the gitleaks on this Mac
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
# Random secrets leave out l and L, so none can hold "false" or "null", which gitleaks' global allowlist lets
# through: a test's key is then always reported.
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
MARK = "[redacted: github-pat]"
TAIL = 3 + 40                              # "\n#\n" and the canary _stage puts after every staged text
WORDS = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud",
         "harbor", "meadow", "copper", "violet", "thunder", "basket", "lantern", "pebble", "willow")


def fake_pat():
    return "ghp_" + "".join(secrets.choice(ALNUM) for _ in range(36))   # GitHub's token shape, random


def rnd(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


DASHES = "-" * 5                           # the dash run on each side of a PEM armour line


def pem_marker(edge, kind=""):
    """A private key's PEM armour line, edge "BEGIN" or "END" and kind its label's first word ("RSA", "OPENSSH"
    or none), as test_s_foundation's helper of that name gives it, but with the dash run made by repetition: no
    line of this file spells a key marker out."""
    return DASHES + edge + " " + (kind + " " if kind else "") + "PRIVATE KEY" + DASHES


def slack_prefix(kind):
    """A Slack token's prefix, kind "b" for a bot token, made at run time like the PEM markers."""
    return "xox" + kind + "-"


def digits_value(n):
    """n characters of 0-9, + and /: twelve symbols, so generic-api-key's entropy bar (3.5) holds; starting with a
    digit, as its value must, and never six zeros in a row, a stopword of that rule."""
    out = ["7"]
    while len(out) < n:
        c = secrets.choice("0123456789+/")
        if not (c == "0" and out[-5:] == ["0"] * 5):
            out.append(c)
    return "".join(out)


def z_lines(size):
    """size characters of 999-character lines of z: the reviewer's 200 KB item."""
    return "\n".join(["z" * 999] * (size // 1000 + 1))[:size]


def word_lines(size, seed=7):
    rng = random.Random(seed)
    out, n = [], 0
    while n < size:
        line = " ".join(rng.choice(WORDS) for _ in range(rng.randint(3, 30)))
        out.append(line)
        n += len(line) + 1
    return "\n".join(out)[:size]


def put(text, at, s):
    """text with s written over it from character `at` (same length)."""
    return text[:at] + s + text[at + len(s):]


def words(n):
    """n characters of "garden garden ...": a line with no escape in it."""
    return ("garden " * (n // 7 + 1))[:n]


def percent_pat():
    """A fake key that exists only after percent decoding: its g written as %67."""
    return "%67" + fake_pat()[1:]


def mkdtemp(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


def nbytes(t, a, e):
    return len(t[a:e].encode("utf-8"))


def after(t, ch, i):
    """The index just past the first `ch` at or after i, or i when there is none."""
    j = t.find(ch, i)
    return i if j < 0 else j + 1


def plain_curl_bound(t):
    """_curl_bound as it was first written, one search per curl word: the answers the linear one must give."""
    best = 0
    for m in X._CURL.finditer(t):
        p = e = m.start()
        for _ in range(12):
            j = t.find("\n", e)
            if j < 0:
                e = len(t)
                break
            e = j + 1
        end = e if X._CURL_HEADER.search(t, p, e) else 0
        if X._CURL_USER.search(t, p, e):
            x = max(e, after(t, '"', e), after(t, "'", e))
            j = t.find("\n", x + 1)
            y = max(after(t, '"', x + 2), after(t, "'", x + 2), len(t) if j < 0 else j)
            end = max(end, min(len(t), y + 1))
        if end:
            best = max(best, nbytes(t, p, end))
    return best


def plain_otpauth_bound(t):
    return max((nbytes(t, m.start(), X._OTPAUTH_RUN.match(t, m.start()).end()) for m in X._OTPAUTH.finditer(t)),
               default=0)


def plain_jwt_base64_bound(t):
    return max((X._JWT_B64_RUN.match(t, m.start()).end() - m.start() for m in X._JWT_B64.finditer(t)), default=0)


def plain_pem_bound(t):
    if not X._PEM_ANY.search(t):
        return 0
    best = 0
    begin = re.compile(X._rule_regex("ls-private-key-begin"))
    for m in X._PEM_BEGIN.finditer(t):
        for rx in (X._PRIVATE_KEY, begin):
            got = rx.match(t, m.start())
            if got:
                best = max(best, nbytes(t, m.start(), got.end()))
    for m in X._LS_END_MARK.finditer(t):
        s = m.start()
        while s > 0 and t[s - 1] in X._PEM_TAIL:
            s -= 1
        best = max(best, nbytes(t, s, m.end()))
    return best


def whole_file_findings(test, text, rule=None):
    """gitleaks' findings in text staged whole, one file with the canary tail, as scan_and_redact staged every item
    before slicing: [(start byte, end byte, rule)]."""
    work = tempfile.mkdtemp(prefix="scan-fc-", dir=str(test.staging))
    canary = "lscanary" + os.urandom(16).hex()
    try:
        X._stage(os.path.join(work, "i"), [(0, text)], canary)
        found = X._run_scanner(work, os.path.join(work, "i"), canary)
    finally:
        shutil.rmtree(work)
    own, _seen = X._own_findings(text, found.get(0, []))
    b = text.encode("utf-8")
    out = []
    for f in own:
        (s, e, _r), = X._spans(b, [f])
        if rule is None or f["rule"] == rule:
            out.append((s, e, f["rule"]))
    return out


class Staging(object):
    def setUp(self):
        self.staging = mkdtemp("hf-fc-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


class TestSlices(unittest.TestCase):
    """The slicing and the window bound, without gitleaks."""

    def check_slices(self, text, overlap):
        b = text.encode("utf-8")
        got = X._slices(b, overlap)
        self.assertEqual(got[0][0], 0)
        self.assertEqual(got[-1][1], len(b))
        for (a, e) in got:
            self.assertLessEqual(e - a, X.SLICE_BYTES)
            for p in (a, e):
                self.assertTrue(p == len(b) or (b[p] & 0xC0) != 0x80, "a slice cuts a UTF-8 character at %d" % p)
        for (a0, e0), (a1, e1) in zip(got, got[1:]):
            self.assertGreater(a1, a0)
            self.assertGreaterEqual(e0 - a1, overlap, "slices overlap by less than asked")
            hi = e0 - overlap
            lo = max(a0 + 1, hi - X.SLICE_CUT_SEARCH)
            if b.rfind(b"\n", lo - 1, hi) >= 0:
                self.assertEqual(b[a1 - 1:a1], b"\n", "a line start was near, but the slice starts elsewhere")
            elif max(b.rfind(b" ", lo - 1, hi), b.rfind(b"\t", lo - 1, hi)) >= 0:
                self.assertIn(b[a1 - 1:a1], (b" ", b"\t"))
        return got

    def test_the_slices_cover_the_item_overlap_and_never_cut_a_character(self):
        multi = "".join(chr(c) for c in (0xF6, 0x2192, 0x1D400, 0x3042))
        texts = {"z-lines": z_lines(200000), "words": word_lines(450000), "one-line": "word " * 60000,
                 "no-space": "#" * 230000, "multibyte": (multi * 3 + " ") * 9000,
                 "multibyte-no-space": multi * 40000, "short-lines": "ab\n" * 70000}
        for name, text in sorted(texts.items()):
            for overlap in (X.SLICE_OVERLAP_MIN, 20001, X.SLICE_BYTES // 2):
                with self.subTest(text=name, overlap=overlap):
                    got = self.check_slices(text, overlap)
                    self.assertGreaterEqual(len(got), 2)

    def test_a_staged_slice_stays_under_the_fragment_size(self):
        every = " ".join(X._far_keywords())
        prefix = X._slice_prefix(every.upper())
        self.assertEqual(prefix, "".join(k + "\n" for k in X._far_keywords()) + "#\n")
        self.assertLessEqual(len(prefix.encode("utf-8")), X.SLICE_PREFIX_MAX)
        self.assertLess(X.SLICE_PREFIX_MAX + X.SLICE_BYTES + TAIL, X.FRAGMENT_MIN_BYTES)
        self.assertEqual(X._slice_prefix("nothing far here"), "#\n")
        dotted_i = "a" + chr(0x130) + "rtable"                 # Go lower-cases it to "airtable"; Python adds a dot
        self.assertEqual(X._slice_prefix(dotted_i), "airtable\n#\n")

    def test_an_item_under_the_size_is_staged_whole_and_one_at_it_is_sliced(self):
        self.assertIsNone(X._slice_plan("y" * (X.FRAGMENT_MIN_BYTES - 1)))
        self.assertIsNone(X._slice_plan(z_lines(X.FRAGMENT_MIN_BYTES - 1)))
        two = chr(0xE9)                                        # two UTF-8 bytes
        self.assertIsNone(X._slice_plan(two * ((X.FRAGMENT_MIN_BYTES - 1) // 2)))
        plan = X._slice_plan(z_lines(X.FRAGMENT_MIN_BYTES))
        self.assertIsInstance(plan, list)
        self.assertEqual(len(plan), 2)
        for a, e, staged, pre in plan:
            self.assertEqual(staged, "#\n" + z_lines(X.FRAGMENT_MIN_BYTES)[a:e])
            self.assertEqual(pre, 2)
        with self.assertRaises(X.SecretScanError):
            X._slice_plan(z_lines(X.MAX_ITEM_BYTES + 1))

    def test_a_finding_read_on_its_own_lines_is_where_spans_puts_it(self):
        """_finding_span reads one finding on the lines it covers only; on 3,000 random findings over texts with
        multibyte characters, short and long lines, valid positions and impossible ones, clipped or not, it gives
        exactly what _spans gives for that finding alone, or refuses it as _spans does (where _spans fails with an
        IndexError, on a position past an empty last line, it refuses it as unmappable)."""
        rng = random.Random(13)
        alphabet = "ab cd\n" + "".join(chr(c) for c in (0xF6, 0x2192, 0x1D400, 0x3042))
        for case in range(3000):
            text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 60)))
            b = text.encode("utf-8")
            n = text.count("\n") + 1
            sl = rng.randint(0, n + 1)
            el = rng.randint(sl, n + 1) if rng.random() < 0.9 else rng.randint(0, n + 1)
            f = {"rule": "r", "sl": sl, "sc": rng.randint(0, 30), "el": el, "ec": rng.randint(0, 30)}
            if rng.random() < 0.2:
                f.update(el=n, ec=1, clip=True)
            with self.subTest(case=case):
                try:
                    want = tuple(X._spans(b, [f])[0][:2])
                except (X._Unmappable, IndexError) as e:    # _spans' own answer to a position past the text
                    want = type(e).__name__
                try:
                    got = X._finding_span(b, X._line_starts(b), f)
                except (X._Unmappable, IndexError) as e:
                    got = type(e).__name__
                if want == "IndexError":                        # past an empty last line _spans fails; this refuses
                    self.assertIn(got, ("IndexError", "_Unmappable"), (text, f))
                else:
                    self.assertEqual(got, want, (text, f))

    def test_the_window_bound_reads_runs_and_anchors(self):
        base = z_lines(150000)
        w0 = X._window_bound(base)
        self.assertEqual(w0, max(3 * X.LONGEST_BOUNDED_MATCH, X.ONE_LINE_REST + 999))
        run = put(base, 5000, "A" * 30000)                     # one run of RUN_CHARS 30,999 long, z included
        self.assertEqual(X._window_bound(run), X.ONE_LINE_REST + 30999)
        kelvin = put(base, 5000, chr(0x212A) * 4999)           # read as three run letters each: its UTF-8 length
        self.assertEqual(X._window_bound(kelvin), X.ONE_LINE_REST + 3 * 4999)
        far_quote = put(base, 50000, "curl https://example.com -u 'alice:p")
        far_quote = put(far_quote, 120000, "'")
        self.assertGreater(X._window_bound(far_quote), 70000)
        pem = pem_marker("BEGIN") + "\n" + "\n".join(rnd(64) for _ in range(300)) + "\n" + pem_marker("END")
        self.assertGreaterEqual(X._window_bound(base + "\n" + pem), len(pem))
        self.assertIs(X._slice_plan(run), X.UNSLICEABLE)
        self.assertIsInstance(X._slice_plan(put(base, 5000, "A" * 20000)), list)

    def test_the_bound_helpers_answer_as_the_plain_ones(self):
        """The curl, otpauth, base64-JWT and PEM helpers read each text once; on 4,000 random texts of their
        anchors, flags, quotes, line breaks and multibyte characters they give what the plain ones (a search per
        anchor) gave."""
        rng = random.Random(29)
        multi = "".join(chr(c) for c in (0xE9, 0x2192, 0x1D400))
        pieces = ["curl ", "curl", " -H", " --header ", " -u ", " --user ", '"', "'", "\n", "\r\n", "otpauth://",
                  "OTPAUTH://", "ZXlK", "/", "abc ", "x", "=", multi, " ", "\\n", pem_marker("BEGIN", "RSA"),
                  pem_marker("BEGIN"), pem_marker("END"), "X: ", "Proc-Type: 4,ENCRYPTED",
                  "MIIEowIBAAKCAQEA", rnd(40, ALNUM + "+/"), "KEY" + DASHES, "\t", "_", "(", "<"]
        pairs = ((X._curl_bound, plain_curl_bound), (X._otpauth_bound, plain_otpauth_bound),
                 (X._jwt_base64_bound, plain_jwt_base64_bound), (X._pem_bound, plain_pem_bound))
        for case in range(4000):
            t = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 120)))
            for new, old in pairs:
                self.assertEqual(new(t), old(t), (new.__name__, t))

    def test_the_bound_takes_time_that_grows_with_the_item(self):
        """A megabyte on one line of `curl x `, of `curl -u `, of `otpauth://`, of `/ZXlK`, and of BEGIN markers
        in header lines: _slice_plan reads each in under two seconds (a search per anchor took minutes to hours)."""
        for unit in ("curl x ", "curl -u ", "otpauth://", "/ZXlK", "X: " + pem_marker("BEGIN", "RSA") + "\n"):
            with self.subTest(unit=unit.strip()):
                text = (unit * (1000000 // len(unit) + 1))[:1000000]
                start = time.monotonic()
                X._slice_plan(text)
                self.assertLess(time.monotonic() - start, 2.0)

    def test_one_rules_findings_from_two_slices_are_one(self):
        got = X._once([(10, 50, "r", 0), (30, 80, "r", 1), (30, 80, "q", 1), (100, 140, "r", 0), (120, 130, "r", 0),
                       (200, 240, "r", 1), (200, 240, "r", 2)])
        self.assertEqual(got, [(10, 80, "r"), (30, 80, "q"), (100, 140, "r"), (120, 130, "r"), (200, 240, "r")])

    def test_a_cut_finding_is_covered_only_by_what_redacting_removes(self):
        spans = [(10, 50, "a"), (50, 90, "b"), (200, 300, "c")]
        cuts = [(20, 85, "x"), (40, 95, "y"), (210, 300, "z"), (150, 160, "w"), (0, 10, "v")]
        self.assertEqual(X._uncovered(spans, cuts), [(40, 95, "y"), (150, 160, "w"), (0, 10, "v")])
        self.assertEqual(X._uncovered([], cuts[:1]), cuts[:1])


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestStagedSlicesAreReadWhole(Staging, unittest.TestCase):
    def test_a_file_of_a_staged_slices_size_is_one_fragment(self):
        """Dense invented 12-byte tokens one space apart, at two offsets so a cut anywhere would fall inside one,
        in a file of the largest staged slice and of FRAGMENT_MIN_BYTES: as one line, as 999-byte lines, and with
        a blank line every 5,000 bytes. A one-rule config, no decoding. Every token comes back."""
        work = mkdtemp("hf-fc-of-")
        self.addCleanup(shutil.rmtree, str(work), True)
        cfg = work / "c.toml"
        cfg.write_text("[[rules]]\nid = \"tok\"\ndescription = \"t\"\nregex = '''lstok[0-9]{7}'''\n"
                       "keywords = [\"lstok\"]\n", encoding="utf-8")
        (work / "ni").mkdir()
        largest = X.SLICE_PREFIX_MAX + X.SLICE_BYTES + TAIL
        for size in (largest, X.FRAGMENT_MIN_BYTES):
            for shape in ("one-line", "lines", "blank-lines"):
                for off in (0, 6):
                    with self.subTest(size=size, shape=shape, offset=off):
                        s = "x" * off
                        k = 0
                        while len(s) < size:
                            s += "lstok%07d " % k
                            k += 1
                        b = bytearray(s[:size].encode("ascii"))
                        if shape != "one-line":
                            for p in range(999, size, 1000):
                                b[p] = 10
                        if shape == "blank-lines":
                            for p in range(4999, size - 1, 5000):
                                b[p - 1] = b[p] = 10
                        d = work / ("d-%d-%s-%d" % (size, shape, off))
                        d.mkdir()
                        (d / "0.txt").write_bytes(bytes(b))
                        want = set(re.findall(rb"lstok[0-9]{7}", bytes(b)))
                        rep = work / "r.json"
                        subprocess.run([REAL, "dir", str(d), "--config", str(cfg), "--report-format", "json",
                                        "--report-path", str(rep), "--no-banner", "--exit-code", "0", "--log-level",
                                        "error", "--gitleaks-ignore-path", str(work / "ni"), "--max-decode-depth",
                                        "0"], check=True, env={"PATH": "/usr/bin:/bin", "HOME": str(work)},
                                       capture_output=True, timeout=300)
                        got = set(g["Secret"].encode("ascii") for g in (json.loads(rep.read_text()) or []))
                        self.assertGreater(len(want), 7000)
                        self.assertEqual(want - got, set(), "a token was cut: the file wasn't read whole")


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestSecretsAcrossCuts(Staging, unittest.TestCase):
    def across(self, cut):
        """The reviewer's item: 200 KB of 999-character lines of z, "my token <key>" written over it so the key
        runs from 20 bytes before `cut` to 20 after."""
        pat = fake_pat()
        t = put(z_lines(200000), cut - 20 - 9, "my token " + pat)
        self.assertEqual(t[cut - 20:cut + 20], pat)
        return pat, t

    def test_a_key_across_byte_125000_or_153672_is_redacted(self):
        items, pats = [], {}
        for cut in (125000, 153672):
            pat, t = self.across(cut)
            items.append((str(cut), t))
            pats[str(cut)] = pat
            self.assertEqual(whole_file_findings(self, t, "github-pat"), [],
                             "the control: staged whole, gitleaks misses a key across byte %d" % cut)
            self.assertIsInstance(X._slice_plan(t), list)
        out = X.scan_and_redact(items, self.staging)
        for k, t in items:
            self.assertEqual(out[k], (t.replace(pats[k], MARK), 1, ["github-pat"]), k)
        self.assert_nothing_staged()

    def capture(self):
        """A wrapper for X._run_scanner that keeps every staged folder's files (name -> bytes) and canary."""
        real = X._run_scanner
        calls = []

        def wrap(work, in_dir, *canary):
            files = {}
            for name in os.listdir(in_dir):
                with open(os.path.join(in_dir, name), "rb") as f:
                    files[name] = f.read()
            calls.append((os.path.basename(in_dir), files, canary[0] if canary else None))
            return real(work, in_dir, *canary)
        return wrap, calls

    def test_items_under_the_size_are_staged_and_read_as_before(self):
        pat = fake_pat()
        small = [("a", "my token is %s ok\n" % pat), ("b", "plain words\n"), ("c", ""),
                 ("edge", z_lines(X.FRAGMENT_MIN_BYTES - 1))]
        wrap, calls = self.capture()
        with mock.patch.object(X, "_run_scanner", wrap):
            alone = X.scan_and_redact(small, self.staging)
        self.assertEqual([c[0] for c in calls], ["chunks", "check"])
        files, canary = calls[0][1], calls[0][2]
        self.assertEqual(sorted(files), ["%d.txt" % i for i in range(len(small) + 1)])
        for i, (k, t) in enumerate(small):                      # byte for byte what _stage always wrote
            self.assertEqual(files["%d.txt" % i], t.encode("utf-8") + b"\n#\n" + canary.encode("ascii"), k)
        self.assertEqual(files["%d.txt" % len(small)], X._probe_text(canary).encode("utf-8"))
        self.assertEqual(sorted(calls[1][1]), ["0.txt"])        # only the item with a key is checked again
        self.assertEqual(alone["a"], ("my token is [redacted: github-pat] ok\n", 1, ["github-pat"]))
        for k, t in small[1:]:
            self.assertEqual(alone[k], (t, 0, []), k)
        big_pat, big = self.across(125000)
        calls[:] = []
        mixed_items = [small[0], ("big", big)] + small[1:]
        with mock.patch.object(X, "_run_scanner", wrap):
            mixed = X.scan_and_redact(mixed_items, self.staging)
        self.assertEqual({k: mixed[k] for k, _ in small}, alone)
        self.assertEqual(mixed["big"], (big.replace(big_pat, MARK), 1, ["github-pat"]))
        files, canary = calls[0][1], calls[0][2]
        tail = b"\n#\n" + canary.encode("ascii")
        plan = X._slice_plan(big)
        n = len(mixed_items)                                    # each item at its own index, the probe at n, slices on
        want = {"%d.txt" % i: t.encode("utf-8") + tail for i, (k, t) in enumerate(mixed_items) if k != "big"}
        want["%d.txt" % n] = X._probe_text(canary).encode("utf-8")
        want.update(("%d.txt" % (n + 1 + j), p[2].encode("utf-8") + tail) for j, p in enumerate(plan))
        self.assertEqual(files, want)
        self.assertTrue(all(len(want["%d.txt" % (n + 1 + j)]) < X.FRAGMENT_MIN_BYTES for j in range(len(plan))))
        check = calls[1][1]                                     # the check pass: "a" again as 0.txt, the slices on
        self.assertEqual(check["0.txt"], alone["a"][0].encode("utf-8") + tail)
        self.assertEqual(sorted(check), sorted(["0.txt"] + ["%d.txt" % (n + j) for j in range(len(check) - 1)]))
        # An item just under the size that redacting makes longer, with a 30,000-character run in it: the check pass
        # stages it whole again, as it always did (sliced, no overlap would fit and it would be withheld).
        group = " ".join(rnd(4, "abcdefghijkmnopqrsuvwxyz") for _ in range(4))   # no l or t: no "null", "true"
        grows = ("the app password is below\n" + group + "\n" + "z" * 30000 + "\n"
                 + ("w" * 99 + "\n") * 700)[:X.FRAGMENT_MIN_BYTES - 10]
        red = grows.replace(group, "[redacted: ls-google-app-password]")
        self.assertGreaterEqual(len(red.encode("utf-8")), X.FRAGMENT_MIN_BYTES)
        self.assertIs(X._slice_plan(red), X.UNSLICEABLE)
        calls[:] = []
        with mock.patch.object(X, "_run_scanner", wrap):
            got = X.scan_and_redact([("grows", grows)], self.staging)
        self.assertEqual(got["grows"], (red, 1, ["ls-google-app-password"]))
        tail = b"\n#\n" + calls[0][2].encode("ascii")
        self.assertEqual(calls[0][1], {"0.txt": grows.encode("utf-8") + tail,
                                       "1.txt": X._probe_text(calls[0][2]).encode("utf-8")})
        self.assertEqual(calls[1][1], {"0.txt": red.encode("utf-8") + tail})
        self.assert_nothing_staged()

    def overlap_item(self):
        """A 260 KB item of word lines with a stretch of "#" (no line start or space) around where the second slice
        must start, so it starts exactly there, inside whatever is written over the stretch."""
        base = word_lines(260000)
        plan = X._slice_plan(base)
        overlap = max(X.SLICE_OVERLAP_MIN, 2 * X._window_bound(base) + 2)
        hi = plan[0][1] - overlap
        base = put(base, hi - X.SLICE_CUT_SEARCH - 500, "#" * (X.SLICE_CUT_SEARCH + 1000))
        plan = X._slice_plan(base)
        self.assertEqual(plan[1][0], hi, "the second slice starts inside the stretch")
        return base, plan

    def test_a_key_in_an_overlap_or_across_a_slices_edge_is_counted_once(self):
        """Three keys in one item: one across the second slice's start, one wholly inside the overlap of the first
        two slices (so both slices report it), one across the first slice's end; and a signature in a URL across the
        second slice's end, whose cut-off part the second slice reports as well (ls-url-credential takes four
        characters or more). Each comes back once, at its own offsets."""
        base, plan = self.overlap_item()
        a1, e0, e1 = plan[1][0], plan[0][1], plan[1][1]
        pats = [fake_pat() for _ in range(3)]
        t = put(base, a1 - 20, pats[0])
        t = put(t, a1 + 300, " " + pats[1] + " ")
        t = put(t, e0 - 20, " " + pats[2] + " ")
        sig = "https://example.com/cb?sig=" + rnd(60)
        t = put(t, e1 + 30 - len(sig), " " + sig + " ")
        got = X._slice_plan(t)
        self.assertEqual((got[1][0], got[0][1], got[1][1]), (a1, e0, e1), "writing the keys moved no cut")
        self.assertLess(got[1][0], a1 + 300)
        self.assertLess(a1 + 341, got[0][1])
        self.assertEqual(len(whole_file_findings(self, t[e1 - 200:e1], "ls-url-credential")), 1,
                         "the signature as the second slice holds it is still a finding")
        out = X.scan_and_redact([("t", t)], self.staging)
        want = t.replace(sig[len("https://example.com/cb"):], "[redacted: ls-url-credential]")
        for p in pats:
            want = want.replace(p, MARK)
        self.assertEqual(out["t"], (want, 4, ["github-pat"] * 3 + ["ls-url-credential"]))
        self.assert_nothing_staged()

    def test_many_keys_in_a_megabyte_each_once(self):
        t = word_lines(1000000, seed=11)
        rng = random.Random(5)
        pats = []
        starts = sorted(rng.sample(range(0, len(t) - 60, 997), 120))
        for at in starts:
            p = fake_pat()
            t = put(t, at, " " + p + " ")
            pats.append(p)
        self.assertEqual(len(set(pats)), 120)
        out = X.scan_and_redact([("big", t)], self.staging)
        want = t
        for p in pats:
            want = want.replace(p, MARK)
        self.assertEqual(out["big"], (want, 120, ["github-pat"] * 120))
        self.assert_nothing_staged()

    def test_a_long_match_across_a_cut_is_redacted_whole(self):
        """A 20,000-character credential in a URL (ls-url-credential) and a 300-line private key, each written across
        the second slice's start: the overlap grows with them and each comes back redacted, none of it left."""
        value = rnd(20000)
        pem_lines = [rnd(64, ALNUM + "+/") for _ in range(300)]
        pem = pem_marker("BEGIN", "RSA") + "\n" + "\n".join(pem_lines) + "\n" + pem_marker("END", "RSA")
        for name, secret in (("value", "see https://example.com/cb?token=%s&x=1 ok" % value), ("pem", pem)):
            with self.subTest(secret=name):
                base = word_lines(300000, seed=3)
                plan = X._slice_plan(put(base, 0, "\n" + secret + "\n"))
                cut = plan[1][0]
                t = put(base, cut - len(secret) // 2, "\n" + secret + "\n")
                plan = X._slice_plan(t)
                self.assertIsInstance(plan, list)
                self.assertTrue(any(a < t.index(secret) + len(secret) and t.index(secret) < a and e > a
                                    for a, e, _s, _p in plan[1:]), "the secret runs across a slice's start")
                out = X.scan_and_redact([(name, t)], self.staging)[name]
                self.assertIsNotNone(out[0])
                at = t.index(secret)                             # the same stretch staged whole: the same findings
                whole = whole_file_findings(self, t[at - 5000:at + len(secret) + 5000])
                self.assertEqual(sorted(out[2]), sorted(r for _s, _e, r in whole))
                left = value if name == "value" else "".join(pem_lines)
                for i in range(0, len(left) - 16, 16):
                    self.assertNotIn(left[i:i + 16], out[0])
        self.assert_nothing_staged()

    def test_a_percent_decoded_key_at_a_cut_withholds_its_item(self):
        """gitleaks reports a key it finds only after percent decoding as the whole percent segment, a line's first
        %XX to its last. A: a 30,000-byte line starting the second slice with %20 holds the key 2,000 bytes past
        the first slice's end: the second slice's finding touches its start, and the first slice never held the
        key. B: the key sits 3,000 bytes before the second slice's start on a line whose last %20 ends exactly at
        the first slice's end: the first slice's finding touches its end, and the second slice holds only that
        %20. Neither finding is a cut-off copy the neighbour holds whole, so each item is withheld; each line
        staged alone comes back redacted."""
        base = word_lines(200000)
        plan = X._slice_plan(base)
        a1, e0 = plan[1][0], plan[0][1]
        pa = percent_pat()
        line_a = "%20 " + words(e0 + 2000 - a1 - 4) + pa + " " + words(30000 - (e0 + 2000 - a1) - len(pa) - 5) + " %20"
        t_a = put(base, a1, line_a + "\n")
        self.assertEqual(t_a.index(pa), e0 + 2000)
        pb = percent_pat()
        start = a1 - 20000
        line_b = "x " + words(20000 - 3000 - 2) + pb + " "
        line_b += words(e0 - start - len(line_b) - 3) + "%20"
        t_b = put(base, start - 1, "\n" + line_b + "\n")
        for name, t, p, line in (("A", t_a, pa, line_a), ("B", t_b, pb, line_b)):
            got = X._slice_plan(t)
            self.assertEqual(got[0][1], e0, name)
            if name == "A":
                self.assertEqual(got[1][0], a1, "the line starts the second slice")
            else:
                self.assertLessEqual(t.index(p) + len(p), got[1][0], "the second slice doesn't hold the key")
                self.assertEqual(t.index(line_b) + len(line_b), e0, "the line's last %20 ends the first slice")
            self.assertLess(len(line.encode("utf-8")) + TAIL, X.FRAGMENT_MIN_BYTES)
        out = X.scan_and_redact([("A", t_a), ("B", t_b), ("line A", line_a), ("line B", line_b)], self.staging)
        for name in ("A", "B"):
            self.assertEqual(out[name], (None, 1, ["github-pat", X.UNSLICEABLE]), name)
        for name, p in (("line A", pa), ("line B", pb)):
            red, n, rules = out[name]
            self.assertEqual((n, rules), (1, ["github-pat"]), name)
            self.assertNotIn(p, red, name)
        self.assert_nothing_staged()

    def test_a_private_key_in_a_base64_attachment_across_a_cut_withholds_its_item(self):
        """A private key carried as a mail attachment is: base64 in 76-character lines, 23 KB, the BEGIN and END
        markers only in the decoded text. Where the second slice holds the block whole, the key is found and
        redacted, no encoded line left; where the block starts in the first slice and ends past its end, no slice
        holds it, each reports a part at its cut, and the item is withheld."""
        pem = (pem_marker("BEGIN") + "\n" + "\n".join(rnd(64, ALNUM + "+/") for _ in range(260))
               + "\n" + pem_marker("END") + "\n")
        enc = base64.b64encode(pem.encode("ascii")).decode("ascii")
        block = "\n".join(enc[i:i + 76] for i in range(0, len(enc), 76))
        lines = [ln for ln in block.split("\n") if len(ln) == 76]
        self.assertGreater(len(lines), 150)
        base = word_lines(200000)
        e0 = X._slice_plan(base)[0][1]
        for back, whole in ((6000, True), (20000, False)):
            with self.subTest(starts_before_the_first_slices_end=back):
                x = e0 - back
                t = base[:x - 1] + "\n" + block + "\n" + base[x + len(block) + 1:]
                plan = X._slice_plan(t)
                self.assertEqual(plan[1][0] <= x, whole)
                self.assertGreater(x + len(block), plan[0][1])
                red, n, rules = X.scan_and_redact([("t", t)], self.staging)["t"]
                if whole:
                    self.assertIsNotNone(red)
                    self.assertIn("private-key", rules)
                    self.assertEqual([ln for ln in lines if ln in red], [])
                else:
                    self.assertIsNone(red)
                    self.assertEqual(rules[-1], X.UNSLICEABLE)
        red, n, rules = X.scan_and_redact([("c", "before\n" + block + "\nafter\n")], self.staging)["c"]
        self.assertIn("private-key", rules, "the control: the block alone, staged whole")
        self.assertEqual([ln for ln in lines if ln in red], [])
        self.assert_nothing_staged()

    def test_a_decoded_key_in_an_overlap_is_counted_once(self):
        """A 60,000-byte line with %20 at both ends holds a percent-encoded key in the overlap of the first two
        slices. Each slice reports it, as its own part of the percent segment, two different spans: one finding."""
        base = word_lines(200000, seed=3)
        plan = X._slice_plan(base)
        a1, e0 = plan[1][0], plan[0][1]
        p = percent_pat()
        start, mid = a1 - 30000, (a1 + e0) // 2
        line = "%20 " + words(mid - start - 4) + p + " " + words(60000 - (mid - start) - len(p) - 5) + " %20"
        t = put(base, start - 1, "\n" + line + "\n")
        plan = X._slice_plan(t)
        at = t.index(p)
        self.assertTrue(plan[1][0] < at and at + len(p) < plan[0][1], "the key is in the overlap")
        for j in (0, 1):
            self.assertEqual([r for _s, _e, r in whole_file_findings(self, plan[j][2])], ["github-pat"], j)
        red, n, rules = X.scan_and_redact([("t", t)], self.staging)["t"]
        self.assertEqual((n, rules), (1, ["github-pat"]))
        self.assertNotIn(p, red)
        self.assert_nothing_staged()

    def test_another_gitleaks_slices_nothing(self):
        """The bounds come from one version's config: a gitleaks that says it is another version, or won't
        say, slices nothing, and an item of the size or more is withheld; a small one is scanned as always."""
        work = mkdtemp("hf-fc-ver-")
        self.addCleanup(shutil.rmtree, str(work), True)
        pat, big = self.across(125000)
        small = fake_pat()
        for name, answer in (("another", "echo 8.31.0; exit 0"), ("silent", "exit 3")):
            with self.subTest(gitleaks=name):
                sh = work / ("gitleaks-" + name)
                sh.write_text('#!/bin/bash\nif [ "$1" = version ]; then %s; fi\nexec %s "$@"\n'
                              % (answer, shlex.quote(REAL)), encoding="utf-8")
                sh.chmod(0o700)
                with SC.use(X.scanner.Scanner("gitleaks", str(sh))):
                    out = X.scan_and_redact([("big", big), ("small", "my token is %s ok\n" % small)], self.staging)
                self.assertEqual(out["big"], (None, 0, [X.UNSLICEABLE]))
                self.assertEqual(out["small"], ("my token is %s ok\n" % MARK, 1, ["github-pat"]))
        self.assertEqual(X._scanner_version(), X.SCANNER.measured)
        self.assert_nothing_staged()

    def test_a_far_keyword_reaches_every_slice(self):
        """ls-google-app-password runs only on a fragment holding one of its keywords, and its match needn't hold
        one: the words "app password" on the first line of a 180 KB item reach the group 150,000 bytes on, as they
        do in an item staged whole."""
        group = " ".join(rnd(4, "abcdefghijkmnopqrsuvwxyz") for _ in range(4))   # no l or t: no "null", "true"
        body = put(z_lines(180000), 150000, "\n" + group + "\n")
        with_kw = put(body, 0, "the app password is below\n")
        out = X.scan_and_redact([("kw", with_kw), ("none", body)], self.staging)
        self.assertEqual(out["kw"], (with_kw.replace(group, "[redacted: ls-google-app-password]"), 1,
                                     ["ls-google-app-password"]))
        self.assertEqual(out["none"], (body, 0, []))
        small = "the app password is below\n" + z_lines(40000) + "\n" + group + "\n"
        self.assertEqual(X.scan_and_redact([("s", small)], self.staging)["s"][2], ["ls-google-app-password"])
        self.assert_nothing_staged()

    def test_an_item_no_overlap_fits_is_withheld(self):
        pat = fake_pat()
        blob = put(z_lines(200000), 30000, rnd(60000))
        out = X.scan_and_redact([("blob", blob), ("small", "my token is %s ok\n" % pat)], self.staging)
        self.assertEqual(out["blob"], (None, 0, [X.UNSLICEABLE]))
        self.assertEqual(out["small"], ("my token is [redacted: github-pat] ok\n", 1, ["github-pat"]))
        self.assert_nothing_staged()

    def test_a_slice_whose_canary_is_missing_withholds_its_item_alone(self):
        pat, big = self.across(153672)
        real = X._run_scanner

        def drop_first_slice_canary(work, in_dir, *canary):
            found = real(work, in_dir, *canary)                 # two items: 0.txt, 1.txt, the probe 2.txt, slices on
            found[3] = [f for f in found.get(3, []) if f["rule"] != X.CANARY_RULE]
            return found
        small = ("small", "plain words\n")
        with mock.patch.object(X, "_run_scanner", drop_first_slice_canary):
            out = X.scan_and_redact([("big", big), small], self.staging)
        self.assertEqual(out["big"][0], None)
        self.assertEqual(out["big"][2][-1], X.UNSCANNED)
        self.assertEqual(out["small"], ("plain words\n", 0, []))
        self.assert_nothing_staged()

    def test_the_second_pass_rescans_the_slices(self):
        """The check pass slices the redacted item again; a finding it reports inside any slice withholds it."""
        pat, big = self.across(125000)
        real = X._run_scanner
        calls = []

        def second_finds(work, in_dir, *canary):
            found = real(work, in_dir, *canary)
            calls.append(len(os.listdir(in_dir)))
            if len(calls) == 2:                                 # one item: its slices from 1.txt on
                found[1] = list(found.get(1, [])) + [{"rule": "fake", "sl": 40, "sc": 5, "el": 40, "ec": 20}]
            return found
        with mock.patch.object(X, "_run_scanner", second_finds):
            out = X.scan_and_redact([("big", big)], self.staging)
        self.assertEqual(out["big"], (None, 1, ["github-pat", "fake"]))
        self.assertGreaterEqual(calls[1], 2, "the check pass staged the redacted item as slices")
        self.assert_nothing_staged()

    def test_a_documents_big_meta_item_keeps_its_links(self):
        """A conversation with 3,000 links: its meta item is over 200 KB. The link whose line runs across the first
        slice's end carries a token; the document is kept, that link redacted, the others as they were."""
        plain = ALNUM.replace("B", "").replace("b", "")          # no address begins like a key of a kind the scan knows
        links = [C.Link("https://example.com/%s/%s" % (WORDS[i % len(WORDS)], rnd(30, plain)), "cited", None)
                 for i in range(3000)]
        doc = C.Doc(doc_id="convo:22222222-2222-4759-893f-13945942549b", source="convo", title="Links",
                    date="2026-10-01", date_last="2026-10-01", path="-p/22222222-2222-4759-893f-13945942549b.jsonl",
                    content_hash="h", source_key="k",
                    chunks=[C.ChunkIn(0, "Session: Links - 2026-10-01\nAlex: hi", None)], extra={"project": "-p"},
                    links=list(links))
        meta = X.meta_item(doc)
        plan = X._slice_plan(meta)
        self.assertIsInstance(plan, list)
        e0 = plan[0][1]
        idx = [i for i, l in enumerate(links) if meta.index("link: " + l.url_norm) < e0][-1]
        token = rnd(40)
        line = "link: https://example.com/cb?token=" + token
        doc.links[idx] = C.Link(line[len("link: "):], "cited", None)
        meta = X.meta_item(doc)
        start = meta.index(line)
        self.assertEqual(X._slice_plan(meta)[0][1], e0)
        self.assertTrue(start < e0 < start + len(line), "the token's link runs across the first slice's end")
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual([d.doc_id for d in kept], [doc.doc_id])
        got = [l.url_norm for l in kept[0].links]
        self.assertEqual(len(got), 3000)
        self.assertNotIn(token, got[idx])
        self.assertIn("[redacted", got[idx])
        self.assertEqual(got[:idx] + got[idx + 1:], [l.url_norm for l in links[:idx] + links[idx + 1:]])
        self.assertEqual(stats["meta_withheld"], 0)
        self.assert_nothing_staged()


# ------------------------------------------------------------------ the pinned config's bounds

try:                                                         # Python 3.11 and later
    from re import _constants as RC, _parser as RP
except ImportError:                                          # 3.9
    import sre_constants as RC
    import sre_parse as RP

HEADER = b"# This file has been auto-generated. Do not edit manually."
# The default rules whose keywords needn't be in their match, found by hand in 8.30.1's config (the rest of the
# rules the automatic check below can't settle hold a keyword in every match, checked by hand too).
FAR_DEFAULT = ("airtable-personnal-access-token", "facebook-access-token", "sidekiq-sensitive-url",
               "slack-config-access-token", "slack-webhook-url", "sourcegraph-access-token")
IN_MATCH_BY_HAND = ("authress-service-client-access-key", "aws-access-token", "facebook-page-access-token",
                    "flyio-access-token", "generic-api-key", "github-app-token", "harness-api-key",
                    "intra42-client-secret", "linkedin-client-id", "linkedin-client-secret", "lob-api-key",
                    "messagebird-api-token", "messagebird-client-id", "new-relic-user-api-id",
                    "nytimes-access-token", "privateai-api-token", "sidekiq-secret", "slack-legacy-token",
                    "slack-legacy-workspace-token", "slack-user-token", "stripe-access-token",
                    "ls-1password-secret-key", "ls-curl-user")
POSIX = {"alnum": "A-Za-z0-9", "alpha": "A-Za-z", "digit": "0-9", "lower": "a-z", "upper": "A-Z", "xdigit": "0-9A-Fa-f",
         "word": "A-Za-z0-9_", "space": " \\t\\n\\r\\f\\v", "punct": "!-/:-@\\[-`{-~"}


def default_rules():
    """[(id, regex or None, keywords, path or None)] of the default config embedded in the gitleaks the package
    runs, or None."""
    with open(REAL, "rb") as f:
        data = f.read()
    i = data.find(HEADER)
    if i < 0:
        return None
    j = i
    while j < len(data) and (32 <= data[j] < 127 or data[j] in (9, 10, 13)):
        j += 1
    text = data[i:j].decode("ascii")
    out = []
    for block in text.split("\n[[rules]]\n")[1:]:
        rid = re.search(r'^id = "([^"]+)"$', block, re.M).group(1)
        rx = re.search(r"^regex = '''(.*?)'''$", block, re.M)
        kw = re.search(r"^keywords = \[(.*?)\]", block, re.M | re.S)
        path = re.search(r"^path = '''(.*?)'''$", block, re.M)
        out.append((rid, rx.group(1) if rx else None, [k.lower() for k in re.findall(r'"([^"]*)"', kw.group(1))]
                    if kw else [], path.group(1) if path else None))
    return out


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


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestTheBoundsComeFromThePinnedConfig(Staging, unittest.TestCase):
    def setUp(self):
        super(TestTheBoundsComeFromThePinnedConfig, self).setUp()
        put = SC.use(SC.GITLEAKS)
        put.start()
        self.addCleanup(put.stop)
        rules = default_rules()
        if rules is None:
            self.skipTest("this gitleaks holds no default config this test can read")
        self.paths = {rid: path for rid, _rx, _kws, path in rules if path is not None}
        self.rules = [(rid, rx, kws, "default") for rid, rx, kws, _p in rules]
        self.rules += [(r["id"], r["regex"], [k.lower() for k in r.get("keywords") or []], "own") for r in R.RULES]
        self.rules.append((X.CANARY_RULE, "lscanary[0-9a-f]{32}", ["lscanary"], "own"))
        self.parsed = {rid: parse(rx) for rid, rx, _k, _o in self.rules if rx is not None and rid not in self.paths}

    def test_the_config_is_the_pinned_one(self):
        """The gitleaks on this Mac is the one the bounds come from, and the one the package names."""
        r = subprocess.run([REAL, "version"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "8.30.1")
        self.assertEqual(X.scanner.MEASURED["gitleaks"], "8.30.1")
        self.assertEqual(sum(1 for r in self.rules if r[3] == "default"), 222)
        self.assertEqual(len(self.rules), 233)
        self.assertEqual(len(self.parsed), 228)

    def test_the_rules_with_a_path_never_run_on_a_staged_file(self):
        """A rule with a path applies only to a file whose path matches it; every staged file is named N.txt."""
        self.assertEqual(sorted(self.paths), sorted(X.PATH_RULES))
        for rid, path in sorted(self.paths.items()):
            with self.subTest(rule=rid):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    rx = re.compile(py(path))
                for name in ("0.txt", "123.txt", "/tmp/scan-x/chunks/7.txt"):
                    self.assertIsNone(rx.search(name), name)
        texts = {"freemius": "$c = array('secret_key' => 'sk_%s');\n" % rnd(29),
                 "nuget": '<add key="ClearTextPassword" value="%s" />\n' % rnd(80),
                 "kubernetes": "kind: Secret\ndata:\n  password: %s\n" % rnd(60, ALNUM + "+/"),
                 "hashicorp": 'password = "%s"\n' % rnd(40)}
        for name, text in sorted(texts.items()):
            with self.subTest(text=name):
                self.assertEqual([f for f in whole_file_findings(self, text) if f[2] in X.PATH_RULES], [])
        self.assert_nothing_staged()

    def test_the_longest_bounded_match_and_the_unbounded_rules(self):
        widths = {rid: width(p, ci) for rid, (p, ci) in self.parsed.items()}
        bounded = {rid: w for rid, w in widths.items() if w != INF}
        self.assertEqual(len(bounded), 208)
        self.assertEqual((max(bounded, key=bounded.get), max(bounded.values())), ("grafana-api-key", 1213))
        self.assertLessEqual(1213, X.LONGEST_BOUNDED_MATCH)              # a rule of Betterleaks' own is longer
        self.assertEqual(sorted(rid for rid, w in widths.items() if w == INF),
                         sorted(X.ONE_LINE_RULES + X.MEASURED_RULES))

    def test_a_one_line_rules_unbounded_parts_are_one_run(self):
        for rid in X.ONE_LINE_RULES:
            with self.subTest(rule=rid):
                p, ci = self.parsed[rid]
                self.assertTrue(one_run(p, ci), "its repeats without a bound don't fall in one run of RUN_CHARS")

                def every_unbounded(seq, ci):
                    for op, av in seq:
                        if op is RC.SUBPATTERN:
                            yield from every_unbounded(av[-1], sub_ci(av, ci))
                        elif op is RC.BRANCH:
                            for b in av[1]:
                                yield from every_unbounded(b, ci)
                        elif op in REPEATS:
                            if av[1] == RC.MAXREPEAT:
                                yield av[2], ci
                            yield from every_unbounded(av[2], ci)
                parts = list(every_unbounded(p, ci))
                self.assertTrue(parts)
                for sub, c in parts:
                    self.assertTrue(within_run(sub, c), "a repeat without a bound takes a character not in RUN_CHARS")
                self.assertLessEqual(3 * width(p, ci, 0), X.ONE_LINE_REST)

    def test_the_decoded_segments_are_runs(self):
        """gitleaks 8.30.1 decodes four kinds of segment; their patterns, read from the binary. A base64 or hex
        segment, and the backslash-u form of a unicode one, is a run of RUN_CHARS, decoded whole, so a slice holding
        the run holds the segment. The other two aren't runs: a percent segment runs from a line's first %XX to its
        last, whatever lies between, and a finding in it is reported as that whole segment
        (test_a_decoded_finding_is_reported_as_its_whole_segment); the U+XXXX form takes a blank after each code
        point. What such a finding meets at a cut is _item_findings' to decide."""
        with open(REAL, "rb") as f:
            data = f.read()
        bs = chr(92)
        unicode_escape = "(?i)(?:" + bs * 2 + "{1,2}u[a-fA-F0-9]{4})+"
        unicode = "(?:(?:U" + bs + "+[a-fA-F0-9]{4}(?:" + bs + "s|$))+|" + unicode_escape + ")"
        for pattern in (r"[\w\/+-]{16,}={0,2}", "[0-9A-Fa-f]{32,}", "%[0-9A-Fa-f]{2}(?:.*%[0-9A-Fa-f]{2})?", unicode):
            with self.subTest(pattern=pattern):
                self.assertIn(pattern.encode("ascii"), data)
        for pattern in (r"[\w\/+-]{16,}={0,2}", "[0-9A-Fa-f]{32,}", unicode_escape):
            p, ci = parse(pattern)
            self.assertTrue(within_run(p, ci), pattern)
        for pattern in ("%[0-9A-Fa-f]{2}(?:.*%[0-9A-Fa-f]{2})?", unicode):
            p, ci = parse(pattern)
            self.assertFalse(within_run(p, ci), pattern)

    def test_the_far_keywords(self):
        decided = {rid for rid, rx, kws, _o in self.rules
                   if rid in self.parsed and kws and not keyword_in_match(self.parsed[rid][0], kws)}
        self.assertEqual(sorted(decided - set(IN_MATCH_BY_HAND)),
                         sorted(FAR_DEFAULT + tuple(X._FAR_OWN_RULES)), "a rule whose keyword needn't be in its "
                                                                         "match, or one less: review and update")
        far = set(X._far_keywords())
        for rid, rx, kws, _o in self.rules:
            if rid in FAR_DEFAULT or rid in X._FAR_OWN_RULES:
                with self.subTest(rule=rid):
                    self.assertTrue(kws)
                    self.assertEqual(sorted(set(kws) - far), [])
        self.assertEqual(sorted(far - {k for rid, _rx, kws, _o in self.rules
                                       if rid in FAR_DEFAULT or rid in X._FAR_OWN_RULES for k in kws}), [])

    def long_matches(self):
        b64 = ALNUM + "+/"
        pem = (pem_marker("BEGIN", "RSA") + "\n" + "\n".join(rnd(64, b64) for _ in range(120))
               + "\n" + pem_marker("END", "RSA") + "\n")
        return {
            "jwt": "token ey%s.ey%s.%s end\n" % (rnd(3000), rnd(3000), rnd(3000)),
            "generic": "api_key = %s\n" % digits_value(6000),
            "url-credential": "see https://example.com/cb?token=%s&x=1 ok\n" % rnd(15000),
            "slack-bot": (slack_prefix("b") + "1234567890-1234567890%s\n") % rnd(8000),
            "pem": "before\n" + pem + "after\n",
            "pem-body": "\n".join(rnd(64, b64) for _ in range(200)) + "\n",
            "pem-begin-only": pem_marker("BEGIN", "OPENSSH") + "\n" + "\n".join(rnd(70, b64) for _ in range(150))
                              + "\nplain words\n",
            "otpauth": "otpauth://totp/x?secret=%s&issuer=x\n" % rnd(9000, "ABCDEFGHIJKMNOPQRSTUVWXYZ234567"),
            "curl-user": "curl https://example.com/api \\\n" + ("  -X POST %s \\\n" % ("z" * 900)) * 4
                         + "  -u 'alice:Q%s\n%s'\n" % (rnd(3000), rnd(3000)),     # Q: not an allowlisted start
            "curl-header": "curl https://example.com/api \\\n" + ("  -d %s \\\n" % ("z" * 900)) * 4
                           + '  -H "Authorization: Bearer %s"\n' % rnd(5000),
            "jwt-base64": "ZXlKaGJHY2lPaU%s\n%s\n" % (rnd(4000), rnd(4000)),
        }

    def test_the_window_bound_holds_against_gitleaks(self):
        """Each text holds a long match of one of the rules without a bound, staged whole (under the fragment
        size): every finding gitleaks reports fits in _window_bound(text), and at least one is longer than any rule
        with a bound can make, so the check checks something."""
        for name, text in sorted(self.long_matches().items()):
            with self.subTest(text=name):
                self.assertLess(len(text.encode("utf-8")) + TAIL, X.FRAGMENT_MIN_BYTES)
                found = whole_file_findings(self, text)
                self.assertTrue(found, "gitleaks found nothing in %s" % name)
                w = X._window_bound(text)
                longest = max(e - s for s, e, _r in found)
                self.assertGreater(longest, X.LONGEST_BOUNDED_MATCH)
                self.assertLessEqual(longest, w, sorted(set(r for _s, _e, r in found)))
        self.assert_nothing_staged()

    def test_a_decoded_finding_is_reported_as_its_whole_segment(self):
        """A key that exists only after percent decoding, on a 12,000-byte line with escapes at both ends: gitleaks
        reports it as the whole segment, longer than _window_bound, which bounds the stretch a match needs and not
        that span. So a finding longer than the bound at a cut can't be a cut-off copy (_item_findings)."""
        p = percent_pat()
        text = "%20 " + words(5800) + p + " " + words(5800) + " %20 end\n"
        found = whole_file_findings(self, text)
        self.assertEqual([r for _s, _e, r in found], ["github-pat"])
        (s, e, _r), = found
        self.assertGreater(e - s, X._window_bound(text))
        self.assertEqual(text.encode("utf-8")[s:e].count(p.encode("ascii")), 1)
        self.assert_nothing_staged()


if __name__ == "__main__":
    unittest.main()
