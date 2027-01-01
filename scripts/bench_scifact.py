#!/usr/bin/env python3
"""bench_scifact.py: hayfind on the SciFact retrieval benchmark, rerunnable on any Mac hayfind runs on.

    python3 scripts/bench_scifact.py fetch   --data DIR
    python3 scripts/bench_scifact.py prepare --data DIR --corpus DIR
    python3 scripts/bench_scifact.py run     --data DIR --test-home DIR --tier small|medium|large [--embedder KEY] --label NAME --out DIR
                                             (--wheel FILE | --fake-models --hayfind-src DIR --venv-python FILE)
                                             [--gpu-lock-dir DIR --share-gpu-lock] [--builds N] [--install-figures FILE]
                                             [--sensors CMD --sensors-label TEXT] [--gate S]
                                             [--no-conditions]
    python3 scripts/bench_scifact.py score   --data DIR ANSWERS.jsonl ...
    python3 scripts/bench_scifact.py combine --out FILE [--refuse NAME ...] [--data DIR] RESULT.json ...
    python3 scripts/bench_scifact.py table   RESULT.json|SET.json ...

The data. SciFact as BEIR packages it on Hugging Face: `BeIR/scifact` (configs `corpus` and `queries`: 5,183
abstracts with `_id`, `title` and `text`, 1,109 queries) and `BeIR/scifact-qrels` (`test.tsv`: 339 judgements over
the 300 test queries, every score 1). SciFact's authors release its claims and their annotations under CC BY 4.0,
and its abstracts, which come from Semantic Scholar's S2ORC, under ODC-By 1.0 (until September 2023 the dataset was
CC BY-NC 2.0); the BeIR copies' cards are tagged CC BY-SA 4.0, a redistributor's tag that doesn't relicense the
data. `fetch` reads the rows through the Hugging Face datasets server's JSON rows API (100 rows a request) and the
judgements as a plain file at the repository revision the hub API names, with a generic User-Agent, a pause between
requests and a retry with backoff on 429 or 5xx. Every answer is kept as it came in `DIR/raw/`, so a second `fetch`
reads those and asks nothing again. It then writes `corpus.jsonl`, `queries.jsonl` (one JSON object a line, row
order, sorted keys) and `test.tsv` (as downloaded), checks the counts, the ids and that both cards still carry the
licence tag they had (CARD_LICENCE_TAG), and compares each file's sha256 with the ones published beside these
results (EXPECTED_SHA256); `MANIFEST.json` records the revisions, the hashes and the counts. The data is fetched,
never shipped with hayfind.

The run. `run` builds hayfind's index of the 5,183 abstracts in a test home: a fresh folder that becomes HOME for
every hayfind command, so hayfind's state, profile, logs, caches and uv tools all land inside it and the account's
own are never named. With `--wheel` it installs the wheel there first, the way a new user does: the account's
uv-managed Python, uv cache and Hugging Face cache are copied in as APFS clones (no byte copied, nothing written to
the originals), then `uv tool install --offline` and `hayfind setup --venv`, timed (the wheel's path made absolute
first, since every command runs in the test home). It writes the profile (the tier,
its models, the corpus as the one root, every other source off, alerts to the built-in log, no job ever loaded),
then times `hayfind collect --json` and `hayfind embed run --model main --full` (re-run after a designed refusal:
75, it yielded the GPU to a search; 5, the GPU stayed busy; 76, on battery, after `hayfind wait-ac`), samples the
Mac's heat and memory every 15 s, and runs the 300 test queries through `hayfind search --json --no-log -k 50`:
in full mode and, when the tier has a reranker, again with `--fast`, then once more with `--exact`, each phase after
`hayfind server stop` so its first search is cold. 60 s after each phase's last search it reads the server's memory
(phys_footprint, by proc_pid_rusage). `--builds N` builds the index N times back to back (the later builds in their own
state folders inside the test home) to show whether throughput falls as the Mac warms; searches and sizes are the first
build's.

What it measures: install time and sizes (its own install, and an install measured elsewhere given with
`--install-figures`); collect and embed wall time and documents a second; peak memory (embed's own perf record,
the processes' lifetime phys_footprint, max RSS); the index on disk and per 10,000 documents; cold and warm
(p50, p95) search latency, the client's wall time and the server's own timings, with and without the reranker;
nDCG@10, Recall@10, Recall@50 and MRR@10 (the rank of the first judged abstract), for each mode and for the fast and
exact lists fused by reciprocal rank fusion (k 60, equal weights), which hayfind's own searches don't do (hayfind's
server caps k at 50, so Recall@100 can't be asked for); the idle server's memory; embed throughput per 512-text slice
over time; the thermal state and memory pressure (pmset, sysctl and NSProcessInfo's thermalState; nothing needs sudo).

What it writes: `OUT/result.json` (the schema below; a Mac is named by its model, chip, memory and macOS version
only, never a host name, account or path, and the file is refused if any of those appear in it),
`OUT/answers-<phase>.jsonl` (each query id with the corpus ids it got back, for `score`), `OUT/answers-fused.jsonl` (the
fused list, the same way), `OUT/logs/` (every command's output, local only: it names the test home), and with
conditions recorded `OUT/conditions-full.json` and `OUT/conditions-series.csv` (local only, see below).

The conditions it ran under. A run with real models records them with scripts/bench_conditions.py (vendored byte for
byte from https://github.com/RazorII/bench-conditions; its METHOD.md describes every field). After the install it
waits, up to `--gate` seconds, for the Mac to be cool and idle for 3 minutes (die temperature, fans, thermal
pressure, CPU, load, and none of Apple's heavy background jobs running), then samples the Mac every 2 s while the
index is built and the queries run: CPU and GPU use, load, memory, thermal pressure, other busy processes, and with
`--sensors` the die temperature, fans and system power (a command printing them, such as
`python3 scripts/bench_conditions.py macmon`; `--sensors-label` says in words where they come from, and is needed
unless the command is that built-in reader). The hayfind server the run's commands start belongs to the run: the
client starts it in its own session, so it is found by the socket it binds inside the test home (server_pids).
result.json gets the block as a published set shows it (bench_conditions.public: the date with no time of day, other
busy processes as a count; never the ambient field a recorder before 0.1.9 writes), and says whether the run was
clean: a run that didn't start cool and idle, ran on battery or in Low Power Mode, at a low scheduling priority,
beside another logged-in account, or shared the Mac with other busy processes or Apple's background jobs keeps its
figures in the file, but its timed, energy and memory figures don't go on the benchmarks page.
`OUT/conditions-full.json` keeps the whole block and `OUT/conditions-series.csv` every sample. `--no-conditions`
records none, for a trial run; a run with fake models records none either.

What it never does. It refuses a test home that is the account's home folder, holds it, or lies inside hayfind's
own state or profile folders, the uv, cache or config folders, ~/Library, ~/Documents, ~/Desktop or ~/Downloads;
and a test home that is already in use, unless this script made it. It never sets a state folder outside the test
home. It reads the GPU lock only through hayfind's own commands, and only in the test home unless
`--gpu-lock-dir DIR --share-gpu-lock` names another hayfind's lock folder, which a run with real models on a Mac
where hayfind already runs needs, so the two never hold models at once: the run then waits its turn by the lock's
own rules (a search waits for the GPU, an embed yields to a search). Every hayfind and uv command it starts runs
under `sandbox-exec` with the network denied but unix sockets (`--no-sandbox` when the caller sandboxes it
already: sandboxes don't nest), so nothing downloads during a run. It loads no job into launchd.

result.json (contract "hayfind-bench-scifact", version 2):
    run, fake_models, started_utc, ended_utc, wall_s, machine{model, chip, memory_gib, macos, macos_build, arch},
    hayfind{wheel_sha256, version}, tools{scanner},
    dataset{repos, revisions, files{name: sha256}, counts, hashes_match},
    profile{tier, embedder, reranker, gpu_lock}, install{measured, reported, sizes_kib},
    builds[{n, collect{wall_s, docs_changed, chunks, docs_per_s, max_rss_mb, peak_footprint_mb},
            embed{wall_s, run_s, waited_s, attempts, exits, docs_per_s, chunks, tokens, tok_s, load_s, encode_s,
                  peak_footprint_mb, slices[{t_s, done, total, texts_per_s}]}, index_kib{...}, index_kib_per_10k}],
    search{<phase>{mode, queries, cold{client_ms, server_ms}, warm{client_ms{p50, p95, mean},
           server_total_ms{p50, p95, mean}}, busy_retries, modes_used, reranked_top20,
           quality{ndcg@10, recall@10, recall@50, mrr@10}, server_peak_mb, idle{after_s, phys_footprint_mb},
           per_query[{qid, client_ms, server_ms, ndcg@10, recall@10, recall@50, mode_used}]}},
    fused{of, quality{ndcg@10, recall@10, recall@50, mrr@10}, per_query[{qid, ndcg@10, recall@10, recall@50, mrr@10}]},
    samples[{t_s, phase, thermal, thermal_state, pressure, mem_available_pct, swap_used_mb}],
    throttling{verdict, why, slice_ratio_last_vs_first}, notes[], script_sha256,
    conditions{schema, recorder_version, machine, setup, start{date, gate}, idle_before, run, sensors, work, clean,
               not_clean, published} (bench_conditions.py's block, reduced; only a run that recorded them)

tools.scanner is the program collect looked for secrets with and its version ("betterleaks 2.0.3"); a result without it
ran with gitleaks. script_sha256 is the SHA-256 of this script's own file as it ran, so a run says which version of the
script made it. The version goes up whenever a change to this script measures or judges differently, so runs of one
version compare. One exception within version 2: from hayfind 0.2.0 on it looks every 2 ms whether a search is over (or
after another 0.2 % of its time); it looked every 0.1 s before, so the earlier search times are rounded up.

The published set. `combine` puts several runs' result.json files into one file, the one to attach to a SciFact
report: {"contract": "hayfind-bench-scifact-set", "version": 1, "runs": [result, ...]}, the runs in the order of
their labels, the keys sorted. Each run's start and end are kept as their UTC date only, so a published set gives no
time of day. Each input must be a finished run with real models (contract "hayfind-bench-scifact", version 1,
fake_models false, neither failed nor a dry run), every label different. The set gets result.json's refusal as a
whole, and more: it is refused if it names the account's home folder, any /Users/<name>/ path (the Shared folder's
too), a /Users/<name> with no slash after it other than the Shared folder, any other absolute path or one from a home
folder (~/...), an email address, the account's name, its full name or a word of it of four letters or more, this
Mac's host name, computer name or local host name, or a name given with `--refuse` (the other Mac's host or account
name, say), the names matched as whole words in any letter case; or if it holds a time of day anywhere else (a date
with a clock time after it, a clock time with its seconds or a zone, or, in what --label and --sensors-label gave,
one with neither), as the install figures given with `--install-figures` can: take it out of the run's result.json
first. It is refused, too, if any run holds what could be a query's text: a "query", "text", "question" or "claim"
key anywhere, or a "queries" that isn't a count, since a result carries query ids and counts only; and, given
`--data` (the folder fetch wrote), any string, a key or a value, holding one of its queries' texts in any letter
case, or a run whose queries' hash isn't that folder's. Without `--data` only those keys are looked for. Each input's
private strings are looked for before anything else, and a message names the input and what kind of string (or which
of those keys), never the string or where it is. `table` reads set files and result files alike.

Exit codes: 0 done, 1 a check failed (counts, hashes, a refusal by a step, an input or a set `combine` won't
take), 2 usage, 3 refused (a test home or lock folder this script won't use, or an out file that is there
already).

Standard library only; Python 3.9 and later (the Mac's /usr/bin/python3 runs it).
"""
from __future__ import annotations

