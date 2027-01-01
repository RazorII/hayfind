"""test_s_gitleaks_semantics.py: the secret scan reads gitleaks' positions as gitleaks 8.30.1 reports them,
and a gitleaks that reports them another way makes it store nothing.

    scripts/run-tests.sh test_s_gitleaks_semantics

TestRealGitleaks runs the gitleaks the package resolves (the profile's tools.gitleaks, else the PATH and the
usual folders): test_s_foundation's four position texts come back exactly as they always have, the probe and
an item's canary sit at the columns the pinned rules give, and a canary that begins one of the fragments
gitleaks reads a big file in comes back at line 1's columns, which _check_canaries accepts for it (scan_and_redact
now stages an item that big as slices, test_s_fragment_cuts). TestStandIns names a stand-in in tools.gitleaks: the
real gitleaks with its report rewritten to count another way (an item's canary shifted a column either way or
moved a line, columns counted in characters instead of bytes, line 1 counted like a later line, the probe's
findings dropped), or one that refuses a flag. Each makes scan_and_redact raise SecretScanError, and a collect
with one ends in exit 1 with nothing stored; the stand-in that changes nothing scans and collects as the real
one does. A big item's slices are each under FRAGMENT_MIN_BYTES, so their canaries are held to the strict columns
too: a stand-in moving them a column left raises, and the probe still refuses any other way of counting. One
answer doesn't raise, on purpose: an item whose own canary doesn't come back is withheld alone, the rest of the
batch stored. The whole file skips without gitleaks, as the other gitleaks tests do.
The texts are invented and the keys random: never a real secret.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import ast
import os
import secrets
import shlex
import shutil
import sqlite3
import string
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import HERE, require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-gs-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_gitleaks_semantics")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402
from _collection_controls import TEXT, TOOLS, World   # noqa: E402

import _scanners as SC                     # noqa: E402

REAL = SC.GITLEAKS.path                    # the gitleaks on this Mac
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
UNREAD = "reports positions this hayfind doesn't read"
ALNUM = string.ascii_letters + string.digits


def fake_pat():
    return "ghp_" + "".join(secrets.choice(ALNUM) for _ in range(36))   # GitHub's token shape, random


def mkdtemp(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


def foundation_texts(pats):
    """The four texts of test_s_foundation's test_gitleaks_positions_are_pinned, built with these keys. They
    are read from that file with ast, so they stay one copy, written there."""
    tree = ast.parse((HERE / "test_s_foundation.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "test_gitleaks_positions_are_pinned":
            for st in node.body:
                if (isinstance(st, ast.Assign) and len(st.targets) == 1
                        and getattr(st.targets[0], "id", None) == "texts"):
                    code = compile(ast.Expression(st.value), "test_s_foundation.py", "eval")
                    return eval(code, {"__builtins__": {}}, {"pats": pats})
    raise LookupError("test_s_foundation.py has no texts in test_gitleaks_positions_are_pinned")


# The stand-in's report filter: runs the real gitleaks with the same arguments, then rewrites its report the
# way the mode says. Modes: same (nothing), shift and shift-back (an item's canary, line 3 or later, one
# column right or left), wrong-line (an item's canary one line up), chars (every column counted in characters
# instead of bytes), line1 (line 1 counted like a later line, one more), no-probe (the canary findings on lines
# 1 and 2, the probe's, dropped), drop-item (the canary finding of staged file 0, the first item's, dropped, as
# if gitleaks hadn't read that file whole), flag (exit 2 on --ignore-gitleaks-allow, as a gitleaks without it
# would).
FILTER = r'''
import json
import os
import subprocess
import sys

mode, real, canary_rule = sys.argv[1:4]
args = sys.argv[4:]
if args[:1] == ["version"]:                     # the scan asks before it slices a big item: answer as the real one
    sys.exit(subprocess.run([real] + args).returncode)
if mode == "flag" and "--ignore-gitleaks-allow" in args:
    sys.stderr.write("unknown flag: --ignore-gitleaks-allow\n")
    sys.exit(2)
rc = subprocess.run([real] + args).returncode
if rc != 0:
    sys.exit(rc)
rep = args[args.index("--report-path") + 1]
with open(rep, encoding="utf-8") as f:
    findings = json.load(f) or []


def in_chars(path, line, col, end):
    """8.30.1's byte column on `line` of `path` as the same place counted in characters."""
    with open(path, "rb") as f:
        lb = f.read().split(b"\n")[line - 1]
    more = 0 if line == 1 else 1
    off = col - more - (0 if end else 1)
    return len(lb[:off].decode("utf-8", "replace")) + more + (0 if end else 1)


