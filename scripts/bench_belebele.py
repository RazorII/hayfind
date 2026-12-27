#!/usr/bin/env python3
"""bench_belebele.py: how well hayfind's models find the passage that answers a question, in six languages and
across them, on the Belebele benchmark; rerunnable on any Mac hayfind runs on.

    python3 scripts/bench_belebele.py fetch   --data DIR [--langs en,es,th,hu,de,nb]
    python3 scripts/bench_belebele.py run     --data DIR --test-home DIR --tier small|medium|large [--embedder KEY]
                                              --hayfind-src DIR --venv-python FILE --label NAME --out DIR
                                              [--pairs 'en>en,es>es,...'] [--hub DIR] [--fake-models]
                                              [--gpu-lock-dir DIR --share-gpu-lock] [--no-sandbox]
                                              [--accept-other-data]
                                              [--sensors CMD --sensors-label TEXT] [--gate S]
                                              [--no-conditions]
    python3 scripts/bench_belebele.py combine --out FILE [--refuse NAME ...] RESULT.json ...
    python3 scripts/bench_belebele.py table   RESULT.json|SET.json ...

The data. Belebele (facebook/belebele on Hugging Face; Bandarkar et al., 2023) asks 900 multiple-choice questions
about 488 passages from FLORES-200, the same questions about the same passages in each of its languages. Here the
answer choices are left out: a question is a search, the passages in one language are the documents, and the right
document is the question's own passage. So a model's drop from English questions over English passages to Spanish
questions over Spanish passages measures what Spanish costs it on the same items, and English questions over Spanish
passages measure search across languages. `fetch` downloads one file per language (en English, es Spanish, th Thai,
hu Hungarian, de German, nb Norwegian Bokmal; about 8 MB in all) at the pinned commit (COMMIT), with a generic
User-Agent and a retry with backoff on 429 or 5xx, checks each file's size and SHA-256 against the ones published
with these results (FILES), and keeps a file that matches, so a second fetch downloads nothing again. Belebele is
released under CC BY-SA 4.0, and so are its FLORES-200 passages. The data is fetched, never shipped with hayfind,
and only ever read as JSON.

The run. `run` loads the models the way hayfind does: it runs the `hayfind` package in --hayfind-src (an install's
code folder, ~/.hayfind/code, or a clone's src) on the Python of hayfind's model environment (--venv-python,
~/.hayfind/venv/bin/python for an install), with hayfind's own loaders, pinned revisions, prompts, data type, token
cap and load checks, in a test home: a fresh folder that is HOME for that process, so hayfind's state and profile
land inside it and the account's own are never named. The tier's model, or --embedder (another model the tier
offers), embeds every passage and question of the languages --pairs needs, and each question's passages are ranked
by the cosine of their vectors. On the tier with a reranker, the reranker then orders each question's first 20 the
way hayfind's full search does, and both orders are measured. The weights come from the Hugging Face cache (--hub,
where `hayfind setup --models` put them), cloned into the test home as APFS clones (no byte copied, nothing written
to the originals). The model process runs under `sandbox-exec` with the network denied (--no-sandbox when the caller
sandboxes it already: sandboxes don't nest), so nothing downloads, and it takes hayfind's GPU lock as a benchmark:
the test home's own lock, or with --gpu-lock-dir DIR --share-gpu-lock the lock folder of a hayfind that runs on this
Mac, so the two never hold models at once.

What it measures, for each pair of languages (the questions' language, then the passages'): MRR (the mean of one over
the rank of the right passage), Recall@1 and Recall@5; the same three for hayfind's exact search over the pair's
passages (each question's top 50) and for the two lists fused by reciprocal rank fusion (k 60, equal weights; a
passage in neither top 50 counts 0), which hayfind's own searches don't do; the pair's drop from English questions
over English passages on the same questions (the MRR difference, how many questions each side ranked better, and the
two-sided sign test's p); for each language, the SHA-256 of its passages' and of its questions' vectors (float32), so
two runs can be compared bit for bit, and the class that loaded the model; the time to load the models, to embed and
to rerank, and the model process's peak memory.

What it writes: OUT/result.json (the schema below; a Mac is named by its model, chip, memory and macOS version only,
never a host name, account or path, and the file is refused if any of those appear in it), OUT/result-failed.json
instead when a run fails, OUT/logs/ (the model process's output, local only: it names the test home), and with
conditions recorded OUT/conditions-full.json and OUT/conditions-series.csv (local only, see below).

The conditions it ran under. A run with real models records them with scripts/bench_conditions.py (vendored byte for
byte from https://github.com/RazorII/bench-conditions; its METHOD.md describes every field). Before the model
process starts it waits, up to `--gate` seconds, for the Mac to be cool and idle for 3 minutes (die temperature,
fans, thermal pressure, CPU, load, and none of Apple's heavy background jobs running), then samples the Mac every 2 s
while the model process runs: CPU and GPU use, load, memory, thermal pressure, other busy processes, and with
`--sensors` the die temperature, fans and system power (a command printing them, such as
`python3 scripts/bench_conditions.py macmon`; `--sensors-label` says in words where they come from, and is needed
unless the command is that built-in reader). result.json gets the block as a published set shows it
(bench_conditions.public: the date with no time of day, other busy processes as a count; never the ambient field a
recorder before 0.1.9 writes), and says whether the run was clean: a run that didn't start cool and idle, ran on
battery or in Low Power Mode, at a low scheduling priority, beside another logged-in account, or shared the Mac with
other busy processes or Apple's background jobs keeps its figures in the file, but its timed, energy and memory
figures don't go on the benchmarks page. OUT/conditions-full.json keeps the whole block and
OUT/conditions-series.csv every sample. `--no-conditions` records none, for a trial run; a run with fake models
records none either.

What it never does. It refuses a test home that is the account's home folder, holds it, or lies inside hayfind's own
state or profile folders, the uv, cache or config folders, ~/Library, ~/Documents, ~/Desktop, ~/Downloads or a folder
the home folder syncs (iCloud Drive, Google Drive, My Drive, Dropbox, OneDrive or Box), or anywhere below a folder in
the home folder that holds an index.db; and a test home that isn't empty, so each run needs a test home of its own.
It never sets a state folder outside the test home, loads no job into launchd and starts no hayfind server.

result.json (contract "hayfind-bench-belebele", version 2):
    run, fake_models, date (the UTC day the run ended), wall_s, machine{model, chip, memory_gb, macos, macos_build,
    arch}, hayfind{wheel_sha256, version}, dataset{repo, revision, licence, files{lang: sha256}, hashes_match,
    questions, passages, questions_sha256}, models{tier, embedder, embedder_tag, embedder_class, dtype, dim, reranker,
    reranker_tag, depth}, gpu_lock, vectors_sha256{lang: {passages, questions}},
    pairs[{pair, q_lang, p_lang, n, vectors{mrr, recall@1, recall@5}, reranked{...} or null, exact{...}, fused{...},
           drop{vectors{mrr, english_better, other_better, sign_p}, reranked{...} or null} or null,
           ranks{vectors[...], reranked[...] or null, exact[...], fused[...]}}],
    timings{gpu_wait_s, load_s, embed_s, rerank_load_s, rerank_s, model_process_s, peak_footprint_mb}, notes[],
    script_sha256,
    conditions{schema, recorder_version, machine, setup, start{date, gate}, idle_before, run, sensors, work, clean,
               not_clean, published} (bench_conditions.py's block, reduced; only a run that recorded them)

An exact or fused rank is null for a passage outside that list.

A pair's ranks are the rank of each question's passage, in the order of the questions' ids sorted (the SHA-256 of
that list is questions_sha256), so two runs compare question by question. In hayfind, wheel_sha256 is null, since
the run loads the package from --hayfind-src, not from a wheel, and version is the __version__ that package says.
script_sha256 is the SHA-256 of this script's own file as it ran, so a run says which version of the script made it.
The version goes up whenever a change to this script measures or judges differently, so runs of one version compare.

The published set. `combine` puts several runs' result.json files into one file, the one to attach to a Belebele
report: {"contract": "hayfind-bench-belebele-set", "version": 1, "runs": [result, ...]}, the runs in the order of
their labels, the keys sorted. Each input must be a finished run with real models on Belebele's published files
(contract "hayfind-bench-belebele", version 2, fake_models false, not failed, hashes_match "match"), every label
different, every run from the same Mac. It is refused if it names the account's home folder, any /Users/<name>/ path
(the Shared folder's too), a /Users/<name> with no slash after it other than the Shared folder, any other absolute
path or one from a home folder (~/...), an email address, the account's name, its full name or a word of it of four
letters or more, this Mac's host name, computer name or local host name, or a name given with --refuse, the names
matched as whole words in any letter case; if it holds a time of day (in what --label and --sensors-label gave, one
without seconds too); or if a run holds a "query", "text", "question" or "claim" key anywhere, since a result carries
counts and ranks only. A message names the input and what kind of string, never the string or where it is. `table`
reads set files and result files alike.

Exit codes: 0 done, 1 a check failed (a size, a hash, a count, a load check, a run or a set combine won't take),
2 usage, 3 refused (a test home, a lock folder or a --venv-python this script won't use, weights it won't clone into
the test home, or an out file that is there already), 5 the GPU lock stayed held.

Standard library only (the model process imports hayfind and numpy from hayfind's model environment); Python 3.9 and
later (the Mac's /usr/bin/python3 runs it).
"""
from __future__ import annotations

import argparse
import contextlib
import ast
import ctypes
import datetime as dt
import hashlib
import json
import math
import os
import platform
import pwd
import re
import shutil
import socket
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from fractions import Fraction
from pathlib import Path

SCRIPT_VERSION = 2