import argparse
import contextlib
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
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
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
CONTRACT = "hayfind-bench-scifact"
SET_CONTRACT, SET_VERSION = "hayfind-bench-scifact-set", 1       # combine's one published file of several runs
QUERY_TEXT_KEYS = ("query", "text", "question", "claim")         # what a run's result never holds
SET_DATE_KEYS = ("started_utc", "ended_utc")                     # a set keeps these as their dates only
# A time of day, which a set never holds: with the date and a word such as "night", it says roughly where on earth a
# run was. A date with a clock time after it, a clock time with its seconds, or one with a zone; "in 00:18", a
# duration, is none of them.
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
NAME_MIN = 3                 # a name shorter than this is too common a word to refuse in a set
NAME_PART_MIN = 4             # a word of the full name shorter than this ("Max") is refused only with the rest:
                              # alone it is too common, and a chip can be an "Apple M4 Max"
USER_AGENT = "hayfind-bench/1"
ROWS_API = "https://datasets-server.huggingface.co/rows"
HUB_API = "https://huggingface.co/api/datasets/"
RESOLVE = "https://huggingface.co/datasets/%s/resolve/%s/%s"
CORPUS_REPO, QRELS_REPO = "BeIR/scifact", "BeIR/scifact-qrels"
# The licence tag both BeIR cards carried when these results were fetched. fetch checks that it is still there, so
# a change to the cards on the hub is noticed; it isn't the data's licence, which SciFact's authors set (above).
CARD_LICENCE_TAG = "cc-by-sa-4.0"
PAGE_ROWS = 100
PAUSE_S = 0.5
EXPECT = {"documents": 5183, "queries": 1109, "judgements": 339, "test_queries": 300}
# The sha256 of the three files `fetch` writes, as published with these results (fetched 2026-11-21, the
# revisions below); a fetch that gives other bytes says so and stops.
EXPECTED_SHA256 = {
    "corpus.jsonl": "6c1d26177e60966e9c153b016ce0e15f09f9d0728aeb41085d75217202aa18b5",
    "queries.jsonl": "d12457b94deaf15c382e1bd5a291366a97bd95caea6a63637dd23da438b72d08",
    "test.tsv": "0864bb985e0ca2367ba217977e72004d549054b2b06666ed9d4825ac7c21284c",
}
REVISIONS = {CORPUS_REPO: "b3b5335604bf5ee3c4447671af975ea25143d4f5",
             QRELS_REPO: "2938d17dc3b09882fdb8c12bbbe2e2dc0e75a029"}
DATA_FILES = ("corpus.jsonl", "queries.jsonl", "test.tsv")
ID_RE = re.compile(r"^[0-9]+$")
K = 50                        # hayfind's server caps k at 50
RRF_K = 60                    # the fused list's reciprocal rank fusion: 1/(60 + rank) from each list
# Each tier's models, as tiers.json has them; embedder_options are the other embedders a tier offers (--embedder).
TIERS = {"small": {"embedder": "f2llm-v2-0.6b", "reranker": None, "embedder_options": ("voyage-4-nano",)},
         "medium": {"embedder": "f2llm-v2-4b", "reranker": None},
         "large": {"embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"}}
PYTHON_VERSION = "3.14.8"     # the venv's Python (hayfind setup's VENV_PYTHON_VERSION)
LABEL_PREFIX = "io.github.razorii.hayfindbench"
STATE_DIRS = ("run", "logs", "state", "stores", "staging", "pages", "pages/snap", "vec", "launchd")
SOCKET_MAX = 103
SAMPLE_S = 15.0
IDLE_READ_S = 60.0
COOL_WAIT_S = 5400.0          # the longest a run waits for a cool, idle Mac before it starts timing (--gate)
SENSORS_ENV = "BENCH_CONDITIONS_SENSORS"     # bench_conditions.py's own fallback for --sensors
EMBED_TRIES = 30
SEARCH_BUSY_TRIES = 30
GPU_WAIT_S = 3600
EMBED_EXIT_YIELDED, EMBED_EXIT_BUSY, EMBED_EXIT_BATTERY = 75, 5, 76
THROTTLE_RATIO = 1.15         # the last build's slices this much slower than the first build's: throttled
PROGRESS = re.compile(r"^(\S+): (\d+)/(\d+) texts \S+ ([0-9.]+) min$")
STEP_LINE = re.compile(r"^\s*([1-8])\.\s")
OFFLINE_RULES = "\n".join([
    "(version 1)",
    "(allow default)",
    "(deny network*)",
    "(allow network* (local unix-socket))",
    "(allow network* (remote unix-socket))",
    '(deny network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))',
])


class Refused(Exception):
    """A test home, a state folder or a lock folder this script won't use (exit 3)."""


class CheckFailed(Exception):
    """A count, a hash or a step that didn't do what it must (exit 1)."""


def utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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


def canonical_line(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"

# ------------------------------------------------------------------ the metrics


def _unique(ranked):
    seen, out = set(), []
    for d in ranked:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def ndcg_at(ranked, relevant, k=10):
    """nDCG@k with binary gains and the log2 discount (BEIR's): DCG over the first k of `ranked` (a document counted
    once, at its first place) over the DCG of an ideal ranking of `relevant`. 0.0 when nothing is relevant."""
    relevant = set(relevant)
    if not relevant:
        return 0.0
    dcg = sum(1.0 / math.log2(i + 2) for i, d in enumerate(_unique(ranked)[:k]) if d in relevant)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(len(relevant), k)))
    return dcg / ideal


def recall_at(ranked, relevant, k):
    """The share of `relevant` found in the first k of `ranked`. 0.0 when nothing is relevant."""
    relevant = set(relevant)
    if not relevant:
        return 0.0
    return len(set(_unique(ranked)[:k]) & relevant) / float(len(relevant))


def mrr_at(ranked, relevant, k=10):
    """The reciprocal rank of the first of `relevant` in the first k of `ranked` (a document counted once, at its
    first place): 1.0 at rank 1, 0.5 at rank 2, and 0.0 when none is there or nothing is relevant."""
    relevant = set(relevant)
    for i, d in enumerate(_unique(ranked)[:k]):
        if d in relevant:
            return 1.0 / (i + 1)
    return 0.0


def fuse(fast_ids, exact_ids, k=RRF_K):
    """The fast list and the exact list fused by reciprocal rank fusion with equal weights: a document gets
    1/(k + its rank) from each list that holds it, ranks counted from 1, and the sums order the union of the two
    lists, the higher first; a tie goes to the better fast rank, then the better exact rank, then the smaller
    document id. Neither list is changed. tests/test_s_bench_fused.py checks it against the table every benchmark
    script's fuse shares."""
    scores, ranks = {}, ({}, {})
    for ranked, rank_of in zip((fast_ids, exact_ids), ranks):
        for rank, d in enumerate(ranked, 1):
            scores[d] = scores.get(d, 0) + 1 / Fraction(k + rank)     # exact: an exact tie never falls to rounding
            rank_of.setdefault(d, rank)
    absent = len(fast_ids) + len(exact_ids) + 1          # below every rank a list holds
    return sorted(scores, key=lambda d: (-scores[d], ranks[0].get(d, absent), ranks[1].get(d, absent), d))


def fused_rankings(fast, exact, qids):
    """{qid: the fused list} for each of `qids`: fuse of its fast and exact lists ({qid: ranked ids} each), each list
    its first K documents, a document once (at its first place)."""
    return {q: fuse(_unique(fast.get(q) or [])[:K], _unique(exact.get(q) or [])[:K]) for q in qids}


def fused_result(of, rankings, qrels):
    """result.json's fused: `of`, the phase whose list was fused with the exact phase's; the quality of the fused
    `rankings`; and each judged query's scores, as a phase's per_query rows carry them."""
    means, scores = score_rankings(rankings, qrels)
    return {"of": of, "quality": means,
            "per_query": [dict([("qid", q)] + [(m, round(v, 4)) for m, v in sorted(scores[q].items())])
                          for q in sorted(scores, key=_id_key)]}


def percentile(values, q):
    """The q-th percentile (0 to 100) by linear interpolation between the closest ranks (numpy's default)."""
    vals = sorted(float(v) for v in values)
    if not vals:
        return None
    pos = (len(vals) - 1) * q / 100.0
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def summary(values):
    vals = [float(v) for v in values if v is not None]
    if not vals:
        return {"p50": None, "p95": None, "mean": None, "n": 0}
    return {"p50": round(percentile(vals, 50), 1), "p95": round(percentile(vals, 95), 1),
            "mean": round(sum(vals) / len(vals), 1), "n": len(vals)}


def score_rankings(rankings, qrels):
    """{qid: ranked ids} against {qid: relevant ids}: the means over every judged query (a query with no answer
    scores 0) and each query's own scores."""
    per, totals = {}, {"ndcg@10": 0.0, "recall@10": 0.0, "recall@50": 0.0, "mrr@10": 0.0}
    for qid in sorted(qrels, key=_id_key):
        ranked = rankings.get(qid) or []
        s = {"ndcg@10": ndcg_at(ranked, qrels[qid], 10), "recall@10": recall_at(ranked, qrels[qid], 10),
             "recall@50": recall_at(ranked, qrels[qid], 50), "mrr@10": mrr_at(ranked, qrels[qid], 10)}
        per[qid] = s
        for k in totals:
            totals[k] += s[k]
    n = len(qrels)
    return {k: round(v / n, 4) if n else None for k, v in totals.items()}, per


def _id_key(s):
    return (0, int(s)) if ID_RE.match(str(s)) else (1, str(s))

# ------------------------------------------------------------------ fetch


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


def rows_url(repo, config, split, offset, length=PAGE_ROWS):
    return "%s?%s" % (ROWS_API, urllib.parse.urlencode(
        [("dataset", repo), ("config", config), ("split", split), ("offset", offset), ("length", length)]))


def _raw(raw_dir, name, url, opener, sleep, fetched):
    """The body kept at raw/<name>, downloading it once when it isn't there (or doesn't parse, for JSON)."""
    p = raw_dir / name
    if p.is_file():
        data = p.read_bytes()
        if not name.endswith(".json"):
            return data
        try:
            json.loads(data.decode("utf-8"))
            return data
        except ValueError:
            pass
    data = http_get(url, opener, sleep=sleep)
    fetched.append(url)
    tmp = p.with_name("." + p.name + ".part")
    with open(str(tmp), "wb") as f:
        f.write(data)
    os.replace(str(tmp), str(p))
    sleep(PAUSE_S)
    return data


def _pages(raw_dir, repo, config, split, opener, sleep, fetched):
    """Every row of one config and split, in row order, through the rows API's pages."""
    stem = config
    first = json.loads(_raw(raw_dir, "%s-%06d.json" % (stem, 0), rows_url(repo, config, split, 0), opener, sleep,
                            fetched).decode("utf-8"))
    total = first.get("num_rows_total")
    if not isinstance(total, int) or total <= 0:
        raise CheckFailed("%s %s: the rows API gave no row count" % (repo, config))
    if first.get("partial"):
        raise CheckFailed("%s %s: the rows API says its copy is partial" % (repo, config))
    pages = [first]
    for off in range(PAGE_ROWS, total, PAGE_ROWS):
        pages.append(json.loads(_raw(raw_dir, "%s-%06d.json" % (stem, off), rows_url(repo, config, split, off),
                                     opener, sleep, fetched).decode("utf-8")))
    rows = []
    for page in pages:
        for r in page.get("rows") or []:
            if r.get("truncated_cells"):
                raise CheckFailed("%s %s: row %s came truncated" % (repo, config, r.get("row_idx")))
            rows.append(r)
    rows.sort(key=lambda r: r.get("row_idx", -1))
    if [r.get("row_idx") for r in rows] != list(range(total)):
        raise CheckFailed("%s %s: rows 0 to %d expected, %d rows came" % (repo, config, total - 1, len(rows)))
    return [r["row"] for r in rows], total


