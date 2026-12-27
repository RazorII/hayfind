"""kept_compares.py: take each earlier name compare the guard keeps beside its one fold out of a copy of the tree, one
at a time, run the test files that cover it, and fail when no test notices.

The guard compares every name and path folded (guard.folded(), a canonical caseless match), and keeps the compare it
replaced (NFC then casefold, or lower case for a name the volume holds) beside the fold wherever a name could
otherwise stop matching, so a refusal or a skip can only gain names. Each such place is listed below (PLACES) with
the edit that takes it out and the test files that hold its tests. For each, this copies the tree, makes the edit,
runs those files through the runner on both interpreters (each test_s_ file has its test_v_ twin) and reads the
outcome: caught (a test failed or errored) or not caught. A place marked never_decides is one whose kept compare
can't change an answer (the fold already finds whatever it finds), so no test can notice its removal; it is listed
with the test that sweeps for a name where it would decide, which must pass in the run with nothing taken out.

The list is checked against the code before anything runs: every code line of the guard, the deny lists and the files
reader that names an earlier key (casefold, lower, _nfc_casefold, _low, the _FOLD_ lists, _DATA_CASEFOLDED, a SkipNames'
_before, folded_too, _under_either, qf, cf) is a place, feeds a place, or is the fold itself (ACCOUNTED). A place
accounts only for the lines its own text covers, and an accounted line must be there as many times as the list
says (once, unless TIMES says more). A line neither names, or an accounted line there more or fewer times, stops the
run, so a new kept compare can't go unlisted, even on a line that repeats one already listed.

usage: python3 tests/kept_compares.py --runner RUNNER [--tree DIR] [--work DIR] [--jobs N] [--only ID,...]
                                      [--baseline FILE] [--runner-arg ARG]... [--list]

  --runner      the isolating test runner (tools' run_suite.sh): it takes --tree, --layout package, --tag, --out,
                --only and --baseline, runs each test file in its own process and writes summary.json,
                files.jsonl and tests.jsonl into --out
  --tree        the tree to copy (default: the tree this file is in)
  --work        an empty or new folder for the copies and the runs (default: a new temp folder)
  --jobs        how many runs at once (default 3)
  --only        only these places (the run with nothing taken out runs every file all the same)
  --baseline    passed to the runner
  --runner-arg  one more argument for the runner (repeatable), such as --sandbox
  --list        check the list against the code, print the places and exit

Exit 0 when every removal is caught (a never_decides place: its sweep passed); 1 when a removal no test notices, a
sweep that failed or didn't run, or a failing run with nothing taken out; 2 on a usage error, a place whose text
isn't in its file exactly once, a line the list doesn't account for, an accounted line there more or fewer times
than listed, or a run the runner couldn't judge.

stdlib only; runs on /usr/bin/python3 3.9 and later.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tokenize

DENYLIST = "src/hayfind/denylist.py"                  # holds the fold itself
GUARD = "src/hayfind/guard.py"
FILES_READER = "src/hayfind/readers/files.py"
SCANNED = (DENYLIST, GUARD, FILES_READER)

# The names an earlier compare is made of, in code (not in strings or comments).
EARLIER_NAMES = frozenset((
    "casefold", "lower", "_nfc_casefold", "_low", "_FOLD_NAME_PARTS", "_FOLD_STORE_DIRS", "_FOLD_FILES",
    "_FOLD_FILE_PARTS", "_DATA_CASEFOLDED", "_before", "folded_too", "_under_either", "qf", "cf"))


def both(*names):
    """Each test_s_ file and its test_v_ twin."""
    out = []
    for n in names:
        out += ["test_s_" + n, "test_v_" + n]
    return tuple(out)


SWEEPS = both("kept_compare_sweeps")                # the sweeps of the places that never decide: run once
FOLD = both("name_fold", "kept_compares")
LOOKUP = both("name_fold", "kept_compares", "folder_lookups")
NEVER = "never_decides"


class Place(object):
    __slots__ = ("id", "path", "old", "new", "files", "proof", "what")

    def __init__(self, id, old, new, files, what, path=GUARD, proof=None):
        self.id, self.path, self.old, self.new, self.files, self.what = id, path, old, new, files, what
        self.proof = proof                      # the sweep's test (class.method), for a place that never decides


MAN = ("    return any(part in low for part in (_FOLD_NAME_PARTS if isinstance(name, _Spelled) "
       "else S.CREDENTIAL_NAME_PARTS))")
FP = "    return any(part in low for part in (_FOLD_FILE_PARTS if isinstance(name, _Spelled) else _FILE_PARTS))"
FN = ("    return not name.isascii() and _low(name) in (_FOLD_FILES if isinstance(name, _Spelled) "
      "else S.CREDENTIAL_FILES)")

PLACES = (
    Place("store-copies",
          "    return _under_folded(p, base) or _under(p.casefold(), base.casefold())",
          "    return _under_folded(p, base)",
          FOLD, "the store copies' folder, a path casefolded"),
    Place("data-volume-part",
          "            if folded(a) != b and a.casefold() != c:",
          "            if folded(a) != b:",
          FOLD, "the data volume's spelling, a part casefolded",
          proof="TestNeverDecides.test_a_casefold_the_fold_misses_is_never_ascii"),
    Place("safari",
          '        if qn.startswith(k + "/") or (qf is not None and qf.startswith((cf or k) + "/")):',
          '        if qn.startswith(k + "/"):',
          FOLD, "Safari's folder, a path casefolded"),
    Place("deny-list-path",
          "    keys, before = [qn], ([] if qf is None else [qf])",
          "    keys, before = [qn], []",
          FOLD, "the deny-list, a path without the data volume casefolded"),
    Place("deny-list-path-as-written",
          "            before.append(p.casefold())",
          "            pass",
          FOLD, "the deny-list, a path as written casefolded where taking the data volume off changed it",
          proof="TestNeverDecides.test_a_casefold_the_fold_misses_is_never_ascii"),
    Place("deny-list-both",
          "    return any(x in cf_at or x.startswith(cf_below) for x in before)",
          "    return False",
          FOLD, "the deny-list, every casefolded compare"),
    Place("deny-list-key",
          "    return folded(c), (None if c.isascii() else c.casefold())",
          "    return folded(c), None",
          FOLD, "the deny-list, a deny-list path's casefolded key"),
    Place("manager-spelled",
          MAN, MAN.replace("_FOLD_NAME_PARTS if isinstance", "() if isinstance"),
          FOLD, "the manager rule, a name as a path spells it casefolded"),
    Place("manager-held",
          MAN, MAN.replace("else S.CREDENTIAL_NAME_PARTS", "else ()"),
          FOLD, "the manager rule, a name the volume holds lower-cased"),
    Place("store-folder",
          "        return _name_key(name) in _FOLDED_STORE_DIRS or (not name.isascii() and name.casefold() in "
          "_FOLD_STORE_DIRS)",
          "        return _name_key(name) in _FOLDED_STORE_DIRS",
          FOLD, "the store-folder rule, a name as a path spells it casefolded"),
    Place("file-name-spelled",
          FN, "    return not name.isascii() and not isinstance(name, _Spelled) and _low(name) in S.CREDENTIAL_FILES",
          FOLD, "the credential-file rule, a name as a path spells it casefolded"),
    Place("file-name-held",
          FN, "    return not name.isascii() and isinstance(name, _Spelled) and _low(name) in _FOLD_FILES",
          FOLD, "the credential-file rule, a name the volume holds lower-cased",
          proof="TestNeverDecides.test_a_held_name_s_lower_case_and_its_fold_agree"),
    Place("file-part-spelled",
          FP, FP.replace("_FOLD_FILE_PARTS if isinstance", "() if isinstance"),
          FOLD, "the file-part rule, a name as a path spells it casefolded"),
    Place("file-part-held",
          FP, FP.replace("else _FILE_PARTS", "else ()"),
          FOLD, "the file-part rule, a name the volume holds lower-cased"),
    Place("safe-extension",
          "    forms = (_name_key(name),) if name.isascii() else (_name_key(name), _low(name))",
          "    forms = (_name_key(name),)",
          FOLD, "the safe-extension check, a name lower-cased or casefolded"),
    Place("lookup-index",
          "                for key in ((True, folded(n)), (False, n.casefold())):",
          "                for key in ((True, folded(n)),):",
          LOOKUP, "a folder's lookup, its names indexed casefolded"),
    Place("lookup-rule-step",
          "        found = set(folds.get((False, name.casefold()), ()))\n        if folded_too:",
          "        found = set(folds.get((False, name.casefold()), ())) if not folded_too else set()\n"
          "        if folded_too:",
          LOOKUP, "a folder's lookup, the entries a rule meets found casefolded"),
    Place("lookup-last-step",
          "    hits = listing.matches(name, folded_too=False)",
          "    hits = listing.matches(name)",
          LOOKUP, "a folder's lookup, its last step kept to the casefolded compare"),
    Place("lookup-last-step-key",
          "    hits = listing.matches(name, folded_too=False)",
          "    hits = ()",
          LOOKUP, "a folder's lookup, its last step's casefolded compare"),
    Place("skip-entry-twice",
          "            before.update((k, _nfc_casefold(k)))",
          "            before.add(k)",
          LOOKUP, "a skip entry's earlier key taken twice"),
    Place("skip-entry-once",
          "            before.update((k, _nfc_casefold(k)))",
          "            before.add(_nfc_casefold(k))",
          LOOKUP, "a skip entry's earlier key"),
    Place("skip-entry-nfc",
          "            k = _nfc_casefold(n)",
          "            k = n.casefold()",
          LOOKUP, "a skip entry's earlier key, its NFC step"),
    Place("skip-name-ascii",
          "            return low in self._keys or low in self._before",
          "            return low in self._keys",
          LOOKUP, "a skipped folder's ASCII name against the earlier keys",
          proof="TestNeverDecides.test_an_earlier_skip_key_that_is_ascii_is_a_fold"),
    Place("skip-name",
          "        return _name_key(name) in self._keys or _nfc_casefold(name) in self._before",
          "        return _name_key(name) in self._keys",
          LOOKUP, "a skipped folder's name against the earlier keys"),
    Place("skip-name-nfc",
          "        return _name_key(name) in self._keys or _nfc_casefold(name) in self._before",
          "        return _name_key(name) in self._keys or name.casefold() in self._before",
          LOOKUP, "a skipped folder's name against the earlier keys, its NFC step"),
)

# Code lines naming an earlier key that are no place themselves: each feeds the places named, or is the fold.
FOLD_ITSELF = "the fold itself (an ASCII name: its lower case is its fold and its earlier key)"
EXTENSIONS = "the files reader's extensions, compared in plain lower case: the same result for its list"
ACCOUNTED = {
    DENYLIST: {
        'return name.lower()                             # what the four steps give an ASCII name, without them':
            FOLD_ITSELF,
        'return unicodedata.normalize("NFC", unicodedata.normalize("NFD", unicodedata.normalize("NFD", '
        'name).casefold()))': "the fold itself",
        "return e.lower() if name in LOWER_CASE_LISTS else e": "an entry as it is loaded, no compare",
    },
    GUARD: {
        "def _nfc_casefold(name):": "skip-entry-*, skip-name, skip-name-nfc",
        "return C.nfc(name).casefold()": "skip-entry-*, skip-name, skip-name-nfc",
        "def _under_either(p, base):": "store-copies",
        "_FOLD_NAME_PARTS = tuple(x.casefold() for x in S.CREDENTIAL_NAME_PARTS)": "manager-spelled",
        "_FOLD_STORE_DIRS = frozenset(x.casefold() for x in S.BROWSER_STORE_DIRS)": "store-folder",
        "_FOLD_FILES = frozenset(x.casefold() for x in S.CREDENTIAL_FILES)": "file-name-spelled",
        "_FOLD_FILE_PARTS = tuple(x.casefold() for x in _FILE_PARTS)": "file-part-spelled",
        '_DATA_CASEFOLDED = tuple(x.casefold() for x in DATA_VOLUME.split("/"))': "data-volume-part",
        "_DATA_LOWER = DATA_VOLUME.lower()": FOLD_ITSELF,
        'while p[:n].lower() == _DATA_LOWER and p[n:n + 1] in ("", "/"):': FOLD_ITSELF,
        "for a, b, c in zip(parts, _DATA_PARTS, _DATA_CASEFOLDED):": "data-volume-part",
        "qf = None if q.isascii() else q.casefold()           # (an ASCII path: the fold alone, the note at "
        "folded())": "safari, deny-list-path",
        'if _deny_listed(q, p, qn, qf): return "credential store (deny-list)"  # RULE deny-list':
            "deny-list-path, deny-list-both",
        'if linked and _deny_listed(q, p, qn, qf, linked): return "credential store (a deny-list path is a link to it)"  # RULE deny-list-link':
            "deny-list-path, deny-list-both",
        "def _deny_listed(q, p, qn, qf, paths=None):": "deny-list-path, deny-list-both",
        "before = [cf for _k, cf in map(_deny_key, paths) if cf is not None]": "deny-list-both, deny-list-key",
        "k, cf = _deny_key(safari)": "safari, deny-list-key",
        "def _low(name):": "manager-*, file-name-*, file-part-*, safe-extension",
        "return name.casefold() if isinstance(name, _Spelled) else name.lower()":
            "manager-*, file-name-*, file-part-*, safe-extension",
        "low = _low(name)": "manager-*, file-part-*",
        "def matches(self, name, folded_too=True):": "lookup-rule-step, lookup-last-step",
        "self._before = frozenset(before)": "skip-entry-*, skip-name, skip-name-ascii",
        "low = name.lower()": "skip-name-ascii (and the fold itself)",
        "return any(_under_either(q, _without_data_volume(s)) for s in _stores_spellings())": "store-copies",
    },
    FILES_READER: {
        "ext = os.path.splitext(rel)[1].lower()": EXTENSIONS,
        "if os.path.splitext(d)[1].lower() in exts]": EXTENSIONS,
        "if _too_big(KIND[os.path.splitext(rel)[1].lower()], st.st_size):": EXTENSIONS,
        'return os.path.splitext(name)[1].lower() in EXTS and not name.startswith("~$")   # no Office lock files':
            EXTENSIONS,
        "k = KIND[os.path.splitext(it[0])[1].lower()]": EXTENSIONS,
        "kind = KIND[os.path.splitext(rel)[1].lower()]": EXTENSIONS,
        "return KIND.get(os.path.splitext(rel)[1].lower())": EXTENSIONS,
        "copy, now = stage_copy(p, ctx, os.path.splitext(rel)[1].lower(), rules)": EXTENSIONS,
        'raw = next((v for k, v in msg.raw_items() if k.lower() == name.lower()), "")':
            "none: a mail header's name, not a file's",
    },
}
# How many times an accounted line is there, where that is more than once.
TIMES = {
    GUARD: {"low = _low(name)": 2},
}


def stop(msg, code=2):
    print("kept_compares: " + msg, file=sys.stderr)
    sys.exit(code)


def earlier_lines(text):
    """{line number: the line, stripped} for every code line naming one of EARLIER_NAMES."""
    hits = {}
    lines = text.splitlines()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.NAME and tok.string in EARLIER_NAMES:
            n = tok.start[0]
            hits[n] = lines[n - 1].strip()
    return hits


def read_scanned(tree):
    """{file: its text} for the files the list is checked against, in `tree`."""
    texts = {}
    for rel in SCANNED:
        with open(os.path.join(tree, rel), encoding="utf-8") as f:
            texts[rel] = f.read()
    return texts


def check_list(tree, texts=None):
    """Each place's text is in its file exactly once, and every line naming an earlier key is in a place's text or
    is accounted for, each accounted line as many times as listed. Returns the problems. `texts` ({file: text})
    stands in for the files in `tree`."""
    problems = []
    if texts is None:
        texts = read_scanned(tree)
    ids = [p.id for p in PLACES]
    if len(set(ids)) != len(ids):
        problems.append("a place id is listed twice")
    covered = {rel: set() for rel in SCANNED}          # the line numbers a place's text covers
    for p in PLACES:
        text = texts[p.path]
        n = text.count(p.old)
        if n != 1:
            problems.append("%s: its text is in %s %d times, not once" % (p.id, p.path, n))
        else:
            first = text[:text.index(p.old)].count("\n") + 1
            covered[p.path].update(range(first, first + p.old.count("\n") + 1))
        if not p.files:
            problems.append("%s: no test files" % p.id)
    for rel in SCANNED:
        found = {}
        for n, line in sorted(earlier_lines(texts[rel]).items()):
            if n in covered[rel]:
                continue
            if line in ACCOUNTED.get(rel, {}):
                found[line] = found.get(line, 0) + 1
                continue
            problems.append("%s:%d names an earlier key and is no place: %s" % (rel, n, line[:100]))
        for line in ACCOUNTED.get(rel, {}):
            want, got = TIMES.get(rel, {}).get(line, 1), found.get(line, 0)
            if not got:
                problems.append("%s: an accounted line is no longer there: %s" % (rel, line[:100]))
            elif got != want:
                problems.append("%s: an accounted line is there %d times, not %d: %s" % (rel, got, want, line[:100]))
    for rel, lines in sorted(TIMES.items()):
        for line in sorted(lines):
            if line not in ACCOUNTED.get(rel, {}):
                problems.append("%s: a line TIMES counts is not accounted for: %s" % (rel, line[:100]))
    return problems


def copy_tree(src, dst):
    shutil.copytree(src, dst, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".pytest_cache"))


def run(a, tree, tag, out, files):
    cmd = [a.runner, "--tree", tree, "--layout", "package", "--tag", tag, "--out", out, "--only", ",".join(files)]
    if a.baseline:
        cmd += ["--baseline", a.baseline]
    cmd += a.runner_arg
    t0 = time.time()
    with open(out + ".log", "w") as log:
        rc = subprocess.call(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    tests = []
    try:
        with open(os.path.join(out, "tests.jsonl"), encoding="utf-8") as f:
            tests = [json.loads(ln) for ln in f if ln.strip()]
    except OSError:
        pass
    failed = sorted(t["id"] for t in tests if t.get("outcome") in ("fail", "error", "xpass"))
    ran = sorted({t["file"] for t in tests})
    return {"rc": rc, "failed": failed, "files": ran, "outcomes": {t["id"]: t.get("outcome") for t in tests},
            "wall": round(time.time() - t0, 1), "log": out + ".log"}


def mutate(a, work, place):
    d = os.path.join(work, place.id)
    tree = os.path.join(d, "tree")
    copy_tree(a.tree, tree)
    path = os.path.join(tree, place.path)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if text.count(place.old) != 1:
        return place, {"error": "its text is not in the copy once"}
    text = text.replace(place.old, place.new)
    try:
        compile(text, path, "exec")
    except SyntaxError as e:
        return place, {"error": "the edit doesn't compile: %s" % e}
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return place, run(a, tree, "kc-" + place.id, os.path.join(d, "run"), place.files)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kept_compares.py", add_help=True)
    ap.add_argument("--runner")
    ap.add_argument("--tree", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--work")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--only")
    ap.add_argument("--baseline")
    ap.add_argument("--runner-arg", action="append", default=[])
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    a.tree = os.path.abspath(a.tree)
    problems = check_list(a.tree)
    if problems:
        for p in problems:
            print("kept_compares: " + p, file=sys.stderr)
        stop("the list doesn't match the code (%d problems)" % len(problems))
    places = list(PLACES)
    if a.only:
        want = set(a.only.split(","))
        unknown = want - {p.id for p in places}
        if unknown:
            stop("no such place: %s" % ", ".join(sorted(unknown)))
        places = [p for p in places if p.id in want]
    if a.list:
        for p in places:
            print("%-26s %s%s" % (p.id, p.what, " (never decides)" if p.proof else ""))
        print("kept_compares: %d places; every line naming an earlier key is accounted for" % len(PLACES))
        return 0
    if not a.runner or not os.access(a.runner, os.X_OK):
        stop("--runner names no runnable file")
    if a.jobs < 1:
        stop("--jobs takes 1 or more")
    if a.baseline:
        a.baseline = os.path.abspath(a.baseline)
    if a.work:
        a.work = os.path.abspath(a.work)
        os.makedirs(a.work, exist_ok=True)
        if os.listdir(a.work):
            stop("--work isn't empty: %s" % a.work)
    else:
        a.work = tempfile.mkdtemp(prefix="kept-compares-")
    print("kept_compares: %d places; copies and runs in %s" % (len(places), a.work), flush=True)
    every = sorted({f for p in places for f in p.files + (SWEEPS if p.proof else ())})
    base_tree = os.path.join(a.work, "base", "tree")
    copy_tree(a.tree, base_tree)
    base = run(a, base_tree, "kc-base", os.path.join(a.work, "base", "run"), every)
    missing = sorted(set(every) - set(base["files"]))
    if base["rc"] != 0 or base["failed"] or missing:
        print("kept_compares: with nothing taken out: runner exit %d, %d failed%s; see %s"
              % (base["rc"], len(base["failed"]), (", no tests ran in " + ", ".join(missing)) if missing else "",
                 base["log"]))
        return 1
    print("kept_compares: with nothing taken out: %d tests in %d files pass (%.0f s)"
          % (len(base["outcomes"]), len(base["files"]), base["wall"]), flush=True)
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        for place, r in ex.map(lambda p: mutate(a, a.work, p), places):
            results[place.id] = r
            if "error" in r:
                verdict = "could not be judged: " + r["error"]
            elif r["failed"]:
                files = sorted({t.split(".", 1)[0] for t in r["failed"]})
                verdict = "caught: %d failed in %s" % (len(r["failed"]), ", ".join(files))
            elif r["rc"] != 0:
                verdict = "could not be judged: runner exit %d with no failing test; see %s" % (r["rc"], r["log"])
                r["error"] = verdict
            elif place.proof:
                ids = [f + "." + place.proof for f in SWEEPS]
                ok = all(base["outcomes"].get(i) == "pass" for i in ids)
                verdict = "never decides: no test fails, and its sweep %s %s on both interpreters" % (
                    place.proof, "passed" if ok else "DID NOT PASS")
                r["proof_ok"] = ok
            else:
                verdict = "NOT CAUGHT: no test fails without it"
            print("%-26s %s (%.0f s)" % (place.id, verdict, r.get("wall", 0)), flush=True)
    errors = [i for i, r in results.items() if "error" in r]
    uncaught = [p.id for p in places if "error" not in results[p.id] and not results[p.id]["failed"]
                and not (p.proof and results[p.id].get("proof_ok"))]
    caught = [i for i, r in results.items() if "error" not in r and r["failed"]]
    never = [p.id for p in places if p.proof and results[p.id].get("proof_ok") and not results[p.id]["failed"]]
    with open(os.path.join(a.work, "results.json"), "w") as f:
        json.dump({"base": base, "places": results}, f, indent=1, sort_keys=True)
    print("kept_compares: %d places: %d caught, %d never decide, %d not caught, %d not judged"
          % (len(places), len(caught), len(never), len(uncaught), len(errors)))
    if uncaught:
        print("kept_compares: no test notices taking out: " + ", ".join(uncaught))
    if errors:
        return 2
    return 1 if uncaught else 0


if __name__ == "__main__":
    sys.exit(main())