def _own_sha256():
    """The SHA-256 of this script's own file as it runs, or None where the file can't be read."""
    try:
        with open(os.path.abspath(__file__), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except (OSError, NameError):                # NameError: run from standard input, with no file
        return None


# Written into every result as script_sha256, so a run says which version of the script made it.
SCRIPT_SHA256 = _own_sha256()
CONTRACT = "hayfind-bench-belebele"
SET_CONTRACT, SET_VERSION = "hayfind-bench-belebele-set", 1       # combine's one published file of several runs
QUERY_TEXT_KEYS = ("query", "text", "question", "claim")         # what a run's result never holds
# A time of day, which a set never holds (bench_scifact.py's rule): a date with a clock time after it, a clock time
# with its seconds, or one with a zone.
TIME_OF_DAY = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}|(?<![\d:])\d{1,2}:\d{2}:\d{2}"
                         r"|(?<![\d:])\d{1,2}:\d{2} ?(?:UTC|GMT|[+-]\d{2}:?\d{2})(?![\d:])")
# A path a set never holds: an absolute one (a slash with something right after it, and nothing before it that makes it
# a part of a word or of a relative path, so "M1/16 GB", "BeIR/scifact" and "count / 4.5" are none), one from a home
# folder (~/x, ~name/x) or a file: address. SET_PLACES are the same on every Mac: /Users and its Shared folder, bare,
# and the command bench_conditions.py's words name.
SET_PATH = re.compile(r"(?<![\w.~/)-])/[^\s/][^\s'\"`]*|(?<![\w.~/):-])//+[^\s/]|(?<![\w.~/-])~(?:[A-Za-z_][\w.-]*)?/"
                      r"|\bfile:/", re.I)
SET_PLACES = ("/users", "/users/shared", "/bin/ps")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
# A clock time with neither seconds nor a zone ("14:05"), looked for only in the labels typed for a run: elsewhere it
# is a duration as often.
LABEL_TIME = re.compile(r"(?<![\d:])(?:[01]?\d|2[0-3]):[0-5]\d(?![\d:])")
NAME_MIN = 3                  # a name shorter than this is too common a word to refuse in a set
NAME_PART_MIN = 4             # a word of the full name shorter than this is refused only with the rest
USER_AGENT = "hayfind-bench/1"
REPO = "facebook/belebele"
COMMIT = "7899cdfa4e1e0d733fd77c848e2c273cb1d32be2"
LICENCE = "CC BY-SA 4.0"
URL = "https://huggingface.co/datasets/%s/resolve/%s/data/%s.jsonl"
# language -> (Belebele's file, its bytes and SHA-256 at COMMIT). The bytes are the hub API's at COMMIT (2026-11-17;
# nb 2026-11-29); the SHA-256 is of the files fetched at those sizes.
FILES = {
    "en": ("eng_Latn", 836071, "15af884c2b5994fdc71199e79d553a1864b08ce1b31894aa87f6be925a064a31"),
    "es": ("spa_Latn", 1000865, "04741f3bc179d9d21a71d5fc0fa3eb1873986d0bef1ad47fbbbb3f710428a5b9"),
    "th": ("tha_Thai", 3370632, "d668fa174428e09ed03b47028cb30f6fd0032017fc4b1b589c242f15bc8a73e3"),
    "hu": ("hun_Latn", 1165232, "9679eeac49aac68e6bcd9f11c89959fbcde04f023f6cc1faa32f66d5f7d664e4"),
    "de": ("deu_Latn", 965468, "ca04cfec5a865a803dfe70636b6f6c4696efbbfa66f4eb5e8cf89c86b0a74f09"),
    "nb": ("nob_Latn", 892129, "fa477a519acb33cedc06b07515bb0b8f80f5330eabd92cefa4a835f04930eaee"),
}
LANGS = ("en", "es", "th", "hu", "de", "nb")
EXPECT = {"questions": 900, "passages": 488}
# Every language over itself, then English questions over each other language's passages and the reverse.
DEFAULT_PAIRS = ",".join(["%s>%s" % (x, x) for x in LANGS]
                         + ["%s>%s" % p for x in LANGS[1:] for p in (("en", x), (x, "en"))])
BASE = ("en", "en")           # the pair every drop is measured from
RECALL_AT = (1, 5)
TOP = 50                      # each question's exact and vector lists that are fused: hayfind's server caps k at 50
PAUSE_S = 0.5
GPU_WAIT_S = 3600
COOL_WAIT_S = 5400.0          # the longest a run waits for a cool, idle Mac before it starts timing (--gate)
SENSORS_ENV = "BENCH_CONDITIONS_SENSORS"     # bench_conditions.py's own fallback for --sensors
EXIT_GPU_BUSY = 5
LABEL_PREFIX = "io.github.razorii.hayfindbench"
STATE_DIRS = ("run", "logs", "state")
OFFLINE_RULES = "\n".join([
    "(version 1)",
    "(allow default)",
    "(deny network*)",
    "(allow network* (local unix-socket))",
    "(allow network* (remote unix-socket))",
    '(deny network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))',
])


class Refused(Exception):
    """A test home, a lock folder or an out file this script won't use (exit 3)."""


class CheckFailed(Exception):
    """A size, a hash, a count or a step that didn't do what it must (exit 1)."""


class GpuBusy(Exception):
    """The GPU lock stayed held (exit 5)."""


def utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_day():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def say(msg):
    print("bench: %s" % msg, file=sys.stderr, flush=True)


def account_home():
    """The account's own home folder, from the password database: never $HOME, which a test home moves."""
    return pwd.getpwuid(os.getuid()).pw_dir