def qrels_path(info):
    """The judgements file's path in its repository, from the hub API's file list: test.tsv, at the top or in a
    folder; test.tsv when the list doesn't say."""
    names = [s.get("rfilename") for s in info.get("siblings") or [] if isinstance(s, dict)]
    for n in names:
        if n == "test.tsv":
            return n
    for n in names:
        if isinstance(n, str) and n.endswith("/test.tsv"):
            return urllib.parse.quote(n)
    return "test.tsv"


def _licence_of(info):
    card = info.get("cardData") or {}
    lic = card.get("license")
    names = [lic] if isinstance(lic, str) else list(lic or [])
    names += [t.split(":", 1)[1] for t in info.get("tags") or [] if isinstance(t, str) and t.startswith("license:")]
    return sorted(set(str(n).lower() for n in names))


def assemble(rows_corpus, rows_queries, qrels_bytes):
    """(the three files' bytes, counts, problems) from the rows and the judgements file."""
    problems = []
    corpus, ids = [], set()
    for r in rows_corpus:
        d = {"_id": r.get("_id"), "title": r.get("title"), "text": r.get("text")}
        if not all(isinstance(d[k], str) for k in d):
            problems.append("a corpus row lacks _id, title or text")
            continue
        if not ID_RE.match(d["_id"]):
            problems.append("corpus id %r isn't digits" % d["_id"][:20])
        if d["_id"] in ids:
            problems.append("corpus id %s twice" % d["_id"])
        ids.add(d["_id"])
        corpus.append(d)
    queries, qids = [], set()
    for r in rows_queries:
        q = {"_id": r.get("_id"), "text": r.get("text")}
        if not all(isinstance(q[k], str) for k in q):
            problems.append("a query row lacks _id or text")
            continue
        qids.add(q["_id"])
        queries.append(q)
    qrels = parse_qrels(qrels_bytes, problems)
    judged = set(qrels)
    for qid, docs in qrels.items():
        if qid not in qids:
            problems.append("judged query %s isn't among the queries" % qid)
        for d in docs:
            if d not in ids:
                problems.append("judged document %s isn't in the corpus" % d)
    counts = {"documents": len(corpus), "queries": len(queries),
              "judgements": sum(len(v) for v in qrels.values()), "test_queries": len(judged)}
    for k, want in EXPECT.items():
        if counts[k] != want:
            problems.append("%s: %d, not %d" % (k, counts[k], want))
    files = {"corpus.jsonl": "".join(canonical_line(d) for d in corpus).encode("utf-8"),
             "queries.jsonl": "".join(canonical_line(q) for q in queries).encode("utf-8"),
             "test.tsv": qrels_bytes}
    return files, counts, problems


def parse_qrels(data, problems=None):
    """{query id: set of corpus ids} from BEIR's qrels TSV (a header line, then query-id, corpus-id, score); a score
    other than 1, or a line that doesn't parse, is a problem."""
    problems = [] if problems is None else problems
    out = {}
    lines = data.decode("utf-8").splitlines()
    if not lines or lines[0].split("\t")[:2] != ["query-id", "corpus-id"]:
        problems.append("the judgements file's header isn't query-id, corpus-id, score")
        return out
    for n, ln in enumerate(lines[1:], 2):
        if not ln.strip():
            continue
        parts = ln.split("\t")
        if len(parts) != 3 or not ID_RE.match(parts[0]) or not ID_RE.match(parts[1]):
            problems.append("judgements line %d doesn't parse" % n)
            continue
        if parts[2].strip() != "1":
            problems.append("judgements line %d scores %s, not 1" % (n, parts[2].strip()))
        out.setdefault(parts[0], set()).add(parts[1])
    return out