out = []
for g in findings:
    canary = g["RuleID"] == canary_rule
    if mode == "shift" and canary and g["StartLine"] >= 3:
        g["StartColumn"] += 1
        g["EndColumn"] += 1
    elif mode == "shift-back" and canary and g["StartLine"] >= 3:
        g["StartColumn"] -= 1
        g["EndColumn"] -= 1
    elif mode == "wrong-line" and canary and g["StartLine"] >= 3:
        g["StartLine"] -= 1
        g["EndLine"] -= 1
    elif mode == "chars":
        g["StartColumn"] = in_chars(g["File"], g["StartLine"], g["StartColumn"], False)
        g["EndColumn"] = in_chars(g["File"], g["EndLine"], g["EndColumn"], True)
    elif mode == "line1":
        if g["StartLine"] == 1:
            g["StartColumn"] += 1
        if g["EndLine"] == 1:
            g["EndColumn"] += 1
    elif mode == "no-probe" and canary and g["StartLine"] <= 2:
        continue
    elif mode == "drop-item" and canary and os.path.basename(g["File"]) == "0.txt":
        continue
    out.append(g)
with open(rep, "w", encoding="utf-8") as f:
    json.dump(out, f)
'''


def write_standin(folder, mode):
    """A stand-in gitleaks in `folder`: a bash script that runs FILTER on this interpreter, in `mode`."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    flt = folder / "filter.py"
    if not flt.exists():
        flt.write_text(FILTER, encoding="utf-8")
    sh = folder / ("gitleaks-" + mode)
    sh.write_text("#!/bin/bash\nexec %s -I -B %s %s %s %s \"$@\"\n"
                  % tuple(shlex.quote(str(a)) for a in (sys.executable, flt, mode, REAL, X.CANARY_RULE)),
                  encoding="utf-8")
    sh.chmod(0o700)
    return str(sh)


POSITION_MODES = {"shift": "an item's canary", "shift-back": "an item's canary", "wrong-line": "an item's canary",
                  "chars": "the probe's canary", "line1": "the probe's canary", "no-probe": "the probe's canary"}


class Staging(object):
    def setUp(self):
        real = SC.use(SC.GITLEAKS)
        real.start()
        self.addCleanup(real.stop)
        self.staging = mkdtemp("hf-gs-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestRealGitleaks(Staging, unittest.TestCase):
    def test_the_foundation_texts_come_back_as_they_always_have(self):
        pats = [fake_pat() for _ in range(4)]
        texts = foundation_texts(pats)
        self.assertEqual(len(texts), 4)
        self.assertTrue(any(len(t.encode("utf-8")) > len(t) for t in texts), "one of them is multibyte")
        out = X.scan_and_redact([(str(i), t) for i, t in enumerate(texts)], self.staging)
        self.assertEqual(sorted(out), ["0", "1", "2", "3"])
        for i, t in enumerate(texts):
            self.assertEqual(t.count(pats[i]), 1)
            self.assertEqual(out[str(i)], (t.replace(pats[i], "[redacted: github-pat]"), 1, ["github-pat"]), i)
        self.assert_nothing_staged()

    def test_the_probe_and_a_canary_sit_where_the_pinned_rules_put_them(self):
        """The figures from the pinned rules, written out: the probe's prefix is 10 bytes (4 characters, 5
        UTF-16 units) and the canary 40, so line 1 gives columns 11 to 50 and line 2 columns 12 to 51; an
        item's canary alone on line 3 gives columns 2 to 41."""
        prefix = X.PROBE_PREFIX
        self.assertEqual((len(prefix.encode("utf-8")), len(prefix), len(prefix.encode("utf-16-le")) // 2), (10, 4, 5))
        self.assertEqual(sorted(len(c.encode("utf-8")) for c in prefix), [1, 2, 3, 4])
        canary = "lscanary" + os.urandom(16).hex()
        work = tempfile.mkdtemp(prefix="scan-gs-", dir=str(self.staging))
        try:
            probe, items = os.path.join(work, "p"), os.path.join(work, "i")
            os.makedirs(probe, mode=0o700)
            X._stage_probe(probe, 0, canary)
            got = X._run_scanner(work, probe, canary)
            X._stage(items, [(0, "abc"), (1, "")], canary)
            got_items = X._run_scanner(work, items, canary)
        finally:
            shutil.rmtree(work)
        at = sorted((f["sl"], f["sc"], f["el"], f["ec"]) for f in got[0] if f["rule"] == X.CANARY_RULE)
        self.assertEqual(at, [(1, 11, 1, 50), (2, 12, 2, 51)])
        self.assertEqual(at, [X._canary_at(1, 10, canary), X._canary_at(2, 10, canary)])
        for i in (0, 1):
            at = [(f["sl"], f["sc"], f["el"], f["ec"]) for f in got_items[i] if f["rule"] == X.CANARY_RULE]
            self.assertEqual(at, [(3, 2, 3, 41)], i)
            self.assertEqual(at, [X._canary_at(3, 0, canary)], i)

    def test_a_scan_passes_its_own_checks_and_returns_only_the_items(self):
        pat = fake_pat()
        multi = "".join(chr(c) for c in (0xF6, 0x2192, 0x1D400)) * 5
        items = [("empty", ""), ("plain", TEXT), ("crlf", "one\r\ntwo\r\n"), ("multi", multi + " and more\n" + multi),
                 ("key", "%s my token is %s ok\nnext line" % (multi, pat)), ("nl", "\n\n\n")]
        out = X.scan_and_redact(items, self.staging)
        self.assertEqual(sorted(out), sorted(k for k, _ in items))
        for k, t in items:
            if k != "key":
                self.assertEqual(out[k], (t, 0, []), k)
        self.assertEqual(out["key"], ("%s my token is [redacted: github-pat] ok\nnext line" % multi, 1,
                                      ["github-pat"]))
        self.assert_nothing_staged()

    def test_an_item_whose_canary_begins_a_fragment_is_still_read(self):
        """No fragment gitleaks 8.30.1 reads a file in starts before byte 100,000 (the first is at least that
        long, later ones 28,672 bytes when no blank line ends one sooner), and a finding that starts a fragment
        is reported at line 1's columns: staged whole, this item's canary starts 125,000 bytes in, where the first
        fragment ends, and comes back at columns 1 to 40, which _check_canaries accepts for it. scan_and_redact no
        longer stages an item that big whole: one of short lines is sliced and read, and this one, a single run of
        124,997 key characters, is withheld, since no slice overlap covers it (test_s_fragment_cuts)."""
        text = "y" * (125000 - 3)
        canary = "lscanary" + os.urandom(16).hex()
        work = tempfile.mkdtemp(prefix="scan-gs-", dir=str(self.staging))
        try:
            X._stage(os.path.join(work, "i"), [(0, text)], canary)
            found = X._run_scanner(work, os.path.join(work, "i"), canary)
        finally:
            shutil.rmtree(work)
        self.assertEqual([(f["sl"], f["sc"], f["el"], f["ec"]) for f in found[0] if f["rule"] == X.CANARY_RULE],
                         [(3, 1, 3, 40)])
        X._check_canaries(found, [text], canary)
        lines = "\n".join(["y" * 999] * 125)[:125000 - 3]
        out = X.scan_and_redact([("big", text), ("lines", lines), ("small", "abc")], self.staging)
        self.assertEqual(out, {"big": (None, 0, [X.UNSLICEABLE]), "lines": (lines, 0, []), "small": ("abc", 0, [])})
        self.assert_nothing_staged()
        with self.assertRaises(X.SecretScanError):          # the same answer in a small item is refused
            X._check_canaries({0: [{"rule": X.CANARY_RULE, "sl": 3, "sc": 1, "el": 3, "ec": 40}]}, ["abc"],
                              "lscanary" + "0" * 32)
        X._check_canaries({0: [{"rule": X.CANARY_RULE, "sl": 3, "sc": 1, "el": 3, "ec": 40}]}, [text],
                          "lscanary" + "0" * 32)


@unittest.skipUnless(HAVE_GITLEAKS, "the stand-ins run the real gitleaks")
class TestStandIns(Staging, unittest.TestCase):
    def setUp(self):
        super(TestStandIns, self).setUp()
        self.bin = mkdtemp("hf-gs-bin-")
        self.addCleanup(shutil.rmtree, str(self.bin), True)

    def scan(self, mode, items):
        """scan_and_redact with a stand-in in `mode` named in the profile's tools.gitleaks, and no Betterleaks."""
        path = write_standin(self.bin, mode)
        with mock.patch.dict(C.SETTINGS, {"tools.gitleaks": path, "tools.betterleaks": None}):
            resolved = C.tool("gitleaks")
            self.assertEqual(resolved, path)
            with SC.use(X.scanner.pick()):
                self.assertEqual((X.SCANNER.name, X.SCANNER.path), ("gitleaks", path))
                return X.scan_and_redact(items, self.staging)

    def items(self, pat):
        multi = "".join(chr(c) for c in (0xF6, 0x2192, 0x1D400)) * 3
        return [("a", "my token is %s ok\n" % pat), ("b", multi + " then " + pat), ("c", "plain words\n")]

    def test_the_stand_in_that_changes_nothing_scans_as_the_real_one(self):
        pat = fake_pat()
        got = self.scan("same", self.items(pat))
        want = X.scan_and_redact(self.items(pat), self.staging)
        self.assertEqual(got, want)
        self.assertEqual(got["a"], ("my token is [redacted: github-pat] ok\n", 1, ["github-pat"]))
        self.assertNotIn(pat, got["b"][0])
        self.assert_nothing_staged()

    def test_positions_counted_another_way_raise(self):
        """Each mode raises with items that hold a key (a first pass and a check pass) and with clean ones (the
        first pass only)."""
        pat = fake_pat()
        clean = [(k, t) for k, t in self.items(pat) if pat not in t]
        self.assertEqual(len(clean), 1)
        for mode, what in sorted(POSITION_MODES.items()):
            for name, items in (("keys", self.items(pat)), ("clean", clean)):
                with self.subTest(mode=mode, items=name):
                    with self.assertRaises(X.SecretScanError) as cm:
                        self.scan(mode, items)
                    msg = str(cm.exception)
                    self.assertIn("gitleaks at %s %s: %s at " % (self.bin / ("gitleaks-" + mode), UNREAD, what), msg)
                    self.assertNotIn(pat, msg)
                    self.assertNotIn(pat[4:12], msg)
                    self.assert_nothing_staged()

    def test_a_stand_in_refusing_a_flag_raises(self):
        with self.assertRaises(X.SecretScanError) as cm:
            self.scan("flag", self.items(fake_pat()))
        self.assertIn("exit 2", str(cm.exception))
        self.assert_nothing_staged()

    def test_the_second_pass_is_checked_too(self):
        """The check pass rescans the redacted items with the same canary: a stand-in that moves an item's
        canary only then still raises."""
        pat = fake_pat()
        real = X._run_scanner
        calls = []

        def second_moved(work, src, *canary):
            found = real(work, src, *canary)
            calls.append(src)
            if len(calls) == 2:
                for fs in found.values():
                    for f in fs:
                        if f["rule"] == X.CANARY_RULE:
                            f["sc"] += 1
                            f["ec"] += 1
            return found
        with mock.patch.object(X, "_run_scanner", second_moved):
            with self.assertRaises(X.SecretScanError) as cm:
                X.scan_and_redact(self.items(pat), self.staging)
        self.assertEqual(len(calls), 2)
        self.assertIn(UNREAD, str(cm.exception))
        self.assert_nothing_staged()

    def test_a_big_items_slices_are_held_to_the_strict_columns_and_the_probe_still_checks(self):
        """An item of FRAGMENT_MIN_BYTES or more is staged as slices under that size, so each slice's canary is
        held to line n+2's columns 2 to len(canary)+1 like a small item's: a stand-in that moves the canaries one
        column left raises even when every item is that big. The probe still proves the column rules: a stand-in
        counting them another way raises."""
        big = [("b1", "\n".join(["y" * 999] * 131)[:130000]), ("b2", "\n".join(["z" * 999] * 201)[:200000] + "\nmore")]
        self.assertTrue(all(len(t.encode("utf-8")) >= X.FRAGMENT_MIN_BYTES for _, t in big))
        self.assertTrue(all(isinstance(X._slice_plan(t), list) for _, t in big))
        self.assertEqual(self.scan("same", big), {k: (t, 0, []) for k, t in big})
        with self.assertRaises(X.SecretScanError) as cm:
            self.scan("shift-back", big)
        self.assertIn("%s: an item's canary at line " % UNREAD, str(cm.exception))
        self.assertIn(", columns 1 to 40, expected line ", str(cm.exception))
        self.assert_nothing_staged()
        for mode in ("chars", "line1", "no-probe"):
            with self.subTest(mode=mode):
                with self.assertRaises(X.SecretScanError) as cm:
                    self.scan(mode, big)
                self.assertIn("%s: the probe's canary at " % UNREAD, str(cm.exception))
                self.assert_nothing_staged()

    def test_an_item_whose_canary_is_missing_is_withheld_alone(self):
        """A missing canary in an item's own file means gitleaks never read it whole: that item comes back
        withheld (rule ls-unscanned, no text) and the rest of the batch as usual; nothing raises."""
        pat = fake_pat()
        items = self.items(pat)
        out = self.scan("drop-item", items)
        self.assertEqual(sorted(out), ["a", "b", "c"])
        self.assertEqual(out["a"], (None, 1, ["github-pat", X.UNSCANNED]))
        self.assertEqual(out["c"], ("plain words\n", 0, []))
        self.assertNotIn(pat, out["b"][0])
        self.assertEqual(out["b"][1:], (1, ["github-pat"]))
        self.assert_nothing_staged()

    def collect_world(self, mode):
        """A stranger's world whose profile names a stand-in in `mode` as tools.gitleaks, with two files to
        collect, one holding a random key; returns (world, key)."""
        base = mkdtemp("hf-gs-w-")
        self.addCleanup(shutil.rmtree, str(base), True)
        w = World(base)
        self.addCleanup(w.stop_server)
        pat = fake_pat()
        root = w.root("notes", {"garden/compost.md": "# Compost\n\n" + TEXT,
                                "keys/token.txt": "the deploy token is %s for now\n" % pat})
        tools = {k: p for k, p in TOOLS.items() if k != "betterleaks"}
        w.profile({"roots": [str(root)], "tools": dict(tools, gitleaks=write_standin(self.bin, mode))})
        return w, pat

    def rows(self, w, sql):
        db = sqlite3.connect(str(w.state / "index.db"))
        try:
            return [r[0] for r in db.execute(sql)]
        finally:
            db.close()

    def test_a_collect_with_the_stand_in_that_changes_nothing_stores_as_usual(self):
        w, pat = self.collect_world("same")
        rc, res, err = w.collect("--all")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertTrue(res["ok"], res)
        self.assertEqual(w.docs(), ["file:garden/compost.md", "file:keys/token.txt"])
        texts = self.rows(w, "SELECT text FROM chunks")
        self.assertTrue(any("[redacted: github-pat]" in t for t in texts), texts)
        self.assertFalse(any(pat in t or pat[4:] in t for t in texts))

    def test_a_collect_with_positions_counted_another_way_stores_nothing(self):
        for mode in ("shift", "chars", "line1"):
            with self.subTest(mode=mode):
                w, pat = self.collect_world(mode)
                rc, res, err = w.collect("--all")
                self.assertEqual(rc, 1, err[-2000:])
                self.assertIsNone(res)
                self.assertIn("collect: secret scan failed, nothing from that batch was stored: gitleaks at ", err)
                self.assertIn(UNREAD, err)
                self.assertNotIn(pat, err)
                self.assertEqual(w.docs(), [])
                self.assertEqual(self.rows(w, "SELECT text FROM chunks"), [])
                self.assertEqual(self.rows(w, "SELECT ok FROM runs"), [0])


if __name__ == "__main__":
    unittest.main()