def sha256_file(path):
    h = hashlib.sha256()
    with open(str(path), "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path, data, mode=0o600):
    path = Path(path)
    tmp = path.with_name(".%s.%d.tmp" % (path.name, os.getpid()))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(str(tmp), str(path))


def read_json(path):
    with open(str(path), "r", encoding="utf-8") as f:
        return json.load(f)

# ------------------------------------------------------------------ the measures


def measures(ranks):
    """{mrr, recall@1, recall@5} of a list of ranks (1 is first), each rounded to 4 places. A rank of None, a
    passage outside an exact or fused list, counts 0 in each."""
    n = len(ranks)
    if not n:
        return {"mrr": None, "recall@1": None, "recall@5": None}
    out = {"mrr": round(sum(1.0 / r for r in ranks if r is not None) / n, 4)}
    for k in RECALL_AT:
        out["recall@%d" % k] = round(sum(1 for r in ranks if r is not None and r <= k) / float(n), 4)
    return out


def fuse(fast_ids, exact_ids, k=60):
    """The two lists fused by reciprocal rank fusion with equal weights: a document gets 1 / (k + its rank) from
    each list that holds it, ranks counted from 1, and the sums order the union of the two lists, the higher first;
    a tie goes to the better fast rank, then the better exact rank, then the smaller id (a document missing from a
    list ranks below every document in it). The sums are exact fractions, so no order depends on rounding. A new
    list; neither list given is changed."""
    score, fast_rank, exact_rank = {}, {}, {}
    for ranked, rank_of in ((fast_ids, fast_rank), (exact_ids, exact_rank)):
        for rank, d in enumerate(ranked, 1):
            rank_of[d] = rank
            score[d] = score.get(d, 0) + 1 / Fraction(k + rank)
    absent = len(fast_ids) + len(exact_ids) + 1
    return sorted(score, key=lambda d: (-score[d], fast_rank.get(d, absent), exact_rank.get(d, absent), d))


def rank_in(ranked, item):
    """`item`'s rank in the list `ranked` (1 is first), or None when the list doesn't hold it."""
    return ranked.index(item) + 1 if item in ranked else None


def sign_p(a, b):
    """The two-sided sign test's p for a questions one side ranked better and b the other (ties left out)."""
    n = a + b
    if n == 0:
        return 1.0
    k = min(a, b)
    tail = sum(math.comb(n, i) for i in range(k + 1))
    return min(1.0, (2 * tail) / (2 ** n))      # whole numbers divided as such: 2 ** n is past a float from 1024 on


def drop(base, ranks):
    """A pair's drop from the base pair on the same questions: base's MRR minus the pair's, how many questions the
    base ranked better and how many the pair did, and the sign test's p."""
    if len(base) != len(ranks) or not ranks:
        raise CheckFailed("a pair and English over English hold different questions")
    a = sum(1 for x, y in zip(base, ranks) if x < y)
    b = sum(1 for x, y in zip(base, ranks) if y < x)
    mrr = (sum(1.0 / x for x in base) - sum(1.0 / y for y in ranks)) / len(ranks)
    return {"mrr": round(mrr, 4), "english_better": a, "other_better": b, "sign_p": float("%.3g" % sign_p(a, b))}

# ------------------------------------------------------------------ the data


class FetchError(Exception):
    pass


def http_get(url, opener=None, tries=6, sleep=time.sleep):
    """The body at `url`: a generic User-Agent and no other header of ours; a retry with backoff (2 s, doubling,
    or the server's Retry-After) on 429, 5xx or a dropped connection; any other HTTP error at once."""
    op = opener or urllib.request.build_opener()
    delay = 2.0
    last = None
    for attempt in range(tries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with op.open(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 429 and not 500 <= e.code < 600:
                raise FetchError("%s: HTTP %d" % (url, e.code))
            last = "HTTP %d" % e.code
            ra = (e.headers.get("Retry-After") if e.headers is not None else None) or ""
            wait = float(ra) if ra.strip().isdigit() else delay
        except (urllib.error.URLError, OSError) as e:
            last = "%s: %s" % (type(e).__name__, e)
            wait = delay
        if attempt < tries - 1:
            sleep(min(wait, 120.0))
            delay *= 2
    raise FetchError("%s: gave up after %d tries (%s)" % (url, tries, last))


def file_of(data_dir, lang):
    return Path(data_dir) / ("%s.jsonl" % FILES[lang][0])


def fetch(data_dir, langs=LANGS, opener=None, sleep=time.sleep):
    """Download each language's file at COMMIT into `data_dir`, unless a file of the published size and SHA-256 is
    there; refuse one that differs (it is never kept). Writes MANIFEST.json and returns it."""
    d = Path(data_dir)
    d.mkdir(parents=True, exist_ok=True)
    files = {}
    for i, lang in enumerate(langs):
        name, size, sha = FILES[lang]
        p = file_of(d, lang)
        if not (p.is_file() and p.stat().st_size == size and sha256_file(p) == sha):
            if i:
                sleep(PAUSE_S)
            body = http_get(URL % (REPO, COMMIT, name), opener=opener, sleep=sleep)
            got = hashlib.sha256(body).hexdigest()
            if len(body) != size or got != sha:
                raise CheckFailed("%s.jsonl: %d bytes, SHA-256 %s; the published file is %d bytes, %s; not kept"
                                  % (name, len(body), got[:12], size, sha[:12]))
            part = p.with_name(p.name + ".part")
            with open(str(part), "wb") as f:
                f.write(body)
            os.replace(str(part), str(p))
            say("%s.jsonl: %d bytes, SHA-256 %s" % (name, size, sha[:12]))
        files[lang] = {"file": "%s.jsonl" % name, "bytes": size, "sha256": sha}
    man = {"repo": REPO, "revision": COMMIT, "licence": LICENCE, "files": files}
    write_json(d / "MANIFEST.json", man, mode=0o644)
    return man


def data_hashes(data_dir, langs):
    """({lang: the SHA-256 of its file}, "match" when every one is the published one, else "differ: <langs>")."""
    got, differ = {}, []
    for lang in langs:
        p = file_of(data_dir, lang)
        if not p.is_file():
            raise CheckFailed("%s isn't in the --data folder: run fetch first" % p.name)
        got[lang] = sha256_file(p)
        if got[lang] != FILES[lang][2]:
            differ.append(lang)
    return got, ("match" if not differ else "differ: %s" % ",".join(differ))


def read_rows(path):
    rows = []
    with open(str(path), "r", encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:
                raise CheckFailed("%s line %d isn't JSON" % (os.path.basename(str(path)), n))
            if not (isinstance(r, dict) and isinstance(r.get("link"), str) and isinstance(r.get("question"), str)
                    and isinstance(r.get("flores_passage"), str) and r.get("question_number") is not None):
                raise CheckFailed("%s line %d isn't a Belebele row" % (os.path.basename(str(path)), n))
            rows.append(r)
    return rows


def qid_of(row):
    return "%s#%s" % (row["link"], row["question_number"])


def pid_of(text):
    """A passage's id: the first 12 hex digits of the SHA-1 of its English text, so it has one id in every language."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def load_items(data_dir, langs, expect=True):
    """{"qids": sorted, "pids": sorted, "answers": [the index in pids of each question's passage],
    "q": {lang: [each question's text, in qids order]}, "p": {lang: [each passage's text, in pids order]}}.
    English is always read: it names the passages. Fails unless every language has English's questions over the
    same passages, and (with expect) unless that is Belebele's 900 questions over 488 passages."""
    langs = ["en"] + [x for x in langs if x != "en"]
    rows = {}
    for lang in langs:
        rs = {}
        for r in read_rows(file_of(data_dir, lang)):
            q = qid_of(r)
            if q in rs:
                raise CheckFailed("%s holds the question %s more than once" % (file_of(data_dir, lang).name, q))
            rs[q] = r
        rows[lang] = rs
    en = rows["en"]
    answer = {q: pid_of(r["flores_passage"]) for q, r in en.items()}
    qids = sorted(en)
    pids = sorted(set(answer.values()))
    at = {p: i for i, p in enumerate(pids)}
    out = {"qids": qids, "pids": pids, "answers": [at[answer[q]] for q in qids], "q": {}, "p": {}}
    for lang in langs:
        rs = rows[lang]
        if set(rs) != set(en):
            raise CheckFailed("%s: its questions aren't English's (%d differ)" % (lang, len(set(rs) ^ set(en))))
        passages = {}
        for q, r in rs.items():
            pid = answer[q]
            if pid in passages and passages[pid] != r["flores_passage"]:
                raise CheckFailed("%s: one passage has two different texts" % lang)
            passages[pid] = r["flores_passage"]
        out["q"][lang] = [rs[q]["question"] for q in qids]
        out["p"][lang] = [passages[p] for p in pids]
    if expect and (len(qids), len(pids)) != (EXPECT["questions"], EXPECT["passages"]):
        raise CheckFailed("expected %d questions over %d passages, found %d over %d"
                          % (EXPECT["questions"], EXPECT["passages"], len(qids), len(pids)))
    return out


def questions_sha256(qids):
    return hashlib.sha256("\n".join(qids).encode("utf-8")).hexdigest()


def parse_pairs(text):
    """[(questions' language, passages' language), ...] in the order given, each once, English over English
    first (every drop is measured from it, so it is added when missing)."""
    out = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"([a-z]{2})>([a-z]{2})", part)
        if not m or m.group(1) not in FILES or m.group(2) not in FILES:
            if ">" not in part:         # unquoted, `--pairs es>es,en>es` reaches the script as `es`: > is a redirect
                raise ValueError("%r isn't a pair such as en>es: in a shell, put the pairs in quotes, as in "
                                 "--pairs 'en>es', since a shell reads > as a redirect" % part)
            raise ValueError("%r isn't a pair of %s, such as en>es" % (part, ", ".join(LANGS)))
        if (m.group(1), m.group(2)) not in out:
            out.append((m.group(1), m.group(2)))
    if not out:
        raise ValueError("--pairs names no pair")
    return [BASE] + [p for p in out if p != BASE]

# ------------------------------------------------------------------ where it may run


def _inside(path, folder):
    path, folder = os.path.normpath(path), os.path.normpath(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def forbidden_places(home):
    """The folders a test home may never be in or be: hayfind's own state and profile folders, uv's, the caches and
    configs a test home gets its own copies of, and the folders macOS protects or syncs."""
    return [os.path.join(home, p) for p in (".hayfind", ".config", ".cache", ".local", "Library", "Documents",
                                            "Desktop", "Downloads", "iCloud Drive", "Google Drive", "My Drive",
                                            "Dropbox", "OneDrive", "Box")]


MARKER = ".bench-test-home.json"


def check_test_home(th, home=None):
    """Why the test home `th` can't be used (Refused), else its absolute, resolved path. Compared as written and
    resolved; a folder that exists must be empty, so every run has a test home of its own."""
    home = home or account_home()
    if not os.path.isabs(str(th)):
        raise Refused("the test home must be an absolute path")
    given = os.path.normpath(str(th))
    real = os.path.realpath(given)
    homes = {os.path.normpath(home), os.path.realpath(home)}
    for p in (given, real):
        for h in homes:
            if p == h or _inside(h, p):
                raise Refused("%s is the account's home folder or holds it" % th)
            for bad in forbidden_places(h):
                if _inside(p, bad):
                    raise Refused("%s lies in %s, which a test home never does" % (th, bad))
    up = os.path.dirname(real)
    while _inside(up, os.path.realpath(home)) and up != os.path.realpath(home):
        if os.path.lexists(os.path.join(up, "index.db")):
            raise Refused("%s lies inside a folder holding an index (%s)" % (th, up))
        up = os.path.dirname(up)
    if os.path.lexists(given) and not os.path.isdir(given):
        raise Refused("%s exists and isn't a folder" % th)
    if os.path.isdir(given) and os.listdir(given):
        raise Refused("%s isn't empty: give each run its own --test-home" % th)
    return real


def check_lock_dir(lock_dir, th, share):
    """None (the test home's own lock, <state>/run), or the lock folder a run shares with another hayfind:
    outside the test home only with `share`, and never a relative path."""
    if lock_dir is None:
        if share:
            raise Refused("--share-gpu-lock goes with --gpu-lock-dir")
        return None
    if not os.path.isabs(lock_dir):
        raise Refused("--gpu-lock-dir must be an absolute path")
    if share:                                    # another hayfind's: named as given, never looked into
        return os.path.normpath(lock_dir)
    if not _inside(os.path.realpath(lock_dir), os.path.realpath(th)):
        raise Refused("the GPU lock folder %s is another hayfind's: name it only with --share-gpu-lock, so the run "
                      "waits its turn there" % lock_dir)
    return os.path.normpath(lock_dir)


_LIBC = []


def clone_tree(src, dst):
    """An APFS clone of `src` (a file or a whole folder) at `dst`: clonefile(2), nothing read or written byte by
    byte; refused when it can't be cloned (another volume, not APFS), never copied instead."""
    if not _LIBC:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        libc.clonefile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
        libc.clonefile.restype = ctypes.c_int
        _LIBC.append(libc)
    Path(dst).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if _LIBC[0].clonefile(os.fsencode(str(src)), os.fsencode(str(dst)), 1) != 0:     # CLONE_NOFOLLOW
        err = ctypes.get_errno()
        raise Refused("can't clone %s (%s): a test home must be on the same APFS volume" % (src, os.strerror(err)))


def links_leaving(folder):
    """The symbolic links under `folder` that are absolute or resolve outside it."""
    folder = os.path.realpath(str(folder))
    bad = []
    for dp, dns, fns in os.walk(folder):
        for n in dns + fns:
            p = os.path.join(dp, n)
            if os.path.islink(p):
                t = os.readlink(p)
                if os.path.isabs(t) or not _inside(os.path.realpath(p), folder):
                    bad.append(os.path.relpath(p, folder))
    return bad


# The link huggingface_hub 2.x makes from a model folder's blobs/<etag> into the cache-wide store it keeps at
# <hub>/blobs/<2 hex>/<hash> (huggingface_hub/utils/_shared_blobs.py): exactly this relative text, the 2 hex digits
# the hash's first two.
STORE_LINK = re.compile(r"\.\./\.\./(blobs/([0-9a-f]{2})/([0-9a-f]{64}))")


def store_entry_of(folder, rel):
    """The store entry ("blobs/<2 hex>/<hash>", relative to the hub) the link at `rel` in the model folder `folder`
    ends at: its hops followed by their text inside the folder until one is the library's own link into the store
    (a blobs/<etag> of the folder whose text is STORE_LINK's). None when a hop is absolute, leaves the folder or
    goes through a link on the way, or the chain ends anywhere else."""
    for _ in range(40):
        parts = rel.split(os.sep)
        if any(os.path.islink(os.path.join(folder, *parts[:i])) for i in range(1, len(parts))):
            return None
        p = os.path.join(folder, rel)
        if not os.path.islink(p):
            return None
        text = os.readlink(p)
        m = STORE_LINK.fullmatch(text)
        if len(parts) == 2 and parts[0] == "blobs" and m and m.group(3).startswith(m.group(2)):
            return m.group(1)
        if os.path.isabs(text):
            return None
        rel = os.path.normpath(os.path.join(os.path.dirname(rel), text))
        if rel == os.pardir or rel.startswith(os.pardir + os.sep):
            return None
    return None


def clone_store_entry(hub, dst_hub, entry):
    """Clone the store's file at `entry` ("blobs/<2 hex>/<hash>") of the hub `hub` to the same place in `dst_hub`
    (clone_tree: an APFS clone, nothing written to the hub). True when it is cloned, was already, or isn't in the
    hub at all (the links to it then stay as the hub has them, leading to nothing); False, with nothing cloned,
    when a folder on the way is a link or the entry isn't a plain file, so no link in the hub is ever followed."""
    p = hub
    parts = entry.split("/")
    for i, part in enumerate(parts):
        p = os.path.join(p, part)
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            return True
        if not (stat.S_ISREG(st.st_mode) if i == len(parts) - 1 else stat.S_ISDIR(st.st_mode)):
            return False
    dst = os.path.join(dst_hub, entry)
    if not os.path.lexists(dst):
        clone_tree(p, dst)
    return True


def has_revision(folder, rev):
    """Whether the model folder `folder` holds a snapshot of exactly the revision `rev`: a folder of that name as
    written, in its letter case, so a volume that ignores case never takes another spelling for it, and a folder of
    its own, never a link to another revision's."""
    snaps = os.path.join(folder, "snapshots")
    try:
        return (bool(rev) and rev in os.listdir(snaps)
                and stat.S_ISDIR(os.lstat(os.path.join(snaps, rev)).st_mode))
    except OSError:
        return False


def default_hub():
    """The Hugging Face hub cache by the library's own rules (as hayfind's models.hub_cache reads it), with the
    account's home from the password database."""
    if os.environ.get("HF_HUB_CACHE"):
        return os.path.expanduser(os.environ["HF_HUB_CACHE"])
    if os.environ.get("HF_HOME"):
        return os.path.join(os.path.expanduser(os.environ["HF_HOME"]), "hub")
    return os.path.join(account_home(), ".cache", "huggingface", "hub")

# ------------------------------------------------------------------ the Mac


def _text(argv, timeout=20):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def machine():
    """The Mac by its model, chip, memory and macOS version only."""
    mem = _text(["/usr/sbin/sysctl", "-n", "hw.memsize"]).strip()
    return {"model": _text(["/usr/sbin/sysctl", "-n", "hw.model"]).strip() or None,
            "chip": _text(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]).strip() or None,
            "memory_gb": round(int(mem) / 2 ** 30) if mem.isdigit() else None,
            "macos": _text(["/usr/bin/sw_vers", "-productVersion"]).strip() or None,
            "macos_build": _text(["/usr/bin/sw_vers", "-buildVersion"]).strip() or None,
            "arch": platform.machine() or None}

# ------------------------------------------------------------------ hayfind, as the run finds it


def hayfind_version(src):
    """The __version__ the package in `src` says, or None."""
    try:
        text = (Path(src) / "hayfind" / "__init__.py").read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"""^__version__\s*=\s*["']([^"']+)["']""", text, re.M)
    return m.group(1) if m else None


def tier_models(src, tier, embedder=None):
    """(embedder, reranker or None, {model key: its download's repo and revision}) of `tier` as the package in
    `src` defines it (its tiers.json); `embedder` must be the tier's own or one it offers. ValueError otherwise."""
    try:
        data = json.loads((Path(src) / "hayfind" / "tiers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("no hayfind package in %s (its hayfind/tiers.json can't be read)" % src)
    tiers = {t.get("name"): t for t in data.get("tiers") or [] if isinstance(t, dict)}
    t = tiers.get(tier)
    if t is None or not t.get("embedder"):
        raise ValueError("tier %r isn't one with an embedder (%s)"
                         % (tier, ", ".join(sorted(n for n, x in tiers.items() if x.get("embedder")))))
    offered = [t["embedder"]] + list(t.get("embedder_options") or [])
    emb = embedder or t["embedder"]
    if emb not in offered:
        raise ValueError("tier %s runs %s, not %s" % (tier, " or ".join(offered), emb))
    rr = t.get("reranker") or None
    models = data.get("models") or {}
    repos = {}
    for key in (emb, rr):
        if key:
            dl = (models.get(key) or {}).get("download") or {}
            repos[key] = {"repo": dl.get("repo"), "revision": dl.get("revision")}
    return emb, rr, repos


def moved_from_of(src, key, repo):
    """The repository id `key`'s weights were cached under before the hub renamed it `repo`: the moved_from of its
    row in the package's hayfind/models.py (MODELS or RERANKERS, read as text with ast, never imported), only when
    that row's id is `repo`; else None."""
    try:
        tree = ast.parse((Path(src) / "hayfind" / "models.py").read_text(encoding="utf-8"))
    except (OSError, ValueError, SyntaxError):
        return None
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
                and any(isinstance(t, ast.Name) and t.id in ("MODELS", "RERANKERS") for t in node.targets)):
            continue
        for k, v in zip(node.value.keys, node.value.values):
            if isinstance(k, ast.Constant) and k.value == key and isinstance(v, ast.Call):
                kw = {x.arg: x.value.value for x in v.keywords
                      if x.arg and isinstance(x.value, ast.Constant) and isinstance(x.value.value, str)}
                if kw.get("id") == repo and kw.get("moved_from"):
                    return kw["moved_from"]
    return None


def make_profile(tier, embedder, reranker, lock_dir=None):
    """The model process's profile: the tier and its models, no root, every other source off, alerts to the
    built-in log, no job ever loaded, the zone UTC."""
    prof = {"contract": "profile", "contract_version": 1, "tier": tier,
            "models": {"embedder": embedder, "reranker": reranker}, "roots": [],
            "sources": {"claude_transcripts": False, "apple_notes": False, "apple_reminders": False},
            "notify": {"backend": "log"}, "launchd": {"label_prefix": LABEL_PREFIX},
            "schedule": {"policy": "off"}, "timezone": "UTC"}
    if lock_dir is not None:
        prof["gpu"] = {"lock_dir": lock_dir}
    return prof

# ------------------------------------------------------------------ the run


# ------------------------------------------------------------------ the conditions it ran under


def bench_conditions():
    """The vendored scripts/bench_conditions.py, loaded from beside this script when a run needs it, never at import:
    `combine` runs from a folder that holds this script alone (benchmark_results.py's check)."""
    import importlib.util

    path = Path(__file__).resolve().parent / "bench_conditions.py"
    if not path.is_file():
        raise CheckFailed("bench_conditions.py isn't beside this script: --no-conditions runs without it")
    spec = importlib.util.spec_from_file_location("bench_conditions", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def published_conditions(block):
    """bench_conditions.public() of a conditions block, as result.json holds it, without the ambient and
    ambient_failure fields: a recorder before 0.1.9 writes them in every block ("not recorded" when nothing read the
    room), and no run file of hayfind's holds anything about the room a run was made in."""
    out = bench_conditions().public(block)
    for k in ("ambient", "ambient_failure"):
        out.pop(k, None)
    return out


class Run(object):
    def __init__(self, a):
        self.a = a
        self.home = account_home()
        self.th = check_test_home(a.test_home, self.home)
        self.out = Path(a.out)
        self.logs = self.out / "logs"
        self.lock_dir = check_lock_dir(a.gpu_lock_dir, self.th, a.share_gpu_lock)
        self.state = os.path.join(self.th, ".hayfind")
        self.profile_path = os.path.join(self.th, ".config", "hayfind", "profile.json")
        self.work = os.path.join(self.th, "work")
        self.t0 = time.monotonic()
        self.notes = []
        self.pairs = parse_pairs(a.pairs)
        self.src = os.path.abspath(a.hayfind_src)
        self.embedder, self.reranker, self.repos = tier_models(self.src, a.tier, a.embedder)
        if not os.path.isabs(a.venv_python):
            raise Refused("--venv-python must be an absolute path")

    def env(self):
        """The model process's environment: built from nothing, HOME the test home."""
        e = {"HOME": self.th, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "TMPDIR": os.path.join(self.th, "tmp") + "/", "HAYFIND_HOME": self.state,
             "HAYFIND_PROFILE": self.profile_path, "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_NO_LAUNCHD": "1",
             "PYTHONUNBUFFERED": "1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
             "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1", "ORT_DISABLE_TELEMETRY": "1"}
        if self.a.fake_models:
            e["HAYFIND_FAKE_MODELS"] = "1"
        return e

    def make_home(self):
        """The test home, made only if it is still empty: before anything is written to it or to --out."""
        if os.path.isdir(self.th) and os.listdir(self.th):
            raise Refused("%s isn't empty: give each run its own --test-home" % self.a.test_home)
        os.makedirs(self.th, mode=0o700, exist_ok=True)
        os.chmod(self.th, 0o700)
        write_json(os.path.join(self.th, MARKER), {"made_by": "scripts/bench_belebele.py", "label": self.a.label})
        for d in [os.path.join(self.th, "tmp"), self.work, self.state] + [os.path.join(self.state, x)
                                                                          for x in STATE_DIRS]:
            os.makedirs(d, mode=0o700, exist_ok=True)
        cfg = os.path.dirname(self.profile_path)
        os.makedirs(cfg, mode=0o700, exist_ok=True)
        for p in (os.path.dirname(cfg), cfg):
            os.chmod(p, 0o700)
        write_json(self.profile_path, make_profile(self.a.tier, self.embedder, self.reranker, self.lock_dir))

    def clone_weights(self):
        """The models' folders of the hub cache, cloned into the test home's own (real models only). A model whose
        pinned revision is only in the folder of the name its repository moved from (moved_from_of) is cloned
        from there under the pinned name, that folder taken only when it holds that exact revision (has_revision,
        as for the pinned name's own folder). Where huggingface_hub 2.x keeps the weights in its cache-wide store,
        each file a model folder's links end at there (store_entry_of) is cloned to the same place in the test
        home's hub, the links left as the cache has them. Refused: any other link out of a model folder, a store
        reached through a link, and any link in the test home's hub that is absolute or leads out of it."""
        hub = self.a.hub or default_hub()
        real_hub = os.path.realpath(hub)
        dst_hub = os.path.join(self.th, ".cache", "huggingface", "hub")
        for key, r in sorted(self.repos.items()):
            if not r.get("repo"):
                raise CheckFailed("hayfind's tiers.json names no download for %s" % key)
            name = "models--" + r["repo"].replace("/", "--")
            src = os.path.join(hub, name)
            if not has_revision(src, r["revision"]):
                old = moved_from_of(self.src, key, r["repo"])
                old_src = os.path.join(hub, "models--" + old.replace("/", "--")) if old else None
                if not (old_src and has_revision(old_src, r["revision"])):
                    raise CheckFailed("%s's pinned weights aren't in %s: `hayfind setup --models` downloads them"
                                      % (key, hub))
                src = old_src
            dst = os.path.join(dst_hub, name)
            clone_tree(src, dst)
            ends = {rel: store_entry_of(dst, rel) for rel in links_leaving(dst)}
            if None not in ends.values():
                placed = {e: clone_store_entry(real_hub, dst_hub, e) for e in sorted(set(ends.values()))}
                ends = {rel: (e if placed[e] else None) for rel, e in ends.items()}
            bad = sum(1 for e in ends.values() if e is None) or len(links_leaving(dst_hub))
            if bad:
                raise Refused("%d links in the clone of %s lead out of it" % (bad, key))

    def model_process(self, spec_path, ranks_path):
        """Run the model process: this script's _worker on hayfind's model Python, under the offline sandbox unless
        --no-sandbox; its output to logs/model-process.log. Its exit code."""
        argv = [self.a.venv_python, "-I", "-B", os.path.abspath(__file__), "_worker", "--spec", spec_path,
                "--hayfind-src", self.src, "--out", ranks_path]
        full = (["/usr/bin/sandbox-exec", "-p", OFFLINE_RULES] if self.a.sandbox else []) + argv
        self.logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        log = self.logs / "model-process.log"
        with open(str(log), "w", encoding="utf-8") as f:
            f.write("$ %s\n" % " ".join(argv))
            f.flush()
            p = subprocess.run(full, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, env=self.env(),
                               cwd=self.th)
            f.write("exit %d\n" % p.returncode)
        return p.returncode

    def recorder(self):
        """The conditions recorder for this run (bench_conditions.Recorder), or None: with --no-conditions, with fake
        models (their timings mean nothing), or when the caller built the options without these flags. The model
        process is this script's child, so its tree is the run's. Its readers are tried once first."""
        a = self.a
        if getattr(a, "no_conditions", True) or a.fake_models:
            return None
        return self.make_recorder()

    def make_recorder(self):
        """The recorder itself, from the options' --sensors and --sensors-label."""
        a = self.a
        bc = bench_conditions()
        sensors = getattr(a, "sensors", None) or os.environ.get(SENSORS_ENV) or None
        label = getattr(a, "sensors_label", None)
        if sensors and not label and not bc._builtin_macmon(sensors):
            raise CheckFailed("--sensors needs --sensors-label: the words the run file says its temperatures came "
                              "from (the command itself can name a path)")
        rec = bc.Recorder(interval=2, sensors=sensors, sensors_label=label,
                          series=str(self.out / "conditions-series.csv"))
        problems = rec.probe()
        if problems:
            raise CheckFailed("the conditions readers: " + "; ".join(problems))
        return rec

    def run(self):
        a = self.a
        langs = sorted({x for pair in self.pairs for x in pair} | {"en"}, key=LANGS.index)
        got, hashes = data_hashes(a.data, langs)
        if hashes != "match" and not a.accept_other_data:
            raise CheckFailed("the data's hashes aren't the published ones (%s): --accept-other-data runs anyway"
                              % hashes)
        items = load_items(a.data, langs, expect=not a.accept_other_data)
        if (self.out / "result.json").exists():
            raise Refused("%s holds a result already: give each run its own --out" % self.out)
        self.make_home()
        self.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        result = {"contract": CONTRACT, "version": SCRIPT_VERSION, "run": a.label, "fake_models": bool(a.fake_models),
                  "machine": machine(), "notes": self.notes, "script_sha256": SCRIPT_SHA256,
                  "hayfind": {"wheel_sha256": None, "version": hayfind_version(self.src)},
                  "dataset": {"repo": REPO, "revision": COMMIT, "licence": LICENCE, "files": got,
                              "hashes_match": hashes, "questions": len(items["qids"]),
                              "passages": len(items["pids"]), "questions_sha256": questions_sha256(items["qids"])},
                  "models": {"tier": a.tier, "embedder": self.embedder, "reranker": self.reranker},
                  "gpu_lock": "shared" if self.lock_dir and not _inside(self.lock_dir, self.th)
                  else "the test home's own"}
        try:
            if not a.fake_models:
                self.clone_weights()
            spec = {"embedder": self.embedder, "reranker": self.reranker, "pairs": [list(p) for p in self.pairs],
                    "answers": items["answers"], "n_passages": len(items["pids"]),
                    "questions": {x: items["q"][x] for x in sorted({q for q, _p in self.pairs})},
                    "passages": {x: items["p"][x] for x in sorted({p for _q, p in self.pairs})}}
            spec_path = os.path.join(self.work, "spec.json")
            ranks_path = os.path.join(self.work, "ranks.json")
            write_json(spec_path, spec)
            rec = self.recorder()
            if rec is not None:
                rec.wait_until_cool(max_wait=getattr(a, "gate", COOL_WAIT_S))
            with rec if rec is not None else contextlib.nullcontext():
                rc = self.model_process(spec_path, ranks_path)
            if rec is not None:
                block = rec.result(work={"questions": len(items["qids"]) * len(self.pairs)})
                write_json(self.out / "conditions-full.json", block)
                result["conditions"] = published_conditions(block)
            if rc == EXIT_GPU_BUSY:
                raise GpuBusy("the GPU lock stayed held for %d s" % GPU_WAIT_S)
            if rc != 0:
                raise CheckFailed("the model process exited %d (logs/model-process.log says why)" % rc)
            got_ranks = read_json(ranks_path)
            self.fill(result, got_ranks, len(items["qids"]), len(items["pids"]))
        except BaseException as e:                  # what was known before the failure, for the record
            result["failed"] = "%s: %s" % (type(e).__name__, e)
            try:                                    # path-free, so finish's check takes it whatever the failure named
                self.finish(path_free_all(result, self.places()), "result-failed.json")
            except (OSError, CheckFailed):
                pass
            raise
        finally:
            shutil.rmtree(self.work, ignore_errors=True)        # the texts given to the model process
        return self.finish(result)

    def fill(self, result, got, n_q, n_p):
        """The measures, from the model process's ranks."""
        result["models"].update({"embedder_tag": got.get("embedder_tag"), "reranker_tag": got.get("reranker_tag"),
                                 "dtype": got.get("dtype"), "dim": got.get("dim"), "depth": got.get("depth"),
                                 "embedder_class": got.get("embedder_class")})
        result["vectors_sha256"] = got.get("vectors_sha256")
        result["timings"] = {k: got.get(k) for k in ("gpu_wait_s", "load_s", "embed_s", "rerank_load_s", "rerank_s",
                                                     "model_process_s", "peak_footprint_mb")}
        ranks = got.get("ranks") or {}
        base_name = "%s>%s" % BASE
        pairs = []
        for q, p in self.pairs:
            name = "%s>%s" % (q, p)
            r = ranks.get(name) or {}
            modes = {}
            for mode in ("vectors", "reranked", "exact", "fused"):
                xs = r.get(mode)
                if xs is None and (mode == "reranked" and not self.reranker):
                    modes[mode] = None
                    continue
                listed = mode in ("exact", "fused")          # a top-50 list, or two fused: a passage may be outside
                last = min(n_p, {"exact": TOP, "fused": 2 * TOP}.get(mode, n_p))
                if not (isinstance(xs, list) and len(xs) == n_q
                        and all((x is None and listed) or (isinstance(x, int) and not isinstance(x, bool)
                                                            and 1 <= x <= last) for x in xs)):
                    raise CheckFailed("the model process gave no %s ranks for %s" % (mode, name))
                modes[mode] = xs
            entry = {"pair": name, "q_lang": q, "p_lang": p, "n": n_q,
                     "vectors": measures(modes["vectors"]),
                     "reranked": measures(modes["reranked"]) if modes["reranked"] is not None else None,
                     "exact": measures(modes["exact"]), "fused": measures(modes["fused"]),
                     "ranks": modes, "drop": None}
            pairs.append(entry)
        base = pairs[0]
        assert base["pair"] == base_name
        for e in pairs[1:]:
            e["drop"] = {"vectors": drop(base["ranks"]["vectors"], e["ranks"]["vectors"]),
                         "reranked": drop(base["ranks"]["reranked"], e["ranks"]["reranked"])
                         if e["ranks"]["reranked"] is not None else None}
        result["pairs"] = pairs

    def places(self):
        """Every folder and file this run was given or made, as given and resolved: what path_free cuts first."""
        a = self.a
        given = [p for p in (self.home, self.th, a.test_home, str(self.out), a.hub or default_hub(), self.src,
                             a.venv_python, a.data, self.lock_dir) if p]
        return [os.path.abspath(str(p)) for p in given] + [os.path.realpath(str(p)) for p in given]

    def finish(self, result, name="result.json"):
        result["date"] = utc_day()
        result["wall_s"] = round(time.monotonic() - self.t0, 1)
        write_result(self.out / name, result, [self.home, self.th, os.path.realpath(self.th)])
        return result

# ------------------------------------------------------------------ the model process (hayfind's model Python)


def vectors_sha256(P, Q):
    """{lang: {"passages", "questions"}}: the SHA-256 of each language's vectors as little-endian float32, the
    passages in their ids' order and the questions in theirs, so two runs compare bit for bit; None for a side the
    pairs don't embed."""
    import numpy as np

    def sha(X):
        return hashlib.sha256(np.ascontiguousarray(X, dtype="<f4").tobytes()).hexdigest()
    return {lang: {"passages": sha(P[lang]) if lang in P else None, "questions": sha(Q[lang]) if lang in Q else None}
            for lang in sorted(set(P) | set(Q))}


def loaded_class(emb):
    """The module and name of the class that holds the embedder's weights: for a SentenceTransformer, its first
    module's model (`model`, or `auto_model` before Sentence Transformers 6), else that module; for another
    embedder (hayfind's stand-in models), its own class."""
    st = getattr(emb, "model", None)
    inner = emb
    if st is not None:
        first = st[0]
        inner = getattr(first, "model", None)
        if inner is None:
            inner = getattr(first, "auto_model", None)
        if inner is None:
            inner = first
    return "%s.%s" % (type(inner).__module__, type(inner).__qualname__)


def exact_lists(spec, folder):
    """{pair: each question's exact list}: hayfind's exact search (exact.exact_groups with every source in scope,
    as the server's exact mode asks it for its top 50) of each question over the pair's passages, the passages'
    indices, best first, at most TOP. It searches an index with hayfind's own schema, one per passage language, made
    in `folder`: one document of one chunk per passage, in their ids' order, the chunk the passage's text and its
    FTS row C.fts_text of it, as collect writes them; each document's content hash is its own id, so no two fold."""
    import sqlite3
    from hayfind import common as C
    from hayfind import exact as X
    from hayfind import schema as SC
    out = {}
    for p in sorted(spec["passages"]):
        db = sqlite3.connect(os.path.join(folder, "exact-%s.db" % p))
        try:
            SC.on_open(db, False)
            now, at = C.now_iso(), {}
            for i, text in enumerate(spec["passages"][p]):
                doc_id = "file:%d" % i
                at[doc_id] = i
                db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash,"
                           " source_key, state, first_seen, last_seen, n_chunks, extra)"
                           " VALUES (?, 'file', '', NULL, ?, NULL, ?, ?, ?, 'live', ?, ?, 1, '{}')",
                           (doc_id, now, str(i), doc_id, doc_id, now, now))
                cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash, redactions)"
                                 " VALUES (?, 0, NULL, NULL, ?, ?, 0)", (doc_id, text, C.sha256_text(text)))
                db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(text)))
            db.commit()
            scope = C.Scope()
            for q, pp in spec["pairs"]:
                if pp == p:
                    out["%s>%s" % (q, p)] = [
                        [at[g["rep"]] for g in X.exact_groups(db, C.nfc(question).strip(), scope, n=TOP)[0]]
                        for question in spec["questions"][q]]
        finally:
            db.close()
    return out


def worker(spec_path, src, out_path):
    """Embed, rank and rerank with hayfind's own loaders, holding hayfind's GPU lock as a benchmark; then, the lock
    let go, rank each question with hayfind's exact search (exact_lists) and fuse each question's two top-50 lists;
    write the ranks, the vectors' hashes and the loaded class to `out_path`. Runs on hayfind's model Python with
    `src` (the folder holding the hayfind package) first on sys.path. Returns the exit code."""
    t_start = time.monotonic()
    sys.path.insert(0, os.path.abspath(src))
    import numpy as np
    from hayfind import common as C
    from hayfind import gpu as G
    from hayfind import models as M
    spec = read_json(spec_path)
    key, rr_key = spec["embedder"], spec["reranker"]
    if M.MAIN != key or M.RERANK != rr_key:
        say("the profile selects %s and %s, not %s and %s" % (M.MAIN, M.RERANK, key, rr_key))
        return 1
    lock = G.GpuLock("bench", [M.model_tag(key)] + ([M.model_tag(rr_key)] if rr_key else []))
    t0 = time.monotonic()
    if not lock.acquire(wait_s=GPU_WAIT_S):
        say("the GPU lock stayed held for %d s" % GPU_WAIT_S)
        return EXIT_GPU_BUSY
    out = {"gpu_wait_s": round(time.monotonic() - t0, 1), "depth": int(C.DEPTH), "reranker_tag": None,
           "rerank_load_s": None, "rerank_s": None}
    try:
        emb = M.load_embedder(key)
        ok, scores = M.sanity(emb)
        if not ok:
            say("%s failed hayfind's load check: %s" % (key, json.dumps(scores)))
            return 1
        lock_row = emb.lock_row()
        out.update({"embedder_tag": M.model_tag(key), "dtype": lock_row.get("dtype"), "dim": int(emb.dim),
                    "load_s": round(float(emb.load_s), 1)})
        t0 = time.monotonic()
        P, Q = {}, {}
        for lang in sorted(spec["passages"]):
            texts = spec["passages"][lang]
            order = sorted(range(len(texts)), key=lambda i: (len(texts[i]), i))      # shortest first, as embed
            v = emb.encode_docs([texts[i] for i in order])
            if v.shape[0] != len(texts):
                say("%s: %d vectors for %d passages" % (lang, v.shape[0], len(texts)))
                return 1
            m = np.zeros_like(v)
            m[order] = v
            P[lang] = m
            say("%s: %d passages embedded" % (lang, len(texts)))
        for lang in sorted(spec["questions"]):
            Q[lang] = emb.encode_queries(spec["questions"][lang])
            say("%s: %d questions embedded" % (lang, len(spec["questions"][lang])))
        out["embed_s"] = round(time.monotonic() - t0, 1)
        out["vectors_sha256"] = vectors_sha256(P, Q)
        out["embedder_class"] = loaded_class(emb)
        emb.unload()
        answers = spec["answers"]
        depth = int(C.DEPTH)
        idx = np.arange(int(spec["n_passages"]))
        ranks, heads, tops = {}, {}, {}
        for q, p in spec["pairs"]:
            name = "%s>%s" % (q, p)
            S = Q[q] @ P[p].T
            vec, head, top = [], [], []
            for i in range(S.shape[0]):
                order = np.lexsort((idx, -S[i]))            # by score, the passage's id order on a tie
                vec.append(int(np.flatnonzero(order == answers[i])[0]) + 1)
                head.append([int(j) for j in order[:depth]])
                top.append([int(j) for j in order[:TOP]])
            ranks[name] = {"vectors": vec, "reranked": None}
            heads[name] = head
            tops[name] = top
        if rr_key:
            rr = M.load_reranker(rr_key)
            ok, rows = M.rsanity(rr)
            if not ok:
                say("%s failed hayfind's load check: %s" % (rr_key, json.dumps(rows)))
                return 1
            out.update({"reranker_tag": M.model_tag(rr_key), "rerank_load_s": round(float(rr.load_s), 1)})
            t0 = time.monotonic()
            for q, p in spec["pairs"]:
                name = "%s>%s" % (q, p)
                texts, qtexts, got = spec["passages"][p], spec["questions"][q], []
                for i, head in enumerate(heads[name]):
                    s = rr.score(qtexts[i], [texts[j][:C.RR_CHARS] for j in head])
                    new = [head[k] for k in sorted(range(len(head)), key=lambda k: (-s[k], k))]
                    got.append(new.index(answers[i]) + 1 if answers[i] in new else ranks[name]["vectors"][i])
                ranks[name]["reranked"] = got
                say("%s: reranked" % name)
            out["rerank_s"] = round(time.monotonic() - t0, 1)
            rr.unload()
    finally:
        lock.release()
    lists = exact_lists(spec, os.path.dirname(os.path.abspath(spec_path)))     # no model: after the lock
    for q, p in spec["pairs"]:
        name = "%s>%s" % (q, p)
        ranks[name]["exact"] = [rank_in(hits, answers[i]) for i, hits in enumerate(lists[name])]
        ranks[name]["fused"] = [rank_in(fuse(tops[name][i], hits), answers[i]) for i, hits in enumerate(lists[name])]
    peak = M.footprint_mb()[1]
    out["peak_footprint_mb"] = round(peak, 1) if peak is not None else None
    out["model_process_s"] = round(time.monotonic() - t_start, 1)
    out["ranks"] = ranks
    write_json(out_path, out)
    return 0

# ------------------------------------------------------------------ privacy


def private_strings(text, forbidden):
    """Which of `forbidden` (the account's home, the test home) appear in `text`, and whether a home folder path
    does: a result names none of them."""
    found = [s for s in forbidden if s and s in text]
    if re.search(r"/Users/[^/\s\"]+/", text):
        found.append("a /Users/<name>/ path")
    return found


# An absolute path where a message names one: a slash after no letter, digit, dot, dash, tilde or slash, and all that
# follows it up to a space or a quote.
ABS_PATH = re.compile(r"(?<![\w.~/-])/[^\s'\"`]*")
PATH_END = ":,;.)]}"            # what a message may put right after a path, kept after its last part


def path_free(text, places=()):
    """`text` with each path in it cut to its last part, the way this script names a file in what it writes (by its
    name, never where it is), and the account's home folder itself to ~: first each of `places` with what follows it
    (so one whose name holds a space is cut whole), then any other absolute path and any /Users/<name> path. Again
    until nothing changes, since each cut makes the text shorter; so no place and no /Users/<name>/ path is left."""
    homes = {os.path.normpath(account_home()), os.path.realpath(account_home())}

    def last(m):
        whole = m.group(0)
        path = whole.rstrip(PATH_END)
        p = path.rstrip("/")
        return ("~" if p in homes else (os.path.basename(p) or path)) + whole[len(path):]

    roots = sorted({os.path.normpath(str(x)) for x in places if x and os.path.isabs(str(x))} - {os.sep},
                   key=len, reverse=True)
    for _ in range(1000):
        before = text
        for root in roots:
            text = re.sub(re.escape(root) + r"[^\s'\"`]*", last, text)
        text = ABS_PATH.sub(last, text)
        text = re.sub(r"/Users/[^\s'\"`]*", last, text)
        if text == before:
            break
    return text


def path_free_all(obj, places=()):
    """A copy of `obj` (a run's record) with path_free applied to every string in it."""
    if isinstance(obj, str):
        return path_free(obj, places)
    if isinstance(obj, dict):
        return {k: path_free_all(v, places) for k, v in obj.items()}
    if isinstance(obj, list):
        return [path_free_all(v, places) for v in obj]
    return obj


def write_result(path, result, forbidden):
    text = json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True)
    bad = private_strings(text, forbidden)
    if bad:
        raise CheckFailed("the result names %d private strings (a path or the account); not written" % len(bad))
    write_json(path, result)