def fetch(data_dir, opener=None, sleep=time.sleep):
    """Download (once) and assemble the data in `data_dir`; returns the manifest. Raises CheckFailed with every
    problem it found once the files and the manifest are written."""
    data_dir = Path(data_dir)
    raw = data_dir / "raw"
    for d in (data_dir, raw):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(str(d), 0o700)
    fetched = []
    info = {}
    for repo, name in ((CORPUS_REPO, "api-corpus.json"), (QRELS_REPO, "api-qrels.json")):
        info[repo] = json.loads(_raw(raw, name, HUB_API + repo, opener, sleep, fetched).decode("utf-8"))
        if not re.match(r"^[0-9a-f]{40}$", str(info[repo].get("sha") or "")):
            raise CheckFailed("%s: the hub API gave no revision" % repo)
    corpus_rows, _ = _pages(raw, CORPUS_REPO, "corpus", "corpus", opener, sleep, fetched)
    query_rows, _ = _pages(raw, CORPUS_REPO, "queries", "queries", opener, sleep, fetched)
    qrels = _raw(raw, "test.tsv", RESOLVE % (QRELS_REPO, info[QRELS_REPO]["sha"], qrels_path(info[QRELS_REPO])),
                 opener, sleep, fetched)
    files, counts, problems = assemble(corpus_rows, query_rows, qrels)
    moved = [repo for repo in (CORPUS_REPO, QRELS_REPO) if info[repo]["sha"] != REVISIONS[repo]]
    for repo in (CORPUS_REPO, QRELS_REPO):
        if CARD_LICENCE_TAG not in _licence_of(info[repo]):
            problems.append("%s: its card no longer carries the %s licence tag it had (it names %s)"
                            % (repo, CARD_LICENCE_TAG, ", ".join(_licence_of(info[repo])) or "none"))
    manifest = {"about": "SciFact as BEIR packages it, fetched by scripts/bench_scifact.py from the Hugging Face "
                         "datasets server's rows API and the hub. SciFact's claims and their annotations are CC BY "
                         "4.0 and its abstracts ODC-By 1.0, as its authors release them (CC BY-NC 2.0 until "
                         "September 2023); the BeIR cards are tagged CC BY-SA 4.0.",
                "script_version": SCRIPT_VERSION, "assembled_utc": utc_now(), "rows_api": ROWS_API,
                "downloaded_utc": dt.datetime.fromtimestamp(min(p.stat().st_mtime for p in raw.iterdir()),
                                                            dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "requests_this_run": len(fetched),
                "sources": {repo: {"revision": info[repo]["sha"], "licence": _licence_of(info[repo])}
                            for repo in (CORPUS_REPO, QRELS_REPO)},
                "counts": counts, "files": {},
                "revisions_moved_since_published": moved}
    for name in DATA_FILES:
        p = data_dir / name
        tmp = p.with_name("." + name + ".part")
        with open(str(tmp), "wb") as f:
            f.write(files[name])
        os.chmod(str(tmp), 0o600)
        os.replace(str(tmp), str(p))
        manifest["files"][name] = {"sha256": hashlib.sha256(files[name]).hexdigest(), "bytes": len(files[name]),
                                   "lines": files[name].count(b"\n")}
    manifest["hashes"] = hash_check(manifest["files"])
    if manifest["hashes"] == "differ":
        problems.append("the files' sha256 differ from the published ones: %s"
                        % ", ".join(n for n in DATA_FILES
                                    if EXPECTED_SHA256.get(n) and EXPECTED_SHA256[n] != manifest["files"][n]["sha256"]))
    manifest["problems"] = problems
    write_json(data_dir / "MANIFEST.json", manifest)
    if problems:
        more = "; and %d more" % (len(problems) - 8) if len(problems) > 8 else ""
        raise CheckFailed("; ".join(problems[:8]) + more)
    return manifest


def hash_check(files):
    """match, differ, or unset (no published hash to compare with yet)."""
    if not all(EXPECTED_SHA256.get(n) for n in DATA_FILES):
        return "unset"
    return "match" if all(EXPECTED_SHA256[n] == files[n]["sha256"] for n in DATA_FILES) else "differ"

# ------------------------------------------------------------------ the data, read back


def read_jsonl(path):
    with open(str(path), encoding="utf-8") as f:
        return [json.loads(ln) for ln in f if ln.strip()]


def load_data(data_dir):
    """(corpus rows, {qid: query text} of the judged queries, {qid: relevant ids}, the manifest), each file's hash
    checked against the manifest's."""
    data_dir = Path(data_dir)
    try:
        man = json.loads((data_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CheckFailed("no MANIFEST.json in %s: run fetch first" % data_dir)
    for name in DATA_FILES:
        if sha256_file(data_dir / name) != man["files"][name]["sha256"]:
            raise CheckFailed("%s doesn't match its manifest: run fetch again" % name)
    corpus = read_jsonl(data_dir / "corpus.jsonl")
    qrels = parse_qrels((data_dir / "test.tsv").read_bytes())
    texts = {q["_id"]: q["text"] for q in read_jsonl(data_dir / "queries.jsonl")}
    queries = {qid: texts[qid] for qid in qrels if qid in texts}
    return corpus, queries, qrels, man


def doc_text(row):
    """One abstract as hayfind reads it: the title, a blank line, the text."""
    title, text = (row.get("title") or "").strip(), (row.get("text") or "").strip()
    return ("%s\n\n%s\n" % (title, text)) if title else (text + "\n")


def prepare(data_dir, corpus_dir):
    """Write the corpus as one text file per abstract, <_id>.txt, into `corpus_dir` (made 0700). A folder that
    already holds this corpus (its marker names the same corpus hash) is kept; any other non-empty one is refused."""
    corpus, queries, qrels, man = load_data(data_dir)
    corpus_dir = Path(corpus_dir)
    marker = corpus_dir / ".bench-corpus.json"
    want = man["files"]["corpus.jsonl"]["sha256"]
    if corpus_dir.exists():
        try:
            if json.loads(marker.read_text(encoding="utf-8")).get("corpus_sha256") == want:
                return {"documents": len(corpus), "kept": True}
        except (OSError, ValueError):
            pass
        if any(corpus_dir.iterdir()):
            raise Refused("%s isn't empty and isn't this corpus" % corpus_dir)
    for row in corpus:
        if not ID_RE.match(str(row["_id"])):
            raise CheckFailed("corpus id %r isn't digits: refusing to name a file after it" % str(row["_id"])[:20])
    corpus_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    for row in corpus:
        p = corpus_dir / ("%s.txt" % row["_id"])
        fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(doc_text(row))
    write_json(marker, {"corpus_sha256": want, "documents": len(corpus)})
    return {"documents": len(corpus), "kept": False}


def corpus_id(result):
    """The corpus id a search result names, from its path's file name (<_id>.txt), or None."""
    name = os.path.basename(str(result.get("path") or ""))
    if name.endswith(".txt") and ID_RE.match(name[:-4]):
        return name[:-4]
    return None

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


def check_test_home(th, home=None):
    """Why the test home `th` can't be used (Refused), else its absolute, resolved path. Compared as written and
    resolved; a folder that exists must be empty or carry this script's marker."""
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
    if os.path.isdir(given):
        marker = os.path.join(given, ".bench-test-home.json")
        if os.listdir(given) and not os.path.isfile(marker):
            raise Refused("%s isn't empty and this script didn't make it" % th)
    sock = os.path.join(real, ".hayfind", "run", "server-direct.sock")
    if len(sock.encode("utf-8")) > SOCKET_MAX:
        raise Refused("the test home's server socket would be %d bytes (at most %d): use a shorter path"
                      % (len(sock.encode("utf-8")), SOCKET_MAX))
    return real


def check_state(state, th):
    """A state folder a run may use: inside the test home, never hayfind's default one."""
    if not _inside(os.path.realpath(state), th) or os.path.realpath(state) == th:
        raise Refused("the state folder %s isn't inside the test home" % state)
    return state


def check_lock_dir(lock_dir, th, share):
    """None (the test home's own lock, <state>/run), or the lock folder a run shares with another hayfind:
    outside the test home only with `share`, and never a relative path."""
    if lock_dir is None:
        return None
    if not os.path.isabs(lock_dir):
        raise Refused("--gpu-lock-dir must be an absolute path")
    if share:                                    # another hayfind's: named as given, never looked into
        return os.path.normpath(lock_dir)
    if not _inside(os.path.realpath(lock_dir), th):
        raise Refused("the GPU lock folder %s is another hayfind's: name it only with --share-gpu-lock, so the run "
                      "waits its turn there" % lock_dir)
    return os.path.normpath(lock_dir)


def tier_embedders(tier):
    """The embedders `tier` offers: its own first, then its embedder_options."""
    return [TIERS[tier]["embedder"]] + list(TIERS[tier].get("embedder_options") or ())


def make_profile(th, tier, lock_dir=None, embedder=None):
    """The run's profile: the tier and its models (`embedder` in place of the tier's own, when given: one the tier
    offers, as run's command line makes sure), the corpus as the one root, every other source off, alerts to the
    built-in log, no job ever loaded, the index's zone UTC (so no time in a record names the Mac's own zone)."""
    if tier not in TIERS:
        raise ValueError("tier is small, medium or large")
    prof = {"contract": "profile", "contract_version": 1, "tier": tier,
            "models": {"embedder": embedder or TIERS[tier]["embedder"], "reranker": TIERS[tier]["reranker"]},
            "roots": [os.path.join(th, "corpus")],
            "sources": {"claude_transcripts": False, "apple_notes": False, "apple_reminders": False},
            "notify": {"backend": "log"}, "launchd": {"label_prefix": LABEL_PREFIX},
            "schedule": {"policy": "off"}, "timezone": "UTC"}
    if lock_dir is not None:
        prof["gpu"] = {"lock_dir": lock_dir}
    return prof


def write_profile(th, prof):
    d = Path(th) / ".config" / "hayfind"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    for p in (Path(th) / ".config", d):
        os.chmod(str(p), 0o700)
    p = d / "profile.json"
    if p.exists():
        raise Refused("%s has a profile already" % th)
    write_json(p, prof)
    return p

# ------------------------------------------------------------------ the Mac


class _RUsage(ctypes.Structure):
    _fields_ = [("uuid", ctypes.c_uint8 * 16), ("v", ctypes.c_uint64 * 35)]     # rusage_info_v4


_LIBPROC = []


def footprint_mb(pid):
    """(current, lifetime peak) phys_footprint of `pid` in MiB, by proc_pid_rusage; (None, None) when it can't
    be read (the process is gone, or another account's)."""
    try:
        if not _LIBPROC:
            _LIBPROC.append(ctypes.CDLL("/usr/lib/libproc.dylib"))
        ru = _RUsage()
        if _LIBPROC[0].proc_pid_rusage(int(pid), 4, ctypes.byref(ru)) != 0:
            return None, None
        return round(ru.v[7] / 2 ** 20, 1), round(ru.v[28] / 2 ** 20, 1)
    except (OSError, ValueError, TypeError):
        return None, None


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
            "memory_gib": round(int(mem) / 2 ** 30) if mem.isdigit() else None,
            "macos": _text(["/usr/bin/sw_vers", "-productVersion"]).strip() or None,
            "macos_build": _text(["/usr/bin/sw_vers", "-buildVersion"]).strip() or None,
            "arch": platform.machine() or None}


THERMAL = ("nominal", "fair", "serious", "critical")


def parse_pmset_therm(text):
    """nominal, fair, serious, critical or unknown, from `pmset -g therm`, by the rule hayfind's scheduler reads it."""
    if not text or not text.strip():
        return "unknown"
    level = re.search(r"Thermal Warning Level\s*=\s*(\d+)", text)
    if level:
        n = int(level.group(1))
        if n == 255:
            return "unknown"
        state = "nominal" if n == 0 else "critical" if (n == 10 or n >= 110) else "serious"
    elif "No thermal warning level has been recorded" in text:
        state = "nominal"
    else:
        return "unknown"
    perf = re.search(r"Performance Warning Level\s*=\s*(\d+)", text)
    limits = [int(v) for _k, v in re.findall(r"(CPU_Speed_Limit|CPU_Scheduler_Limit)\s*=\s*(\d+)", text)]
    if (perf and int(perf.group(1)) > 0) or any(v < 100 for v in limits):
        state = max(state, "fair", key=THERMAL.index)
    return state


THERMAL_STATE_CODE = r"""
import ctypes
objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Foundation.framework/Foundation")
objc.objc_getClass.restype = ctypes.c_void_p
objc.objc_getClass.argtypes = [ctypes.c_char_p]
objc.sel_registerName.restype = ctypes.c_void_p
objc.sel_registerName.argtypes = [ctypes.c_char_p]
addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
obj = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(addr)
num = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(addr)
info = obj(objc.objc_getClass(b"NSProcessInfo"), objc.sel_registerName(b"processInfo"))
print(num(info, objc.sel_registerName(b"thermalState")))
"""
THERMAL_STATES = {"0": "nominal", "1": "fair", "2": "serious", "3": "critical"}


def read_sample():
    """One reading of the Mac's heat and memory (no sudo): pmset's thermal level, NSProcessInfo's thermalState (in
    a child, so a fault there can't stop the run), memory pressure, memory available and swap used."""
    state = _text(["/usr/bin/python3", "-I", "-B", "-c", THERMAL_STATE_CODE]).strip()
    out = {"thermal": parse_pmset_therm(_text(["/usr/bin/pmset", "-g", "therm"])),
           "thermal_state": THERMAL_STATES.get(state, "unknown")}
    vals = _text(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level", "kern.memorystatus_level",
                  "vm.swapusage"]).splitlines()
    out["pressure"] = {"1": "normal", "2": "warn", "4": "critical"}.get(vals[0].strip() if vals else "", "unknown")
    out["mem_available_pct"] = int(vals[1]) if len(vals) > 1 and vals[1].strip().isdigit() else None
    m = re.search(r"used = ([0-9.]+)M", vals[2] if len(vals) > 2 else "")
    out["swap_used_mb"] = round(float(m.group(1))) if m else None
    return out


def du_kib(path, follow=False):
    """What `du -sk` (or `du -skL`) says of `path`: allocated blocks, each inode once, in KiB; 0 when absent."""
    path = str(path)
    st_fn = os.stat if follow else os.lstat
    seen, total = set(), 0
    try:
        st = st_fn(path)
    except OSError:
        return 0
    stack = [path]
    first = True
    while stack:
        p = stack.pop()
        try:
            st = st_fn(p)
        except OSError:
            continue
        key = (st.st_dev, st.st_ino)
        if key in seen:
            continue
        seen.add(key)
        total += st.st_blocks * 512
        if os.path.isdir(p) and (follow or first or not os.path.islink(p)):
            try:
                stack.extend(os.path.join(p, n) for n in os.listdir(p))
            except OSError:
                pass
        first = False
    return int(total // 1024)


def index_sizes(state):
    """The index on disk, in KiB: index.db with its -wal and -shm, the vectors (vec/) and any derived store."""
    s = Path(state)
    out = {"index_db": sum(du_kib(s / n) for n in ("index.db", "index.db-wal", "index.db-shm")),
           "vec": du_kib(s / "vec"),
           "derived": sum(du_kib(s / n) for n in ("derived.db", "derived.db-wal", "derived.db-shm"))}
    out["total"] = sum(out.values())
    return out

# ------------------------------------------------------------------ APFS clones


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

# ------------------------------------------------------------------ one command, measured


class Proc(object):
    """One command's run: its exit code, output, wall time and memory (max RSS from wait4, lifetime phys_footprint
    polled while it runs)."""

    def __init__(self):
        self.rc = None
        self.out = ""
        self.err = ""
        self.wall_s = None
        self.max_rss_mb = None
        self.peak_footprint_mb = None
        self.lines = []          # (seconds since start, stderr line) as they came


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


def server_pids(*homes):
    """The pids of the hayfind servers started from state folders inside `homes`. The client starts a server in its
    own session and lets it go (client.py), so it is nobody's child; it is found by the direct socket it binds. pgrep
    reads the command lines, not ps: ps is setuid, which a sandbox (sandbox-exec) won't start."""
    roots = {os.path.join(os.path.realpath(h), "") for h in homes} | {os.path.join(os.path.abspath(h), "") for h in homes}
    try:
        out = subprocess.run(["/usr/bin/pgrep", "-lf", "server serve --bind "], capture_output=True, text=True,
                             timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    pids = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        m = re.search(r" server serve --bind (.+?server-direct\.sock)(?: |$)", cmd)
        if pid.isdigit() and m and any(m.group(1).startswith(r) for r in roots):
            pids.append(int(pid))
    return pids


class Runner(object):
    def __init__(self, a):
        if getattr(a, "wheel", None):           # uv tool install runs in the test home: a relative path would miss
            a.wheel = os.path.abspath(a.wheel)
        self.a = a
        self.home = account_home()
        self.th = check_test_home(a.test_home, self.home)
        self.out = Path(a.out)
        self.logs = self.out / "logs"
        self.t0 = time.monotonic()
        self.phase = "start"
        self.current_pid = None
        self.samples = []
        self.notes = []
        self._stop = threading.Event()
        self.lock_dir = check_lock_dir(a.gpu_lock_dir, self.th, a.share_gpu_lock)
        self.rules = OFFLINE_RULES + ("\n" + Path(a.sandbox_rules).read_text(encoding="utf-8")
                                      if a.sandbox_rules else "")
        self.state = os.path.join(self.th, ".hayfind")
        self.n_call = 0
        self.docs = EXPECT["documents"]
        self.embedder = getattr(a, "embedder", None) or TIERS[a.tier]["embedder"]
        self.rankings = {}       # {phase: {qid: ranked ids}}, for the fused list

    # -- the environment every command gets

    def env(self, state=None):
        e = {"HOME": self.th, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin",
             "LANG": "en_US.UTF-8", "TMPDIR": os.path.join(self.th, "tmp") + "/", "HAYFIND_NO_AUTODEPLOY": "1",
             "HAYFIND_NO_LAUNCHD": "1", "UV_OFFLINE": "1", "PYTHONUNBUFFERED": "1",
             "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1",
             "ORT_DISABLE_TELEMETRY": "1"}
        if self.a.fake_models:
            e.update({"HAYFIND_FAKE_MODELS": "1", "HAYFIND_VENV_PYTHON": self.a.venv_python,
                      "HAYFIND_FAKE_MEMSIZE_GB": "64", "HAYFIND_FAKE_FREE_GB": "40", "PYTHONDONTWRITEBYTECODE": "1"})
        if state is not None and os.path.realpath(state) != os.path.realpath(self.state):
            e["HAYFIND_HOME"] = check_state(state, self.th)
            e["HAYFIND_VENV_PYTHON"] = (self.a.venv_python if self.a.fake_models
                                        else os.path.join(self.state, "venv", "bin", "python"))
        return e

    def hayfind(self, *args):
        if self.a.fake_models:
            return ["/usr/bin/python3", "-I", "-B", os.path.join(self.a.hayfind_src, "hayfind", "libexec", "hayfind")] \
                + list(args)
        return [os.path.join(self.th, ".local", "bin", "hayfind")] + list(args)

    def call(self, argv, name, env=None, timeout=None, on_line=None):
        """Run argv (under the offline sandbox unless --no-sandbox), its output in logs/<n>-<name>.log."""
        self.n_call += 1
        full = (["/usr/bin/sandbox-exec", "-p", self.rules] if self.a.sandbox else []) + [str(x) for x in argv]
        pr = Proc()
        t0 = time.monotonic()
        p = subprocess.Popen(full, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env or self.env(), cwd=self.th)
        self.current_pid = p.pid
        out_chunks = []

        def read_out():
            out_chunks.append(p.stdout.read().decode("utf-8", "replace"))

        def read_err():
            for raw in iter(p.stderr.readline, b""):
                ln = raw.decode("utf-8", "replace").rstrip("\n")
                pr.lines.append((round(time.monotonic() - t0, 2), ln))
                if on_line is not None:
                    on_line(round(time.monotonic() - t0, 2), ln)

        def watch():
            while p.returncode is None and not done.is_set():
                _cur, peak = footprint_mb(p.pid)
                if peak is not None:
                    pr.peak_footprint_mb = max(pr.peak_footprint_mb or 0, peak)
                done.wait(0.5)

        done = threading.Event()
        threads = [threading.Thread(target=f, daemon=True) for f in (read_out, read_err, watch)]
        for t in threads:
            t.start()
        deadline = None if timeout is None else time.monotonic() + timeout
        status, ru = None, None
        while status is None:
            pid, st, r = os.wait4(p.pid, os.WNOHANG)
            if pid == p.pid:
                status, ru = st, r
                break
            if deadline is not None and time.monotonic() > deadline:
                p.kill()
                pid, st, r = os.wait4(p.pid, 0)
                status, ru = st, r
                pr.err = "timed out after %d s\n" % timeout
                break
            time.sleep(min(0.1, max(0.002, (time.monotonic() - t0) / 500)))      # timed to 2 ms or 0.2 %
        done.set()
        p.returncode = os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else (
            os.WEXITSTATUS(status) if os.WIFEXITED(status) else -os.WTERMSIG(status))
        for t in threads[:2]:
            t.join(timeout=30)
        self.current_pid = None
        pr.rc = p.returncode
        pr.wall_s = round(time.monotonic() - t0, 3)
        pr.out = "".join(out_chunks)
        pr.err += "\n".join(ln for _t, ln in pr.lines)
        pr.max_rss_mb = round(ru.ru_maxrss / 2 ** 20, 1) if ru is not None else None      # bytes on macOS
        self.logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(str(self.logs / ("%03d-%s.log" % (self.n_call, name))), "w", encoding="utf-8") as f:
            f.write("$ %s\nexit %s, %.3f s\n--- stdout\n%s\n--- stderr\n%s\n"
                    % (" ".join(str(x) for x in argv), pr.rc, pr.wall_s, pr.out, pr.err))
        return pr

    # -- the sampler

    def sampler(self):
        while not self._stop.is_set():
            s = read_sample()
            s["t_s"] = round(time.monotonic() - self.t0, 1)
            s["phase"] = self.phase
            if self.current_pid:
                s["child_footprint_mb"] = footprint_mb(self.current_pid)[0]
            self.samples.append(s)
            self._stop.wait(SAMPLE_S)

    # -- the steps

    def profile(self):
        """make_profile's, with Betterleaks and gitleaks, as this run's PATH or the caller's finds them, named in tools
        (collect refuses to store text it couldn't scan)."""
        prof = make_profile(self.th, self.a.tier, self.lock_dir, self.embedder)
        tools = self.scanners()
        if tools:
            prof["tools"] = tools
        return prof

    def scanners(self):
        """{name: path} of the programs there are that look for secrets."""
        path = os.pathsep.join([self.env()["PATH"], os.environ.get("PATH", "")])
        found = {name: shutil.which(name, path=path) for name in ("betterleaks", "gitleaks")}
        return {name: p for name, p in found.items() if p and os.path.isabs(p)}

    def scanner_said(self):
        """The one collect looks for secrets with, and what it says its version is ("betterleaks 2.0.3"), for
        result.json: Betterleaks when it is there and the hayfind measured knows it (one before 0.2.0 doesn't), else
        gitleaks; None with neither."""
        tools = self.scanners()
        if not os.path.isfile(os.path.join(self.hayfind_src(), "hayfind", "scanner.py")):
            tools.pop("betterleaks", None)
        for name, exe in tools.items():             # Betterleaks first
            return ("%s %s" % (name, _text([exe, "version"]).strip())).strip()
        return None

    def make_home(self):
        os.makedirs(self.th, mode=0o700, exist_ok=True)
        os.chmod(self.th, 0o700)
        self.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(os.path.join(self.th, ".bench-test-home.json"),
                   {"made_by": "scripts/bench_scifact.py", "label": self.a.label, "made_utc": utc_now()})
        os.makedirs(os.path.join(self.th, "tmp"), mode=0o700, exist_ok=True)

    def make_state(self, state):
        """The state folders setup makes, for a state folder setup doesn't make (fake models, the later builds)."""
        check_state(state, self.th)
        os.makedirs(state, mode=0o700, exist_ok=True)
        for d in STATE_DIRS:
            os.makedirs(os.path.join(state, d), mode=0o700, exist_ok=True)

    def wait_gpu(self, env=None):
        """Wait for the GPU lock to be free, through hayfind's own command; the seconds waited."""
        t0 = time.monotonic()
        pr = self.call(self.hayfind("gpu", "wait-free", "--timeout", str(GPU_WAIT_S)), "gpu-wait-free", env=env,
                       timeout=GPU_WAIT_S + 60)
        if pr.rc != 0:
            raise CheckFailed("the GPU lock stayed held for %d s" % GPU_WAIT_S)
        return round(time.monotonic() - t0, 1)

    def install(self):
        """Clone the account's Python, uv cache and model cache into the test home, then uv tool install and
        hayfind setup --venv, timed."""
        a, h = self.a, self.home
        py_root = Path(a.python_from or os.path.join(h, ".local", "share", "uv", "python"))
        found = sorted(p for p in py_root.glob("cpython-%s-macos-*-none" % PYTHON_VERSION) if p.is_dir()
                       and not p.is_symlink())
        if not found:
            raise CheckFailed("no uv-managed CPython %s in %s" % (PYTHON_VERSION, py_root))
        clones = [(found[0], Path(self.th) / ".local" / "share" / "uv" / "python" / found[0].name),
                  (Path(a.uv_cache_from or os.path.join(h, ".cache", "uv")), Path(self.th) / ".cache" / "uv"),
                  (Path(a.hub_from or os.path.join(h, ".cache", "huggingface", "hub")),
                   Path(self.th) / ".cache" / "huggingface" / "hub")]
        t0 = time.monotonic()
        for src, dst in clones:
            if not src.is_dir():
                raise CheckFailed("%s isn't there to clone" % src.name)
            clone_tree(src, dst)
            bad = links_leaving(dst)
            if bad and dst.name != "uv":
                raise Refused("%d links in the clone of %s lead out of it" % (len(bad), src.name))
            if bad:
                self.notes.append("the uv cache clone holds %d links leading out of it (uv's own build "
                                  "environments); uv reads them, nothing writes through them offline" % len(bad))
        clone_s = round(time.monotonic() - t0, 1)
        uv = a.uv or next((u for u in ("/opt/homebrew/bin/uv", "/usr/local/bin/uv") if os.path.isfile(u)), None)
        if not uv:
            raise CheckFailed("uv isn't there: name it with --uv")
        pr = self.call([uv, "tool", "install", "--offline", "--python", PYTHON_VERSION, a.wheel], "uv-tool-install",
                       timeout=900)
        if pr.rc != 0:
            raise CheckFailed("uv tool install exited %d" % pr.rc)
        tool_s = pr.wall_s
        write_profile(self.th, self.profile())
        if a.dry_run:                               # setup's plan only: it writes nothing
            pr = self.call(self.hayfind("setup", "--plan", "--venv"), "setup-plan", timeout=600)
            if pr.rc != 0:
                raise CheckFailed("hayfind setup --plan exited %d" % pr.rc)
            return {"clone_s": clone_s, "uv_tool_install_s": tool_s, "setup_s": None, "setup_plan_lines":
                    len(pr.out.splitlines()), "wheel_sha256": sha256_file(a.wheel)}
        pr = self.call(self.hayfind("setup", "--venv"), "setup", timeout=7200)
        steps = [int(m.group(1)) for m in (STEP_LINE.match(ln) for ln in pr.out.splitlines()) if m]
        if pr.rc != 0:
            raise CheckFailed("hayfind setup exited %d" % pr.rc)
        return {"clone_s": clone_s, "uv_tool_install_s": tool_s, "setup_s": pr.wall_s,
                "setup_steps_said": sorted(set(steps)), "wheel_sha256": sha256_file(a.wheel)}

    def install_sizes(self):
        th = Path(self.th)
        out = {"app": du_kib(th / ".local" / "share" / "uv" / "tools" / "hayfind"),
               "code": du_kib(os.path.realpath(os.path.join(self.state, "code"))) if os.path.exists(
                   os.path.join(self.state, "code")) else 0,
               "python": sum(du_kib(p) for p in (th / ".local" / "share" / "uv" / "python").glob("cpython-*")
                             if p.is_dir() and not p.is_symlink()),
               "venv": du_kib(os.path.join(self.state, "venv")), "models": {}}
        hub = th / ".cache" / "huggingface" / "hub"
        for key in (self.embedder, TIERS[self.a.tier]["reranker"]):
            fact = self.download_fact(key) if key else None
            if fact:
                snap = hub / ("models--" + fact["repo"].replace("/", "--")) / "snapshots" / fact["revision"]
                out["models"][key] = {"snapshot_kib": du_kib(snap, follow=True), "download_bytes": fact.get("bytes"),
                                      "download_files": fact.get("files")}
        return out

    def download_fact(self, key):
        """tiers.json's record of what setup downloads for model `key`, from the installed package."""
        for p in (Path(self.th) / ".local" / "share" / "uv" / "tools" / "hayfind").glob(
                "lib/python*/site-packages/hayfind/tiers.json"):
            try:
                return (json.loads(p.read_text(encoding="utf-8"))["models"].get(key) or {}).get("download")
            except (OSError, ValueError, KeyError):
                return None
        return None

    def collect(self, state):
        pr = self.call(self.hayfind("collect", "--json"), "collect", env=self.env(state), timeout=7200)
        if pr.rc != 0:
            raise CheckFailed("collect exited %d" % pr.rc)
        doc = _last_json(pr.out) or {}
        changed = doc.get("docs_changed")
        if changed != self.docs:
            raise CheckFailed("collect changed %s documents, not %d" % (changed, self.docs))
        return {"wall_s": pr.wall_s, "docs_changed": changed, "chunks": doc.get("chunks_added"),
                "redactions": doc.get("redactions"), "docs_per_s": round(changed / pr.wall_s, 1),
                "max_rss_mb": pr.max_rss_mb, "peak_footprint_mb": pr.peak_footprint_mb}

    def embed(self, state):
        env = self.env(state)
        attempts, exits, waited, run_s, slices = 0, [], 0.0, 0.0, []
        t_start = time.monotonic()
        peaks, rss = [], []
        while True:
            attempts += 1
            if attempts > EMBED_TRIES:
                raise CheckFailed("embed didn't finish in %d tries (exits %s)" % (EMBED_TRIES, exits))
            waited += self.wait_gpu(env)
            base = time.monotonic() - t_start

            def on_line(t, ln, base=base):
                m = PROGRESS.match(ln)
                if m:
                    slices.append({"t_s": round(base + t, 1), "done": int(m.group(2)), "total": int(m.group(3))})

            pr = self.call(self.hayfind("embed", "run", "--model", "main", "--full", "--wait-gpu", "30"), "embed",
                           env=env, timeout=86400, on_line=on_line)
            exits.append(pr.rc)
            run_s += pr.wall_s
            peaks.append(pr.peak_footprint_mb)
            rss.append(pr.max_rss_mb)
            if pr.rc == 0:
                break
            if pr.rc in (EMBED_EXIT_YIELDED, EMBED_EXIT_BUSY):
                continue
            if pr.rc == EMBED_EXIT_BATTERY:
                w0 = time.monotonic()
                self.call(self.hayfind("wait-ac"), "wait-ac", env=env, timeout=86400)
                waited += time.monotonic() - w0
                continue
            raise CheckFailed("embed exited %d" % pr.rc)
        wall = round(time.monotonic() - t_start, 1)
        perf = perf_records(state)
        out = {"wall_s": wall, "run_s": round(run_s, 1), "waited_s": round(waited, 1), "attempts": attempts,
               "exits": exits, "docs_per_s": round(self.docs / run_s, 2) if run_s else None,
               "slices": slice_rates(slices), "max_rss_mb": max([x for x in rss if x] or [0]) or None,
               "peak_footprint_polled_mb": max([x for x in peaks if x] or [0]) or None}
        out.update(perf)
        return out

    def search_phase(self, phase, mode, queries, qrels):
        """The 300 queries in `mode`: the first cold (after server stop), the rest warm; then 60 s idle and the
        server's memory; then server stop."""
        self.phase = "search-" + phase
        env = self.env()
        self.server_stop(env)
        rankings, per, busy, modes, reranked = {}, [], 0, {}, 0
        qids = sorted(queries, key=_id_key)
        gpu = mode != "exact"                       # an exact search loads no model and takes no GPU lock (exact.py)
        for i, qid in enumerate(qids):
            if i == 0 and gpu:
                self.wait_gpu(env)
            argv = self.hayfind("search", "--json", "--no-log", "-k", str(K)) \
                + {"fast": ["--fast"], "exact": ["--exact"]}.get(mode, []) + ["--", queries[qid]]
            for _try in range(SEARCH_BUSY_TRIES):
                pr = self.call(argv, "search-%s-%s" % (phase, qid), env=env, timeout=1800)
                if gpu and pr.rc == 4 and "busy" in pr.err:
                    busy += 1
                    self.wait_gpu(env)
                    continue
                break
            if pr.rc not in (0, 1):
                raise CheckFailed("search %s exited %d" % (qid, pr.rc))
            resp = json.loads(pr.out) if pr.out.strip() else {}
            ranked = [c for c in (corpus_id(r) for r in resp.get("results") or []) if c]
            rankings[qid] = ranked
            used = resp.get("mode_used")
            modes[used] = modes.get(used, 0) + 1
            top = (resp.get("results") or [])[:20]
            if top and all(r.get("score_rr") is not None for r in top):
                reranked += 1
            t = resp.get("timings") or {}
            per.append({"qid": qid, "client_ms": round(pr.wall_s * 1000, 1), "server_ms": t.get("total_ms"),
                        "load_ms": t.get("load_ms"), "rerank_ms": t.get("rerank_ms"), "mode_used": used,
                        "returned": len(ranked)})
        means, scores = score_rankings(rankings, qrels)
        for row in per:
            row.update({k: round(v, 4) for k, v in scores[row["qid"]].items()})
        pid = self.server_pid(env)
        peak = footprint_mb(pid)[1] if pid else None
        time.sleep(self.a.idle_wait)
        idle = footprint_mb(pid)[0] if pid else None
        self.server_stop(env)
        write_answers(self.out / ("answers-%s.jsonl" % phase), rankings)
        self.rankings[phase] = rankings
        warm = per[1:]
        cold = {k: per[0][k] for k in ("client_ms", "server_ms", "load_ms")} if per else None
        return {"mode": mode, "queries": len(qids), "cold": cold,
                "warm": {"client_ms": summary(r["client_ms"] for r in warm),
                         "server_total_ms": summary(r["server_ms"] for r in warm)},
                "busy_retries": busy, "modes_used": modes, "reranked_top20": reranked, "quality": means,
                "server_peak_mb": peak, "idle": {"after_s": self.a.idle_wait, "phys_footprint_mb": idle},
                "per_query": per}

    def fused(self, of, queries, qrels):
        """The fused list of every query, from the `of` phase's list (the vectors' alone: full on a tier without a
        reranker, fast on one with) and the exact phase's: written as answers-fused.jsonl, so score reads it like
        any answers file, and returned as result.json's fused."""
        rankings = fused_rankings(self.rankings[of], self.rankings["exact"], sorted(queries, key=_id_key))
        write_answers(self.out / "answers-fused.jsonl", rankings)
        return fused_result(of, rankings, qrels)

    def server_pid(self, env):
        pr = self.call(self.hayfind("server", "status"), "server-status", env=env, timeout=60)
        doc = _last_json(pr.out) or {}
        pid = (doc.get("server") or {}).get("pid")
        return pid if isinstance(pid, int) else None

    def server_stop(self, env):
        pid = self.server_pid(env)
        self.call(self.hayfind("server", "stop"), "server-stop", env=env, timeout=120)
        if pid:
            for _ in range(600):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                except PermissionError:
                    break
                time.sleep(0.1)

    # -- the conditions

    def recorder(self):
        """The conditions recorder for this run (bench_conditions.Recorder), or None: with --no-conditions, with fake
        models (their timings mean nothing), or when the caller built the options without these flags. Its readers
        are tried once first, so a broken one stops the run before it waits or installs anything more."""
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
                          series=str(self.out / "conditions-series.csv"), also=lambda: server_pids(self.th))
        problems = rec.probe()
        if problems:
            raise CheckFailed("the conditions readers: " + "; ".join(problems))
        return rec

    def conditions(self, rec):
        """The block result.json holds: published_conditions() of it, since a published set is made from
        result.json. The whole block goes to OUT/conditions-full.json, local only like the logs."""
        block = rec.result(work={"documents": self.docs * self.a.builds})
        write_json(self.out / "conditions-full.json", block)
        return published_conditions(block)

    # -- the whole run

    def run(self):
        a = self.a
        corpus, queries, qrels, man = load_data(a.data)
        hashes = hash_check(man["files"])
        if hashes != "match" and not a.accept_other_data:
            raise CheckFailed("the data's hashes aren't the published ones (%s): --accept-other-data runs anyway"
                              % hashes)
        self.docs = len(corpus)
        if (self.out / "result.json").exists():
            raise Refused("%s holds a result already: give each run its own --out" % self.out)
        self.make_home()
        result = {"contract": CONTRACT, "version": SCRIPT_VERSION, "run": a.label, "fake_models": bool(a.fake_models),
                  "started_utc": utc_now(), "machine": machine(), "notes": self.notes, "script_sha256": SCRIPT_SHA256,
                  "dataset": {"repos": [CORPUS_REPO, QRELS_REPO],
                              "revisions": {k: v["revision"] for k, v in man["sources"].items()},
                              "files": {k: v["sha256"] for k, v in man["files"].items()}, "counts": man["counts"],
                              "hashes_match": hashes},
                  "profile": {"tier": a.tier, "embedder": self.embedder,
                              "reranker": TIERS[a.tier]["reranker"],
                              "gpu_lock": "shared" if self.lock_dir and not _inside(self.lock_dir, self.th)
                              else "the test home's own"},
                  "install": {"measured": None, "reported": None, "sizes_kib": None}}
        if a.install_figures:
            result["install"]["reported"] = json.loads(Path(a.install_figures).read_text(encoding="utf-8"))
        threading.Thread(target=self.sampler, daemon=True).start()
        try:
            self.phase = "prepare"
            prepare(a.data, os.path.join(self.th, "corpus"))
            if a.fake_models:
                self.make_state(self.state)
                write_profile(self.th, self.profile())
                result["hayfind"] = {"wheel_sha256": None, "version": _version_of(a.hayfind_src)}
            else:
                self.phase = "install"
                result["install"]["measured"] = self.install()
                result["install"]["sizes_kib"] = self.install_sizes()
                result["hayfind"] = {"wheel_sha256": result["install"]["measured"]["wheel_sha256"],
                                     "version": self._installed_version()}
                if a.dry_run:
                    result["dry_run"] = True
                    return self.finish(result)
            result["tools"] = {"scanner": self.scanner_said()}
            rec = self.recorder()
            if rec is not None:
                self.phase = "cool"
                rec.wait_until_cool(max_wait=getattr(a, "gate", COOL_WAIT_S))
            with rec if rec is not None else contextlib.nullcontext():
                self.measure(result, queries, qrels)
            if rec is not None:
                result["conditions"] = self.conditions(rec)
            if a.builds > 1 and not a.keep_builds:
                for n in range(2, a.builds + 1):
                    shutil.rmtree(os.path.join(self.th, ".hayfind-b%d" % n), ignore_errors=True)
        except BaseException as e:                  # what was measured before the failure, for the record
            result["failed"] = "%s: %s" % (type(e).__name__, e)
            try:
                self.finish(result, "result-failed.json")
            except (OSError, CheckFailed):
                pass
            raise
        finally:
            self._stop.set()
            self.phase = "end"
            if os.path.isdir(self.state):           # a run that failed mid-search lets go of the GPU at once
                try:
                    self.server_stop(self.env())
                except (OSError, subprocess.SubprocessError, CheckFailed):
                    pass
        return self.finish(result)

    def measure(self, result, queries, qrels):
        """The timed part: the builds, then each search phase and the fused list, into `result`."""
        a = self.a
        builds = []
        for n in range(1, a.builds + 1):
            state = self.state if n == 1 else os.path.join(self.th, ".hayfind-b%d" % n)
            if n > 1:
                self.make_state(state)
            self.phase = "collect-%d" % n
            c = self.collect(state)
            self.phase = "embed-%d" % n
            e = self.embed(state)
            sizes = index_sizes(state)
            builds.append({"n": n, "collect": c, "embed": e, "index_kib": sizes,
                           "index_kib_per_10k": round(sizes["total"] * 10000.0 / self.docs)})
        result["builds"] = builds
        result["throttling"] = throttling(builds, self.samples)
        result["search"] = {}
        if TIERS[a.tier]["reranker"]:
            result["search"]["full"] = self.search_phase("full", "full", queries, qrels)
            result["search"]["fast"] = self.search_phase("fast", "fast", queries, qrels)
            bad = queries and result["search"]["full"]["reranked_top20"] < len(queries)
            if bad:
                self.notes.append("%d of %d full searches came back without the reranker's scores on their top "
                                  "20: the with-reranker figures are marked"
                                  % (len(queries) - result["search"]["full"]["reranked_top20"], len(queries)))
                result["search"]["full"]["marked"] = True
        else:
            result["search"]["full"] = self.search_phase("full", "full", queries, qrels)
            self.notes.append("tier %s has no reranker: a full search is a fast one, so it ran once" % a.tier)
        result["search"]["exact"] = self.search_phase("exact", "exact", queries, qrels)
        result["fused"] = self.fused("fast" if TIERS[a.tier]["reranker"] else "full", queries, qrels)

    def finish(self, result, name="result.json"):
        self._stop.set()
        result["samples"] = self.samples
        result["ended_utc"] = utc_now()
        result["wall_s"] = round(time.monotonic() - self.t0, 1)
        write_result(self.out / name, result, [self.home, self.th, os.path.realpath(self.th)])
        return result

    def hayfind_src(self):
        """The folder that holds the package measured: --hayfind-src's, or the installed one's ("" when none is)."""
        if self.a.fake_models:
            return self.a.hayfind_src
        for p in (Path(self.th) / ".local" / "share" / "uv" / "tools" / "hayfind").glob(
                "lib/python*/site-packages/hayfind/__init__.py"):
            return str(p.parent.parent)
        return ""

    def _installed_version(self):
        src = self.hayfind_src()
        return _version_of(src) if src else None


def _version_of(src):
    try:
        m = re.search(r'__version__ = "([^"]+)"', (Path(src) / "hayfind" / "__init__.py").read_text(encoding="utf-8"))
        return m.group(1) if m else None
    except OSError:
        return None


def _last_json(text):
    """The last JSON object in a command's output (a whole-output object, else the last line that parses)."""
    try:
        v = json.loads(text)
        return v if isinstance(v, dict) else None
    except ValueError:
        pass
    for ln in reversed(text.splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                return json.loads(ln)
            except ValueError:
                continue
    return None


def perf_records(state):
    """Embed's own perf records of this state folder, summed: chunks, tokens, load and encode seconds, the peak."""
    recs = []
    for p in sorted(Path(state, "vec").glob("*/perf-*.json")):
        try:
            recs.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    if not recs:
        return {"perf_records": 0}
    num = lambda k: sum(float(r.get(k) or 0) for r in recs)        # noqa: E731
    enc = num("embed_s")
    return {"perf_records": len(recs), "chunks": int(num("chunks")), "tokens": int(num("tokens")),
            "load_s": round(num("load_s"), 1), "encode_s": round(enc, 1),
            "tok_s": round(num("tokens") / enc) if enc else None,
            "peak_footprint_mb": max(int(r.get("peak_footprint_mb") or 0) for r in recs) or None,
            "device": sorted(set(str(r.get("device")) for r in recs if r.get("device")))}


def slice_rates(slices):
    """Each 512-text slice's own rate (texts a second), from embed's progress lines and their arrival times."""
    out, prev_t, prev_done = [], 0.0, 0
    for s in slices:
        dt_s = s["t_s"] - prev_t
        done = s["done"] - prev_done if s["done"] >= prev_done else s["done"]
        out.append({"t_s": s["t_s"], "done": s["done"], "total": s["total"],
                    "texts_per_s": round(done / dt_s, 2) if dt_s > 0 else None})
        prev_t, prev_done = s["t_s"], s["done"]
    return out


def throttling(builds, samples):
    """'throttled' only when a thermal warning appeared or the last build's slices ran clearly slower than the
    first build's same slices (the same texts, so the same lengths); else 'not seen'."""
    warn = [s for s in samples if s.get("thermal") not in ("nominal", "unknown", None)
            or s.get("thermal_state") in ("serious", "critical")]
    ratio = None
    if len(builds) > 1:
        first = [s.get("texts_per_s") for s in builds[0]["embed"]["slices"]]
        last = [s.get("texts_per_s") for s in builds[-1]["embed"]["slices"]]
        pairs = [f / l for f, l in zip(first, last) if f and l]
        ratio = round(percentile(pairs, 50), 3) if pairs else None
    if warn:
        return {"verdict": "throttled", "why": "%d samples above nominal" % len(warn),
                "slice_ratio_last_vs_first": ratio}
    if ratio is not None and ratio >= THROTTLE_RATIO:
        return {"verdict": "throttled", "why": "the last build ran %.2fx slower on the same slices" % ratio,
                "slice_ratio_last_vs_first": ratio}
    return {"verdict": "not seen", "why": "no thermal warning%s" % (
        "; the last build ran %.2fx the first build's time on the same slices" % ratio if ratio else
        ", and one build only" if len(builds) < 2 else ""), "slice_ratio_last_vs_first": ratio}


def write_answers(path, rankings):
    with open(str(path), "w", encoding="utf-8") as f:
        for qid in sorted(rankings, key=_id_key):
            f.write(canonical_line({"qid": qid, "ranked": rankings[qid]}))


def private_strings(text, forbidden):
    """Which of `forbidden` (the account's home, the test home) appear in `text`, and whether a home folder path
    does: a result names none of them."""
    found = [s for s in forbidden if s and s in text]
    if re.search(r"/Users/[^/\s\"]+/", text):
        found.append("a /Users/<name>/ path")
    return found


def write_result(path, result, forbidden):
    text = json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True)
    bad = private_strings(text, forbidden)
    if bad:
        raise CheckFailed("the result names %d private strings (a path or the account); not written" % len(bad))
    write_json(path, result)


def read_answers(path):
    out = {}
    for row in read_jsonl(path):
        out[str(row["qid"])] = [str(x) for x in row.get("ranked") or []]
    return out

# ------------------------------------------------------------------ the published set


def names_of(account, full_name, hosts):
    """The names a published set must not hold, from an account's name, its full name (whole, and each run of
    letters in it of NAME_PART_MIN or more on its own) and a Mac's names (each as given, and its first label, so
    "name.local" counts as "name")."""
    full_name = (full_name or "").strip()
    names = [account, full_name] + [w for w in re.findall(r"[^\W\d_]+", full_name) if len(w) >= NAME_PART_MIN]
    for h in hosts:
        h = (h or "").strip()
        names += [h, h.split(".")[0]]
    return [n for n in dict.fromkeys(n.strip() for n in names if n) if n]


def own_names():
    """names_of the account running this (its name and full name from the password database) and this Mac (its
    host name, and the computer name and local host name System Settings shows under Sharing, read best effort)."""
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


def query_text_places(obj):
    """The keys, one a place, under which `obj` holds what could be a query's text: a key in QUERY_TEXT_KEYS
    anywhere, or a "queries" that isn't a count. A run's result holds query ids (qid) and counts only. Only these
    keys are named, never the keys above them, which may be anything."""
    out = []
    if isinstance(obj, dict):
        for k in sorted(obj, key=str):
            if k in QUERY_TEXT_KEYS:
                out.append(k)
            elif k == "queries" and not (isinstance(obj[k], int) and not isinstance(obj[k], bool)):
                out.append(k)
            out += query_text_places(obj[k])
    elif isinstance(obj, list):
        for v in obj:
            out += query_text_places(v)
    return out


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


def _plain(s):
    """`s` as query texts are compared: in any letter case, its runs of white space as one space."""
    return " ".join(s.split()).casefold()


def query_texts(data_dir):
    """(every query's text in `data_dir`/queries.jsonl, the folder fetch wrote, as _plain gives it; the file's
    sha256)."""
    path = Path(data_dir) / "queries.jsonl"
    try:
        rows = read_jsonl(path)
        sha = sha256_file(path)
    except (OSError, ValueError) as e:
        raise CheckFailed("the --data folder has no queries.jsonl to read (%s)" % type(e).__name__)
    texts = [_plain(r["text"]) for r in rows if isinstance(r, dict) and isinstance(r.get("text"), str)]
    texts = [t for t in dict.fromkeys(texts) if t]
    if not texts:
        raise CheckFailed("the --data folder's queries.jsonl holds no query text")
    return texts, sha


def query_text_values(result, texts):
    """How many of `texts` (query_texts') appear inside a string of `result`, a key or a value."""
    blob = "\0".join(_plain(s) for s in strings_in(result))
    return sum(1 for t in texts if t in blob)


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
    if result.get("dry_run"):
        raise CheckFailed("%s is a dry run: it measured no index or search" % name)
    label = result.get("run")
    if not isinstance(label, str) or not label.strip():
        raise CheckFailed("%s has no run label" % name)
    places = query_text_places(result)
    if places:
        keys = sorted(set(places))
        raise CheckFailed("%s holds what could be a query's text, at %d place%s, under the key%s %s"
                          % (name, len(places), "" if len(places) == 1 else "s", "" if len(keys) == 1 else "s",
                             " and ".join('"%s"' % k for k in keys)))
    return label


def user_folders(text):
    """Whether `text` names a folder in /Users other than Shared, with or without a slash after it, in any letter
    case: a home folder, the account's or another's."""
    return any(m.rstrip(".").lower() != "shared"
               for m in re.findall(r"/Users/([^/\s\"'`$<>{}()\[\],;:*|\\]+)", text, re.I))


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
        kinds.append("a time of day (a set keeps a run's start and end as dates only)")
    return kinds


def dates_only(result):
    """`result` with its start and end (SET_DATE_KEYS) cut to their UTC dates, in place. A value that doesn't start
    with a date is left as it is, for set_private_strings to judge."""
    if isinstance(result, dict):
        for k in SET_DATE_KEYS:
            v = result.get(k)
            if isinstance(v, str) and re.match(r"\d{4}-\d{2}-\d{2}(?:T|$)", v):
                result[k] = v[:10]
    return result


def combine(paths, out, refuse=(), home=None, names=None, data=None):
    """Write the runs in `paths` (result.json files) to `out` as one set: {"contract": SET_CONTRACT, "version":
    SET_VERSION, "runs": [...]}, the runs in label order, the keys sorted, each run's start and end cut to their
    dates (dates_only). `home` and `names` default to the account's home folder and own_names(); `refuse` adds
    names. With `data` (the folder fetch wrote), a run is also refused if it holds one of its queries' texts
    anywhere, or names other queries' hash. Each input's private strings, a time of day among them, are looked for
    first, so no later message can repeat one. Returns the labels written."""
    home = home or account_home()
    names = list(own_names() if names is None else names) + list(refuse)
    out = Path(out)
    if os.path.lexists(str(out)):
        raise Refused("%s is there already: a set is never written over a file" % out.name)
    if not out.parent.is_dir():
        raise CheckFailed("the folder for %s isn't there" % out.name)
    if not paths:
        raise CheckFailed("give the result.json files to combine")
    texts, queries_sha = query_texts(data) if data is not None else (None, None)
    runs, labels = [], {}
    for p in paths:
        name = os.path.basename(os.path.dirname(os.path.abspath(str(p)))) + "/" + os.path.basename(str(p))
        try:
            text = Path(p).read_text(encoding="utf-8")
            result = json.loads(text)
        except (OSError, ValueError) as e:
            raise CheckFailed("%s can't be read as JSON (%s)" % (name, type(e).__name__))
        dates_only(result)
        kinds = set_private_strings(result, home, names)
        if kinds:
            raise CheckFailed("%s names %s; not combined" % (name, " and ".join(kinds)))
        if texts is not None:                                  # before check_run_result, which repeats some values
            found = query_text_values(result, texts)
            if found:
                raise CheckFailed("%s holds the text of %d of the --data folder's queries; not combined"
                                  % (name, found))
            dataset = result.get("dataset") if isinstance(result, dict) else None
            files = dataset.get("files") if isinstance(dataset, dict) else None
            if isinstance(files, dict) and files.get("queries.jsonl") not in (None, queries_sha):
                raise CheckFailed("%s ran on other queries than the --data folder's (their sha256 differ)" % name)
        label = check_run_result(result, name)
        if label in labels:
            raise CheckFailed("%s and %s are both labelled %s" % (labels[label], name, label))
        labels[label] = name
        runs.append(result)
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


def table(results):
    """One Markdown table, a row per run: nDCG@10, Recall@10, index time and docs a second, peak memory, the index
    per 10,000 documents, cold and warm search. The run, Mac and model cells are plain text (_cell_text)."""
    head = ("| Run | Mac | Models | nDCG@10 | Recall@10 | Index time | Docs/s | Peak memory | Index per 10k docs | "
            "Cold search | Warm search (p50) |")
    rows = [head, "|" + "---|" * 11]
    for r in results:
        b = (r.get("builds") or [{}])[0]
        s = (r.get("search") or {}).get("full") or {}
        q = s.get("quality") or {}
        m = r.get("machine") or {}
        e = b.get("embed") or {}
        peak = max([x for x in (e.get("peak_footprint_mb"), s.get("server_peak_mb")) if x] or [0])
        models = r["profile"]["embedder"] + (" + " + r["profile"]["reranker"] if r["profile"].get("reranker") else "")
        rows.append("| %s | %s, %s GB | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            _cell_text(r.get("run")), _cell_text(m.get("chip")), _cell_text(m.get("memory_gib")), _cell_text(models),
            _f(q.get("ndcg@10"), 3),
            _f(q.get("recall@10"), 3),
            _mins((b.get("collect") or {}).get("wall_s", 0) + (e.get("run_s") or 0)), _f(e.get("docs_per_s"), 1),
            _gib(peak), _mib(b.get("index_kib_per_10k")), _secs((s.get("cold") or {}).get("client_ms")),
            _secs(((s.get("warm") or {}).get("client_ms") or {}).get("p50"))))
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


def _f(v, n):
    return "-" if v is None else ("%." + str(n) + "f") % v


def _mins(s):
    return "-" if not s else "%.1f min" % (s / 60.0)


def _gib(mb):
    return "-" if not mb else "%.1f GiB" % (mb / 1024.0)


def _mib(kib):
    return "-" if not kib else "%.0f MiB" % (kib / 1024.0)


def _secs(ms):
    return "-" if ms is None else "%.2f s" % (ms / 1000.0)

# ------------------------------------------------------------------ the command line


def _tier_help():
    return "the models: " + "; ".join(
        "%s, %s%s" % (t, TIERS[t]["embedder"], " with the %s reranker" % TIERS[t]["reranker"]
                      if TIERS[t]["reranker"] else " and no reranker") for t in sorted(TIERS)) \
        + " (large wants a Mac with 48 GB)"


def build_parser(embedders=None):
    """The command line. run's options keep their names and defaults: both Macs' runs use a pinned copy of this
    script, and their result files must combine as they are. `embedders`, when given, are the only values run's
    --embedder takes: main passes a tier's own, so argparse refuses another in its own words."""
    ap = argparse.ArgumentParser(prog="bench_scifact.py", description="hayfind on SciFact")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("fetch", help="download SciFact once and check it")
    p.add_argument("--data", required=True)
    p = sub.add_parser("prepare", help="write the corpus as one text file per abstract")
    p.add_argument("--data", required=True)
    p.add_argument("--corpus", required=True)
    p = sub.add_parser("run", help="install, index and search in a test home, and measure")
    p.add_argument("--data", required=True, metavar="DIR",
                   help="the folder fetch wrote: corpus.jsonl, queries.jsonl, test.tsv and MANIFEST.json")
    p.add_argument("--test-home", required=True, metavar="DIR",
                   help="a new or empty folder that becomes HOME for every hayfind and uv command; refused, among "
                        "other cases, if it is the account's home folder or holds it, lies in a protected or "
                        "synced folder, or holds files this script didn't make")
    p.add_argument("--tier", required=True, choices=sorted(TIERS), help=_tier_help())
    p.add_argument("--embedder", metavar="KEY", choices=embedders,
                   help="another embedder the tier offers (small: voyage-4-nano)")
    p.add_argument("--label", required=True, metavar="NAME",
                   help="the run's name in result.json and the table; combine orders a set's runs by it")
    p.add_argument("--out", required=True, metavar="DIR",
                   help="where result.json, answers-<phase>.jsonl and logs/ go (a run that fails writes "
                        "result-failed.json); refused if it holds a result already")
    p.add_argument("--wheel", metavar="FILE",
                   help="a real run: install this hayfind wheel in the test home first, as a new user does, with "
                        "the account's uv Python, uv cache and model cache cloned in (nothing downloads)")
    p.add_argument("--fake-models", action="store_true",
                   help="a pipeline check instead: hayfind from a source tree with fake models (needs "
                        "--hayfind-src and --venv-python); its numbers mean nothing and combine refuses it")
    p.add_argument("--hayfind-src", metavar="DIR",
                   help="with --fake-models: the folder holding the hayfind package (a checkout's src)")
    p.add_argument("--venv-python", metavar="FILE",
                   help="with --fake-models: the Python hayfind's venv commands (embed, the search server) run "
                        "on, one with numpy and sqlite-vec")
    p.add_argument("--gpu-lock-dir", metavar="DIR",
                   help="the GPU lock folder the run uses (default the test home's own); one outside the test "
                        "home needs --share-gpu-lock")
    p.add_argument("--share-gpu-lock", action="store_true",
                   help="take turns on --gpu-lock-dir with the hayfind that owns it, by the lock's own rules (a "
                        "search waits for the GPU, an embed yields to a search): for real models on a Mac where "
                        "hayfind already runs")
    p.add_argument("--builds", type=int, default=1, metavar="N",
                   help="build the index N times back to back, to see whether it slows as the Mac warms; "
                        "searches and sizes are the first build's (default 1)")
    p.add_argument("--keep-builds", action="store_true",
                   help="keep the later builds' state folders in the test home (by default they are removed)")
    p.add_argument("--install-figures", metavar="FILE",
                   help="a JSON file of install figures measured elsewhere (a cold install, say), recorded as "
                        "install.reported")
    p.add_argument("--python-from", metavar="DIR",
                   help="with --wheel: the folder holding uv's CPython %s to clone (default the account's "
                        "~/.local/share/uv/python)" % PYTHON_VERSION)
    p.add_argument("--uv-cache-from", metavar="DIR",
                   help="with --wheel: the uv cache to clone (default the account's ~/.cache/uv)")
    p.add_argument("--hub-from", metavar="DIR",
                   help="with --wheel: the Hugging Face hub cache to clone (default the account's "
                        "~/.cache/huggingface/hub)")
    p.add_argument("--uv", metavar="FILE",
                   help="with --wheel: the uv to run (default /opt/homebrew/bin/uv, else /usr/local/bin/uv)")
    p.add_argument("--no-sandbox", dest="sandbox", action="store_false",
                   help="don't run hayfind and uv under sandbox-exec with the network denied; only for a caller "
                        "that runs this script in such a sandbox already (sandboxes don't nest)")
    p.add_argument("--sandbox-rules", metavar="FILE",
                   help="more sandbox rules, appended to the network-denying ones")
    p.add_argument("--accept-other-data", action="store_true",
                   help="run even if the data's hashes aren't the published ones (the result says so)")
    p.add_argument("--idle-wait", type=float, default=IDLE_READ_S, metavar="S",
                   help="seconds after a search phase's last search before the idle server's memory is read "
                        "(default %(default)s)")
    p.add_argument("--sensors", metavar="CMD",
                   help="a command printing the Mac's die temperature, fans and system power for the conditions block "
                        "(bench_conditions.py's reader format, such as \"python3 scripts/bench_conditions.py "
                        "macmon\"; default $%s); without one they're not recorded" % SENSORS_ENV)
    p.add_argument("--sensors-label", metavar="TEXT",
                   help="where --sensors' readings come from, in words, for the run file (needed unless --sensors is "
                        "bench_conditions.py's built-in macmon reader)")
    p.add_argument("--gate", type=float, default=COOL_WAIT_S, metavar="S",
                   help="after the install, wait at most this long for the Mac to be cool and idle before timing "
                        "(default %(default)g; a run that starts without it isn't clean)")
    p.add_argument("--no-conditions", action="store_true",
                   help="record no conditions block (a trial run: its timings can't be published)")
    p.add_argument("--dry-run", action="store_true",
                   help="with --wheel: clone the caches, install the app and print setup's plan, then stop")
    p = sub.add_parser("score", help="nDCG@10, Recall@10, Recall@50 and MRR@10 of answers files")
    p.add_argument("--data", required=True)
    p.add_argument("answers", nargs="+")
    p = sub.add_parser("combine", help="put runs' result.json files into one set file, the one to publish")
    p.add_argument("--out", required=True, metavar="FILE",
                   help="the set file to write; refused if it is there already")
    p.add_argument("--refuse", action="append", default=[], metavar="NAME",
                   help="another name the set must not hold, such as the other Mac's host or account name "
                        "(repeatable; at least %d characters; matched as a whole word in any letter case)"
                        % NAME_MIN)
    p.add_argument("--data", metavar="DIR",
                   help="the folder fetch wrote: a run is also refused if any string in it, a key or a value, holds "
                        "one of its queries' texts (in any letter case), or if it ran on other queries. Without it, "
                        "only the keys that would hold a query's text are looked for")
    p.add_argument("results", nargs="+", metavar="RESULT.json")
    p = sub.add_parser("table", help="a summary table (Markdown) from result files or set files")
    p.add_argument("results", nargs="+")
    return ap


def main(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 2
    try:
        if a.cmd == "fetch":
            man = fetch(a.data)
            print(json.dumps({"counts": man["counts"], "files": man["files"], "sources": man["sources"],
                              "hashes": man["hashes"], "requests": man["requests_this_run"]}, indent=1, sort_keys=True))
            return 0
        if a.cmd == "prepare":
            print(json.dumps(prepare(a.data, a.corpus), sort_keys=True))
            return 0
        if a.cmd == "score":
            _c, _q, qrels, _m = load_data(a.data)
            for path in a.answers:
                means, _per = score_rankings(read_answers(path), qrels)
                print(json.dumps({"answers": os.path.basename(path), "quality": means}, sort_keys=True))
            return 0
        if a.cmd == "table":
            print(table(load_results(a.results)))
            return 0
        if a.cmd == "combine":
            short = [n for n in a.refuse if len(n.strip()) < NAME_MIN]
            if short:
                ap.error("--refuse takes names of %d characters or more" % NAME_MIN)
            labels = combine(a.results, a.out, refuse=a.refuse, data=a.data)
            print(json.dumps({"set": os.path.basename(a.out), "runs": labels}, sort_keys=True))
            return 0
        if a.embedder is not None and a.embedder not in tier_embedders(a.tier):
            build_parser(tier_embedders(a.tier)).parse_args(argv)     # refused: argparse names the tier's (exit 2)
            return 2
        if a.builds < 1:
            ap.error("--builds is 1 or more")
        if a.fake_models == bool(a.wheel):
            ap.error("give --wheel (a real install) or --fake-models (with --hayfind-src and --venv-python)")
        if a.fake_models and not (a.hayfind_src and a.venv_python):
            ap.error("--fake-models needs --hayfind-src and --venv-python")
        if a.dry_run and not a.wheel:
            ap.error("--dry-run is for a run with --wheel")
        result = Runner(a).run()
        print(table([result]))
        return 0
    except Refused as e:
        say("refused: %s" % e)
        return 3
    except (CheckFailed, FetchError) as e:
        say("failed: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