def names_of(account, full_name, hosts):
    """The names a published set must not hold, from an account's name, its full name (whole, and each run of
    letters in it of NAME_PART_MIN or more on its own) and a Mac's names (each as given, and its first label)."""
    full_name = (full_name or "").strip()
    names = [account, full_name] + [w for w in re.findall(r"[^\W\d_]+", full_name) if len(w) >= NAME_PART_MIN]
    for h in hosts:
        h = (h or "").strip()
        names += [h, h.split(".")[0]]
    return [n for n in dict.fromkeys(n.strip() for n in names if n) if n]


def own_names():
    """names_of the account running this and this Mac (its host name, computer name and local host name)."""
    try:
        pw = pwd.getpwuid(os.getuid())
        account, full_name = pw.pw_name, (pw.pw_gecos or "").split(",")[0]
    except KeyError:
        account, full_name = "", ""
    try:
        host = socket.gethostname()
    except OSError:
        host = ""
    return names_of(account, full_name, [host] + [_text(["/usr/sbin/scutil", "--get", k], timeout=5)
                                                  for k in ("ComputerName", "LocalHostName")])


def private_names(text, names):
    """Which of `names` appear in `text` as whole words, in any letter case. A name shorter than NAME_MIN, or the
    generic "localhost", is too common a word to look for."""
    found = []
    for n in names:
        n = (n or "").strip()
        if len(n) < NAME_MIN or n.lower() == "localhost":
            continue
        if re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(n), text, re.I):
            found.append(n)
    return found


def user_folders(text):
    """Whether `text` names a folder in /Users other than Shared, with or without a slash after it."""
    return any(m.rstrip(".").lower() != "shared"
               for m in re.findall(r"/Users/([^/\s\"'`$<>{}()\[\],;:*|\\]+)", text, re.I))


def strings_in(obj):
    """Every string in `obj`, its keys included."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            for s in strings_in(v):
                yield s
    elif isinstance(obj, list):
        for v in obj:
            for s in strings_in(v):
                yield s
    elif isinstance(obj, str):
        yield obj


def set_paths(s):
    """Whether the string `s` names a path (SET_PATH) other than one of SET_PLACES."""
    return any(m.rstrip(":,;.)]}").lower() not in SET_PLACES for m in SET_PATH.findall(s))


def typed_labels(doc):
    """The labels typed for a run (--label, --sensors-label) in `doc`, a run's result or a set."""
    runs = doc["runs"] if isinstance(doc, dict) and isinstance(doc.get("runs"), list) else [doc]
    for r in runs:
        if isinstance(r, dict):
            conditions = r.get("conditions") if isinstance(r.get("conditions"), dict) else {}
            sensors = conditions.get("sensors") if isinstance(conditions.get("sensors"), dict) else {}
            for s in strings_in([r.get("run"), sensors.get("source")]):
                yield s


def set_private_strings(doc, home, names):
    """What kinds of private string `doc` (a run's result or a set) holds in any value or key: "a path" (the account's
    home folder, any /Users/<name>, or set_paths), "a name" (one of `names`, by private_names), "an email address"
    (EMAIL) and "a time of day" (TIME_OF_DAY, and in typed_labels LABEL_TIME too). Never the strings themselves."""
    text = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True)
    kinds = []
    if (private_strings(text, [home, os.path.realpath(home)]) or user_folders(text)
            or any(set_paths(s) for s in strings_in(doc))):
        kinds.append("a path")
    if private_names(text, names):
        kinds.append("a name (the account's, a host's or one given with --refuse)")
    if EMAIL.search(text):
        kinds.append("an email address")
    if TIME_OF_DAY.search(text) or any(LABEL_TIME.search(s) for s in typed_labels(doc)):
        kinds.append("a time of day")
    return kinds


def query_text_places(obj):
    """The keys under which `obj` holds what could be a question's text: a key in QUERY_TEXT_KEYS anywhere."""
    out = []
    if isinstance(obj, dict):
        for k in sorted(obj, key=str):
            if k in QUERY_TEXT_KEYS:
                out.append(k)
            out += query_text_places(obj[k])
    elif isinstance(obj, list):
        for v in obj:
            out += query_text_places(v)
    return out

# ------------------------------------------------------------------ the published set


def check_run_result(result, name):
    """Why `result` (read from the file `name`) can't go into a published set (CheckFailed), else its label."""
    if not isinstance(result, dict):
        raise CheckFailed("%s isn't a run's result (not a JSON object)" % name)
    if result.get("contract") != CONTRACT:
        raise CheckFailed("%s isn't a run's result: its contract is %s, not %s"
                          % (name, json.dumps(result.get("contract")), CONTRACT))
    v = result.get("version")
    if not isinstance(v, int) or isinstance(v, bool) or v != SCRIPT_VERSION:
        raise CheckFailed("%s is version %s of the result, not %d" % (name, json.dumps(v), SCRIPT_VERSION))
    if result.get("fake_models") is not False:
        raise CheckFailed("%s is a run with fake models (or doesn't say): its numbers mean nothing" % name)
    if "failed" in result:
        raise CheckFailed("%s is a run that failed" % name)
    dataset = result.get("dataset") if isinstance(result.get("dataset"), dict) else {}
    if dataset.get("hashes_match") != "match":
        raise CheckFailed("%s ran on other data than Belebele's published files" % name)
    label = result.get("run")
    if not isinstance(label, str) or not label.strip():
        raise CheckFailed("%s has no run label" % name)
    places = query_text_places(result)
    if places:
        keys = sorted(set(places))
        raise CheckFailed("%s holds what could be a question's text, at %d place%s, under the key%s %s"
                          % (name, len(places), "" if len(places) == 1 else "s", "" if len(keys) == 1 else "s",
                             " and ".join('"%s"' % k for k in keys)))
    return label


def mac_of(result):
    m = result.get("machine") if isinstance(result.get("machine"), dict) else {}
    return json.dumps([m.get("model"), m.get("chip"), m.get("memory_gb")])


def combine(paths, out, refuse=(), home=None, names=None):
    """Write the runs in `paths` (result.json files) to `out` as one set: {"contract": SET_CONTRACT, "version":
    SET_VERSION, "runs": [...]}, the runs in label order, the keys sorted. `home` and `names` default to the
    account's home folder and own_names(); `refuse` adds names. Each input's private strings are looked for first,
    so no later message can repeat one. Returns the labels written."""
    home = home or account_home()
    names = list(own_names() if names is None else names) + list(refuse)
    out = Path(out)
    if os.path.lexists(str(out)):
        raise Refused("%s is there already: a set is never written over a file" % out.name)
    if not out.parent.is_dir():
        raise CheckFailed("the folder for %s isn't there" % out.name)
    if not paths:
        raise CheckFailed("give the result.json files to combine")
    runs, labels = [], {}
    for p in paths:
        name = os.path.basename(os.path.dirname(os.path.abspath(str(p)))) + "/" + os.path.basename(str(p))
        try:
            text = Path(p).read_text(encoding="utf-8")
            result = json.loads(text)
        except (OSError, ValueError) as e:
            raise CheckFailed("%s can't be read as JSON (%s)" % (name, type(e).__name__))
        kinds = set_private_strings(result, home, names)
        if kinds:
            raise CheckFailed("%s names %s; not combined" % (name, " and ".join(kinds)))
        label = check_run_result(result, name)
        if label in labels:
            raise CheckFailed("%s and %s are both labelled %s" % (labels[label], name, label))
        labels[label] = name
        runs.append(result)
    if len({mac_of(r) for r in runs}) > 1:
        raise CheckFailed("the runs come from more than one Mac: give combine the runs of one Mac")
    runs.sort(key=lambda r: r["run"])
    doc = {"contract": SET_CONTRACT, "version": SET_VERSION, "runs": runs}
    kinds = set_private_strings(doc, home, names)
    if kinds:
        raise CheckFailed("the set names %s; not written" % " and ".join(kinds))
    write_json(out, doc, mode=0o644)
    return [r["run"] for r in runs]


def load_results(paths):
    """The runs in `paths`, in the order given: a result.json file is one run, a set file its runs in its order."""
    out = []
    for p in paths:
        doc = json.loads(Path(p).read_text(encoding="utf-8"))
        if isinstance(doc, dict) and doc.get("contract") == SET_CONTRACT:
            v = doc.get("version")
            if (not isinstance(v, int) or isinstance(v, bool) or v != SET_VERSION
                    or not isinstance(doc.get("runs"), list)):
                raise CheckFailed("%s is a set of another version (%s), or holds no runs"
                                  % (os.path.basename(str(p)), json.dumps(doc.get("version"))))
            out.extend(doc["runs"])
        else:
            out.append(doc)
    return out

# ------------------------------------------------------------------ the summary table


def _f(v, n=3):
    return "-" if v is None else ("%." + str(n) + "f") % v


def table(results):
    """One Markdown table: a row per run, pair of languages and order (the vectors', then the reranker's). The run,
    Mac and model cells are plain text (_cell_text)."""
    rows = ["| Run | Mac | Models | Pair | MRR | Recall@1 | Recall@5 | Drop from en>en |", "|" + "---|" * 8]
    for r in results:
        m = r.get("machine") or {}
        mo = r.get("models") or {}
        for e in r.get("pairs") or []:
            for mode in ("vectors", "reranked"):
                q = e.get(mode)
                if not q:
                    continue
                models = mo.get("embedder") or "-"
                if mode == "reranked":
                    models += " + %s" % mo.get("reranker")
                d = (e.get("drop") or {}).get(mode) or {}
                rows.append("| %s | %s, %s GB | %s | %s | %s | %s | %s | %s |" % (
                    _cell_text(r.get("run")), _cell_text(m.get("chip")), _cell_text(m.get("memory_gb")),
                    _cell_text(models), e.get("pair"), _f(q.get("mrr")), _f(q.get("recall@1")),
                    _f(q.get("recall@5")), _f(d.get("mrr"))))
    if any(r.get("fake_models") for r in results):
        rows.append("")
        rows.append("Fake models: these numbers prove the pipeline only and mean nothing.")
    return "\n".join(rows)


def _cell_text(v):
    """`v` as plain text in a table's cell: no character that would end the cell or the row, and a backslash before
    each character GFM or HTML reads in a line, before GitHub's #, $ and @, and before the dot of "www.", so a
    Markdown reader shows the value as it is, never as a link, an HTML tag or emphasis. That was checked with a GFM
    reader, not on GitHub: in the issue the table is pasted into, GitHub finds @mentions, #references and :emoji: in
    the text the Markdown gives, and a backslash may not stop those."""
    t = re.sub(r"[|\r\n]+", " ", "%s" % (v,))
    t = re.sub(r"[\\`*_~\[\]!<>&:@$#]", lambda m: "\\" + m.group(0), t)
    return re.sub(r"(?i)(www)\.", lambda m: m.group(1) + "\\.", t)

# ------------------------------------------------------------------ the command line


def build_parser():
    p = argparse.ArgumentParser(prog="bench_belebele.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("fetch", help="download Belebele's files at the pinned commit")
    s.add_argument("--data", required=True, help="the folder the files go into")
    s.add_argument("--langs", default=",".join(LANGS), help="the languages to fetch (default: all six)")
    s = sub.add_parser("run", help="measure one tier's models on the pairs of languages")
    s.add_argument("--data", required=True, help="the folder fetch wrote")
    s.add_argument("--test-home", required=True, help="a new, empty folder: HOME for the model process")
    s.add_argument("--tier", required=True, help="the tier whose models run: small, medium or large")
    s.add_argument("--embedder", help="another embedder the tier offers (small: voyage-4-nano)")
    s.add_argument("--pairs", default=DEFAULT_PAIRS,
                   help="the pairs of languages, questions then passages, in quotes in a shell, which reads > as a "
                        "redirect (default: '%s')" % DEFAULT_PAIRS)
    s.add_argument("--label", required=True, help="the run's name in the result and the set")
    s.add_argument("--out", required=True, help="the folder result.json and the logs go into")
    s.add_argument("--hayfind-src", required=True,
                   help="the folder holding the hayfind package: an install's ~/.hayfind/code, or a clone's src")
    s.add_argument("--venv-python", required=True,
                   help="the Python of hayfind's model environment: an install's ~/.hayfind/venv/bin/python")
    s.add_argument("--hub", help="the Hugging Face cache holding the weights (default: the library's own)")
    s.add_argument("--fake-models", action="store_true",
                   help="hayfind's stand-in models, which load nothing: proves the pipeline only")
    s.add_argument("--gpu-lock-dir", help="the GPU lock folder of a hayfind that runs on this Mac")
    s.add_argument("--share-gpu-lock", action="store_true", help="wait for that hayfind's lock, as its own jobs do")
    s.add_argument("--no-sandbox", dest="sandbox", action="store_false",
                   help="run the model process without the network-denying sandbox (when the caller has one)")
    s.add_argument("--accept-other-data", action="store_true",
                   help="run on data whose hashes or counts aren't Belebele's published ones")
    s.add_argument("--sensors", metavar="CMD",
                   help="a command printing the Mac's die temperature, fans and system power for the conditions block "
                        "(bench_conditions.py's reader format, such as \"python3 scripts/bench_conditions.py "
                        "macmon\"; default $%s); without one they're not recorded" % SENSORS_ENV)
    s.add_argument("--sensors-label", metavar="TEXT",
                   help="where --sensors' readings come from, in words, for the run file (needed unless --sensors is "
                        "bench_conditions.py's built-in macmon reader)")
    s.add_argument("--gate", type=float, default=COOL_WAIT_S, metavar="S",
                   help="before the model process, wait at most this long for the Mac to be cool and idle "
                        "(default %(default)g; a run that starts without it isn't clean)")
    s.add_argument("--no-conditions", action="store_true",
                   help="record no conditions block (a trial run: its timings can't be published)")
    s = sub.add_parser("combine", help="put finished runs into the one file a report attaches")
    s.add_argument("--out", required=True, help="the set file to write (never over a file)")
    s.add_argument("--refuse", action="append", default=[], metavar="NAME",
                   help="a name the set must not hold (another Mac's host or account name)")
    s.add_argument("results", nargs="+", metavar="RESULT.json")
    s = sub.add_parser("table", help="a Markdown table of runs or sets")
    s.add_argument("results", nargs="+", metavar="RESULT.json|SET.json")
    s = sub.add_parser("_worker")                 # the model process; run only by `run`
    s.add_argument("--spec", required=True)
    s.add_argument("--hayfind-src", required=True)
    s.add_argument("--out", required=True)
    return p


def main(argv=None):
    p = build_parser()
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help(sys.stderr)
        return 2
    try:
        if a.cmd == "fetch":
            langs = [x.strip() for x in a.langs.split(",") if x.strip()]
            bad = [x for x in langs if x not in FILES]
            if bad or not langs:
                say("--langs takes %s" % ", ".join(LANGS))
                return 2
            fetch(a.data, langs)
            return 0
        if a.cmd == "run":
            if not a.label.strip():
                say("--label must name the run")
                return 2
            try:
                run = Run(a)
            except ValueError as e:
                say(str(e))
                return 2
            result = run.run()
            say("done: %s" % (run.out / "result.json"))
            print(table([result]))
            return 0
        if a.cmd == "combine":
            for n in a.refuse:
                if len(n.strip()) < NAME_MIN:
                    say("--refuse takes a name of %d characters or more" % NAME_MIN)
                    return 2
            labels = combine(a.results, a.out, refuse=a.refuse)
            say("wrote %s: %d run%s (%s)" % (a.out, len(labels), "" if len(labels) == 1 else "s", ", ".join(labels)))
            return 0
        if a.cmd == "table":
            print(table(load_results(a.results)))
            return 0
        if a.cmd == "_worker":
            return worker(a.spec, a.hayfind_src, a.out)
    except Refused as e:
        say("refused: %s" % e)
        return 3
    except GpuBusy as e:
        say("failed: %s" % e)
        return EXIT_GPU_BUSY
    except (CheckFailed, FetchError) as e:
        say("failed: %s" % e)
        return 1
    except OSError as e:
        say("failed: %s" % e)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
