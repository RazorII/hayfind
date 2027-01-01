#!/usr/bin/env python3
"""bench_files.py: how well hayfind finds the right file or PDF, on documents and questions this script makes
itself, the same on every Mac; rerunnable on any Mac hayfind runs on.

Why the set is made up, what that gives and what it can't show: docs/benchmarks.md, section Files and PDFs.

    python3 scripts/bench_files.py generate --out DIR
    python3 scripts/bench_files.py run      --test-home DIR --tier small|medium|large [--embedder KEY]
                                            --label NAME --out DIR
                                            (--wheel FILE | --fake-models --hayfind-src DIR --venv-python FILE)
                                            [--gpu-lock-dir DIR --share-gpu-lock]
                                            [--sensors CMD --sensors-label TEXT] [--gate S]
                                            [--no-conditions]
    python3 scripts/bench_files.py compare  RESULT.json|SET.json ...
    python3 scripts/bench_files.py grade    DIR ANSWERS.jsonl
    python3 scripts/bench_files.py combine  --out FILE [--refuse NAME ...] RESULT.json ...
    python3 scripts/bench_files.py table    RESULT.json|SET.json ...

The set. Every document is made by this script from the texts in bench_files_text.json, beside it. Nothing is
downloaded, and no choice depends on a clock or a random state: each comes from the SHA-256 of the set's name
(SET_NAME) and of what is chosen, so the same files come out, byte for byte, on every Mac and on every Python from
3.9 on. CORPUS_SHA256 is the SHA-256 of their manifest; TEXT_SHA256 and QUESTIONS_SHA256 pin the two data files.
The documents are PDFs and Markdown and text files in Norwegian Bokmal and English: families of twelve look-alike
PDFs from one sender (bills, payslips, statements, invoices), six PDFs of 60 to 120 pages, one-off letters,
receipts and tickets, notes, and technical files. Every name, number and date in them is made up, and no person is
named. A PDF is written with the standard Helvetica font and no compression, each line of text as one run on the
page, so pdftotext reads each line as written; some PDFs have a title and some don't. Each file's time is its
document's date at 12:00 UTC, since hayfind dates a file by its time. The 300 questions in
bench_files_questions.json were written from a short description of each fact (cards.json, below), without the
documents and before any search. Each has one right document and one fact that answers it, a kind (lookalike: one
document of a family; deep: past the middle of a long PDF; other: in other words than the document's, with no digit
and no word of the file's name or title; literal: it quotes one exact string that hayfind's exact search takes as it
is), a pair of languages (the question's, then the document's: no>no, en>en, no>en or en>no) and a format (pdf or
file). No question repeats five words in a row from its document. The documents, the questions and this script are
under hayfind's MIT licence.

`generate` writes the set into DIR, a new or empty folder: corpus/ (the documents), key.json (each question with
its document, where in it the fact is, the fact and the forms an answer may give it in, the most words in a row it
shares with its document, and whether it is one of the 30 questions chat tests use), cards.json (what each
question's writer saw) and MANIFEST.json (each document's path, size and SHA-256). It checks the manifest against
CORPUS_SHA256.

The run. `run` writes the set into a test home: a fresh folder that becomes HOME for every hayfind command, so
hayfind's state, profile, logs, caches and uv tools all land inside it and the account's own are never named. It
checks the set against CORPUS_SHA256, and that this Mac's pdftotext reads the fact of every question whose answer
is a PDF as it was written. With `--wheel` it installs the wheel there first, the way a new user does: the
account's uv-managed Python, uv cache and Hugging Face cache are copied in as APFS clones (no byte copied, nothing
written to the originals; a model whose pinned files sit under the name its repository had before is cloned under
its new one), then `uv tool install --offline` and `hayfind setup --venv`, timed. It writes the profile (the tier,
its model or --embedder, the corpus as the one root, every other source off, alerts to the built-in log, no job
ever loaded, the zone UTC), times `hayfind collect --json` and `hayfind embed run --model main --full`, and fails a
run in which collect redacted or withheld anything, since the set must reach the index whole. Then it asks the 300
questions through `hayfind search --json --no-log -k 50`: with `--fast` (search by meaning without the reranker),
with `--exact` (the full-text index) and, on a tier with a reranker, as full searches; each phase after `hayfind
server stop`, so its first search is cold. From each question's fast and exact results it makes a fused list by
reciprocal rank fusion: a document scores 1/(60 + its rank) in each list it is in, the two added, the higher first
(on a tie, the better fast rank, then the better exact rank, then the path), up to 100 documents. hayfind itself
doesn't fuse; the fused list measures whether it should (issue #5).

What it measures: for each phase and the fused list, MRR (the mean of one over the right document's rank among
the first 50 results, 0 when it isn't there; hayfind's server returns at most 50), MRR@10 (the same, 0 past rank
10), Recall@1, Recall@5 and Recall@10, over all questions and by kind, pair and format; collect and embed time,
embed's tokens and peak memory, the index on disk, and each search's time, cold and warm, the client's and the
server's.

`compare` pairs two runs on the same questions, question by question, in fast mode, for all questions, the
questions with a PDF answer and each kind, pair and format: the difference in MRR, how many questions each run
ranked better, the two-sided sign test's p over those, and the 95% interval of the mean difference from 5,000
bootstrap resamples (seeded, so the same runs always give the same interval). A run is better only when the
interval leaves out zero and p is below 0.05; otherwise there is no measurable difference. The arithmetic is
hayfind's own (`hayfind report`'s compare), copied here so the script runs alone.

`grade` scores answers to the questions, such as a chat model's, against their facts: ANSWERS.jsonl holds one
{"id": ..., "answer": ...} a line, and DIR is the folder `generate` wrote. An answer keeps the fact if it holds one
of the fact's forms, after both are put in Unicode NFC, in lower case, with runs of white space as one space and
the separators inside a number's groups of three digits taken out ("2,318.40" and "2 318.40" read as "2318.40", but
"2025 750" stays two numbers), and with no letter or digit right before or after it, and not as part of another
number (42 isn't kept in "1 436,42" or "42,50"). It prints the facts kept for all questions and by kind, pair,
format and the 30 chat questions, and writes nothing.

What it writes: OUT/result.json (the schema below; a Mac is named by its model, chip, memory and macOS version
only, never a host name, account or path, and the file is refused if any of those appear in it),
OUT/result-failed.json instead when a run fails, OUT/answers-<phase>.jsonl (each question's id with the documents
it got back, local only), OUT/logs/ (every command's output, local only: it names the test home), and with
conditions recorded OUT/conditions-full.json and OUT/conditions-series.csv (local only, see below).

The conditions it ran under. A run with real models records them with scripts/bench_conditions.py (vendored byte for
byte from https://github.com/RazorII/bench-conditions; its METHOD.md describes every field). After the install it
waits, up to `--gate` seconds, for the Mac to be cool and idle for 3 minutes (die temperature, fans, thermal
pressure, CPU, load, and none of Apple's heavy background jobs running), then samples the Mac every 2 s while the
index is built and the questions are asked: CPU and GPU use, load, memory, thermal pressure, other busy processes,
and with `--sensors` the die temperature, fans and system power (a command printing them, such as
`python3 scripts/bench_conditions.py macmon`; `--sensors-label` says in words where they come from, and is needed
unless the command is that built-in reader). The hayfind server the run's commands start belongs to the run: the
client starts it in its own session, so it is found by the socket it binds inside the test home (server_pids).
result.json gets the block as a published set shows it (bench_conditions.public: the date with no time of day, other
busy processes as a count; never the ambient field a recorder before 0.1.9 writes), and says whether the run was
clean: a run that didn't start cool and idle, ran on battery or in Low Power Mode, at a low scheduling priority,
beside another logged-in account, or shared the Mac with other busy processes or Apple's background jobs keeps its
figures in the file, but its timed, energy and memory figures don't go on the benchmarks page.
OUT/conditions-full.json keeps the whole block and OUT/conditions-series.csv every sample. `--no-conditions` records
none, for a trial run; a run with fake models records none either.

What it never does. It refuses a test home that is the account's home folder, holds it, or lies inside hayfind's
own state or profile folders, the uv, cache or config folders, ~/Library, ~/Documents, ~/Desktop, ~/Downloads or a
folder the home folder syncs, or below a folder that holds an index; and a test home that is already in use,
unless this script made it. It never sets a state folder outside the test home. It reads the GPU lock only through
hayfind's own commands, and only in the test home unless `--gpu-lock-dir DIR --share-gpu-lock` names another
hayfind's lock folder, so the two never hold models at once. Every hayfind and uv command it starts runs under
`sandbox-exec` with the network denied but unix sockets (`--no-sandbox` when the caller sandboxes it already:
sandboxes don't nest), so nothing downloads during a run. It loads no job into launchd.

result.json (contract "hayfind-bench-files", version 1):
    run, fake_models, started_utc, ended_utc, wall_s, machine{model, chip, memory_gb, macos, macos_build, arch},
    hayfind{wheel_sha256, version}, tools{pdftotext, pdfinfo, scanner},
    dataset{set, corpus_sha256, text_sha256, questions_sha256, ids_sha256, hashes_match, documents, pdfs, files,
            questions},
    profile{tier, embedder, reranker, gpu_lock}, install{measured, sizes_kib},
    index{collect{wall_s, docs_changed, chunks, redactions, chunks_withheld, pdf_no_text, errors},
          embed{wall_s, run_s, waited_s, attempts, exits, chunks, tokens, tok_s, peak_footprint_mb}, index_kib},
    groups{kind[...], pair[...], format[...]},
    search{<phase>{mode, queries, cold{client_ms, server_ms}, warm{client_ms{p50, p95, mean},
           server_total_ms{p50, p95, mean}}, busy_retries, modes_used, per_query[{id, client_ms, server_ms}]}},
    ranks{fast[...], exact[...], fused[...], full[...] or null},
    quality{<phase or fused>{all{mrr, mrr@10, recall@1, recall@5, recall@10}, kind{...}, pair{...}, format{...}}},
    notes[], script_sha256,
    conditions{schema, recorder_version, machine, setup, start{date, gate}, idle_before, run, sensors, work, clean,
               not_clean, published} (bench_conditions.py's block, reduced; only a run that recorded them)

The ranks and groups are in the order of the questions' ids sorted (the SHA-256 of that list is ids_sha256), a
rank being the right document's place among the first 50 results, or 0, so two runs compare question by
question. tools.scanner is the program collect looked for secrets with and its version ("betterleaks 2.0.3"); a result
without it ran with gitleaks. script_sha256 is the SHA-256 of this script's own file as it ran, so a run says which
version of the script made it. The version goes up whenever a change to this script measures or judges differently,
so runs of one version compare.

The published set. `combine` puts several runs' result.json files into one file, the one to attach to a Files and
PDFs report: {"contract": "hayfind-bench-files-set", "version": 1, "runs": [result, ...]}, the runs in the order of
their labels, the keys sorted, each run's start and end kept as their UTC date only. Each input must be a finished
run with real models on the published set (contract "hayfind-bench-files", version 1, fake_models false, not failed,
hashes_match "match"), every label different, every run from the same Mac. It is refused if it names the account's
home folder, any /Users/<name>/ path (the Shared folder's too), a /Users/<name> with no slash after it other than the
Shared folder, any other absolute path or one from a home folder (~/...), an email address, the account's name, its
full name or a word of it of four letters or more, this Mac's host name, computer name or local host name, or a name
given with --refuse, the names matched as whole words in any letter case; if it holds a time of day (in what --label
and --sensors-label gave, one without seconds too); or if a run holds a "query", "text", "question" or "claim" key
anywhere, since a result carries counts and ranks only. A message names the input and what kind of string, never the
string or where it is. `table` and `compare` read set files and result files alike.

Exit codes: 0 done, 1 a check failed (a hash, a count, a fact pdftotext reads otherwise, a redaction, a run or a
set combine won't take, an answer to a question the set doesn't have), 2 usage, 3 refused (a test home, a lock
folder or an out folder this script won't use).

Standard library only; Python 3.9 and later (the Mac's /usr/bin/python3 runs it).
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import ctypes
import datetime as dt
import hashlib
import json
import math
import os
import platform
import pwd
import random
import re
import shutil
import socket
import stat
import statistics
import subprocess
import sys
import threading
import time
import unicodedata
import zipfile
from fractions import Fraction
from pathlib import Path

SCRIPT_VERSION = 1


def _own_sha256():
    """The SHA-256 of this script's own file as it runs, or None where the file can't be read."""
    try:
        with open(os.path.abspath(__file__), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except (OSError, NameError):                # NameError: run from standard input, with no file
        return None


# Written into every result as script_sha256, so a run says which version of the script made it.
SCRIPT_SHA256 = _own_sha256()
CONTRACT = "hayfind-bench-files"
SET_CONTRACT, SET_VERSION = "hayfind-bench-files-set", 1         # combine's one published file of several runs
TEXT_CONTRACT, QUESTIONS_CONTRACT = "hayfind-bench-files-text", "hayfind-bench-files-questions"
DATA_VERSION = 1
SET_NAME = "hayfind-files-1"  # every keyed choice hashes this first: a new set is a new name
COOL_WAIT_S = 5400.0          # the longest a run waits for a cool, idle Mac before it starts timing (--gate)
SENSORS_ENV = "BENCH_CONDITIONS_SENSORS"     # bench_conditions.py's own fallback for --sensors
TEXT_FILE, QUESTIONS_FILE = "bench_files_text.json", "bench_files_questions.json"
# The published set, pinned once its texts and questions are frozen: the two data files' SHA-256 and the SHA-256 of
# the manifest generate writes. None until then: a run is then never on the published set.
TEXT_SHA256 = "8b5db41f580a8d5ebd11611b297b4d8fb8af14c15d2454b72a0ba38b6165e7a4"
QUESTIONS_SHA256 = "0c0fd5e8aae80ec7732bb3ab035c5f2fadc8d6680df950ae8e75b8276ec5126e"
CORPUS_SHA256 = "ac962ebdc99b435380b5144d3739d7259816d2818fd94fcdf3e1fa74414e8acd"

# The plan (qset.md section 5): questions per kind and pair (the question's language, then the document's), per
# kind and format, the deep questions' two depth bands, and the 30 chat questions per kind and question language.
KINDS = ("lookalike", "deep", "other", "literal")
PAIRS = ("no>no", "en>en", "no>en", "en>no")
QUOTAS = {"lookalike": {"no>no": 36, "en>en": 36, "no>en": 9, "en>no": 9},
          "deep": {"no>no": 15, "en>en": 15, "no>en": 8, "en>no": 7},
          "other": {"no>no": 33, "en>en": 33, "no>en": 20, "en>no": 19},
          "literal": {"no>no": 21, "en>en": 21, "no>en": 8, "en>no": 10}}
FORMATS = {"lookalike": {"pdf": 90}, "deep": {"pdf": 45}, "other": {"pdf": 60, "md": 30, "txt": 15},
           "literal": {"pdf": 30, "md": 20, "txt": 10}}
BANDS = {"mid": 15, "late": 30}           # deep: at 0.50 to 0.75 of the text, and past 0.75
BAND_SPAN = {"mid": (0.53, 0.72), "late": (0.78, 0.97)}     # where the plan puts them, inside each band
BAND_LIMIT = {"mid": (0.50, 0.75), "late": (0.75, 1.0)}
CHAT = {"lookalike": {"no": 5, "en": 4}, "deep": {"no": 2, "en": 3}, "other": {"no": 5, "en": 5},
        "literal": {"no": 3, "en": 3}}
# The groups results and tables report, in their order: (label, dimension, value).
GROUP_ROWS = (("All", "all", None), ("PDF answers", "format", "pdf"), ("File answers", "format", "file"),
              ("Look-alikes", "kind", "lookalike"), ("Deep in a long PDF", "kind", "deep"),
              ("Other words", "kind", "other"), ("Exact string", "kind", "literal"),
              ("Norwegian, Norwegian", "pair", "no>no"), ("English, English", "pair", "en>en"),
              ("Norwegian, English", "pair", "no>en"), ("English, Norwegian", "pair", "en>no"))
METRICS = ("mrr", "mrr@10", "recall@1", "recall@5", "recall@10")
PHASES = ("fast", "exact", "fused", "full")
FUSE_K = 60
# The grading rule, as the module's docstring gives it; key.json carries it.
RULE = ("An answer keeps the fact if it holds one of the fact's forms, after both are put in Unicode NFC, in lower "
        "case, with runs of white space as one space and the separators inside a number's groups of three digits taken "
        "out (\"2,318.40\" and \"2 318.40\" read as \"2318.40\", but \"2025 750\" stays two numbers), and with no "
        "letter or digit right before or after it, and not as part of another number (42 isn't kept in \"1 436,42\" or "
        "\"42,50\").")
REDRAWS = 60                  # how often a document's slots are drawn again before its facts count as not unique
FILLER_DATE = dt.date(2025, 6, 15)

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
K = 50                        # hayfind's server caps k at 50
TIER_NAMES = ("small", "medium", "large")
PYTHON_VERSION = "3.14.8"     # the venv's Python (hayfind setup's VENV_PYTHON_VERSION)
LABEL_PREFIX = "io.github.razorii.hayfindbench"
STATE_DIRS = ("run", "logs", "state", "stores", "staging", "pages", "pages/snap", "vec", "launchd")
SOCKET_MAX = 103
EMBED_TRIES = 30
SEARCH_BUSY_TRIES = 30
GPU_WAIT_S = 3600
EMBED_EXIT_YIELDED, EMBED_EXIT_BUSY, EMBED_EXIT_BATTERY = 75, 5, 76
STEP_LINE = re.compile(r"^\s*([1-8])\.\s")
TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")
OFFLINE_RULES = "\n".join([
    "(version 1)",
    "(allow default)",
    "(deny network*)",
    "(allow network* (local unix-socket))",
    "(allow network* (remote unix-socket))",
    '(deny network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))',
])


class Refused(Exception):
    """A test home, a state folder, a lock folder or an out folder this script won't use (exit 3)."""


class CheckFailed(Exception):
    """A count, a hash or a step that didn't do what it must (exit 1)."""


class DataError(CheckFailed):
    """A data file the set can't be made from: which file, and where in it."""

    def __init__(self, where, name=TEXT_FILE):
        CheckFailed.__init__(self, "%s can't be read as the set's data (%s)" % (name, where))
        self.where = where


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


def write_json(path, data, mode=0o600, ascii_only=False):
    path = Path(path)
    tmp = path.with_name(".%s.%d.tmp" % (path.name, os.getpid()))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=ascii_only, indent=1, sort_keys=True)
        f.write("\n")
    os.chmod(str(tmp), mode)
    os.replace(str(tmp), str(path))


def json_bytes(data):
    """Generated JSON as this script writes it: sorted keys, indent 1, ASCII, a newline at the end."""
    return (json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True) + "\n").encode("ascii")


def canonical_line(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def _unique(ranked):
    seen, out = set(), []
    for d in ranked:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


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
        return {"p50": None, "p95": None, "mean": None}
    return {"p50": round(percentile(vals, 50), 1), "p95": round(percentile(vals, 95), 1),
            "mean": round(sum(vals) / len(vals), 1)}

# ------------------------------------------------------------------ keyed choice: no clock, no random state


def keyed(key):
    """The first 8 bytes of SHA-256(SET_NAME + "/" + key), as an integer."""
    return int.from_bytes(hashlib.sha256((SET_NAME + "/" + key).encode("utf-8")).digest()[:8], "big")


def pick(key, options):
    """One of `options`, chosen by `key`."""
    options = list(options)
    if not options:
        raise ValueError
    return options[keyed(key) % len(options)]


def num(key, lo, hi):
    """An integer from lo to hi (both included), chosen by `key`."""
    if hi < lo:
        raise ValueError
    return lo + keyed(key) % (hi - lo + 1)


def share(key):
    """A number in [0, 1), chosen by `key`."""
    return keyed(key) / 2.0 ** 64


def keyed_order(items, key_of):
    """`items` sorted by the keyed value of key_of(item), then by that key itself."""
    return sorted(items, key=lambda x: (keyed(key_of(x)), key_of(x)))

# ------------------------------------------------------------------ numbers, amounts, dates, in both languages


MONTHS = {"no": ("januar", "februar", "mars", "april", "mai", "juni", "juli", "august", "september", "oktober",
                 "november", "desember"),
          "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                 "November", "December")}
DURATION_WORDS = {"minutes": {"en": ("minute", "minutes"), "no": ("minutt", "minutter")},
                  "hours": {"en": ("hour", "hours"), "no": ("time", "timer")},
                  "days": {"en": ("day", "days"), "no": ("dag", "dager")}}
FOOTER = {"no": "Side %d av %d", "en": "Page %d of %d"}


def grouped(n, sep):
    """The whole number n with its digits in groups of three, `sep` between them."""
    s = str(int(n))
    head = len(s) % 3 or 3
    parts = [s[:head]] + [s[i:i + 3] for i in range(head, len(s), 3)]
    return sep.join(parts)


def fmt_number(n, lang):
    """1 482 (Norwegian), 1,482 (English)."""
    return grouped(n, " " if lang == "no" else ",")


def fmt_amount(hundredths, lang):
    """2 318,40 (Norwegian, an ordinary space between the groups), 2,318.40 (English)."""
    whole, cents = divmod(int(hundredths), 100)
    if lang == "no":
        return "%s,%02d" % (grouped(whole, " "), cents)
    return "%s.%02d" % (grouped(whole, ","), cents)


def fmt_date(d, lang, style="long"):
    """14. mars 2025 or 14.03.2025 (Norwegian), 14 March 2025 or 2025-03-14 (English)."""
    if style == "numeric":
        return "%02d.%02d.%d" % (d.day, d.month, d.year) if lang == "no" else "%d-%02d-%02d" % (d.year, d.month, d.day)
    if lang == "no":
        return "%d. %s %d" % (d.day, MONTHS["no"][d.month - 1], d.year)
    return "%d %s %d" % (d.day, MONTHS["en"][d.month - 1], d.year)


def fmt_month(year, month, lang):
    return "%s %d" % (MONTHS[lang][month - 1], year)


def fmt_duration(n, unit, lang):
    one, many = DURATION_WORDS[unit][lang]
    return "%d %s" % (n, one if n == 1 else many)


def add_months(year, month, k):
    i = year * 12 + (month - 1) + k
    return i // 12, i % 12 + 1


def amount_forms(hundredths):
    whole, cents = divmod(int(hundredths), 100)
    sp, plain = grouped(whole, " "), str(whole)
    return _dedupe(["%s,%02d" % (sp, cents), "%s,%02d" % (plain, cents), "%s.%02d" % (sp, cents),
                    "%s.%02d" % (plain, cents), "%s.%02d" % (grouped(whole, ","), cents)])


def number_forms(n):
    return _dedupe([grouped(n, " "), str(int(n)), grouped(n, ",")])


def date_forms(d):
    return _dedupe(["%02d.%02d.%d" % (d.day, d.month, d.year), fmt_date(d, "no"), fmt_date(d, "en"),
                    "%s %d, %d" % (MONTHS["en"][d.month - 1], d.day, d.year),
                    "%d-%02d-%02d" % (d.year, d.month, d.day)])


def month_forms(year, month):
    return _dedupe([fmt_month(year, month, "en"), fmt_month(year, month, "no"), "%d-%02d" % (year, month),
                    "%02d.%d" % (month, year)])


def duration_forms(n, unit):
    out = ["%d min" % n] if unit == "minutes" else []
    return _dedupe(out + [fmt_duration(n, unit, "en"), fmt_duration(n, unit, "no")])


def _dedupe(items):
    return list(dict.fromkeys(items))

# ------------------------------------------------------------------ the grading rule


_SEPARATOR = re.compile("[,. " + chr(0xA0) + chr(0x202F) + "]")
# A number written in groups: a first group of one to three digits with no letter or digit right before it, then one
# or more groups of exactly three digits, each after one separator and with no digit right after it.
_GROUPED = re.compile(r"(?<![^\W_])[0-9]{1,3}(?:" + _SEPARATOR.pattern + r"[0-9]{3}(?![0-9]))+")


def normalise(s):
    """An answer or a fact's form as grade compares them: NFC, lower case, runs of white space as one space, and the
    separators taken out of a number written in groups of three digits (its first group one to three digits with no
    letter or digit right before it, each later group exactly three digits after one separator, with no digit right
    after it). "2 318.40" reads "2318.40" and "1 234 567" reads "1234567", but "2025 750", "q3 750" and "m4 318,40"
    keep their separators."""
    s = unicodedata.normalize("NFC", unicodedata.normalize("NFC", s).casefold())
    s = " ".join(s.split())
    return _GROUPED.sub(lambda m: _SEPARATOR.sub("", m.group()), s)


def _form_pattern(form):
    """A normalised form, counted only where it stands alone: no letter or digit right before or after it, and not
    part of another number, so not right after a digit and a comma or period, nor right before a comma or period and
    a digit ("42" isn't in "1436,42", "42,50" or "14.42")."""
    return re.compile(r"(?<![^\W_])(?<![0-9][,.])" + re.escape(normalise(form)) + r"(?![^\W_])(?![,.][0-9])")


def holds(text, forms):
    """Whether `text` keeps one of `forms` (both normalised; no letter or digit right before or after it)."""
    t = normalise(text)
    return any(_form_pattern(f).search(t) for f in forms if normalise(f))


def occurrences(normalised_text, forms):
    """How often any of `forms` occurs in a text normalise() already gave, by the same rule."""
    return sum(len(_form_pattern(f).findall(normalised_text)) for f in _dedupe(normalise(f) for f in forms) if f)

# ------------------------------------------------------------------ the PDF writer: Helvetica, no compression

PAGE_W, PAGE_H = 595, 842            # A4, in points
LEFT, TEXT_W = 50, 495               # the text's left edge and width
HEAD_Y, TOP_Y, BOTTOM_Y, FOOT_Y = 806, 770, 70, 36
LEADING = 14
LINES_PER_PAGE = (TOP_Y - BOTTOM_Y) // LEADING + 1
BODY_SIZE, HEADING_SIZE, EDGE_SIZE, SMALLEST = 10, 12, 8, 7
FACT_LINE_MAX = 90                   # a fact's line, filled in, is one run of at most this many characters

# Helvetica advance widths (AFM, per 1000 em) for 32..126; anything else counts as 556 (report_pdf._HELV).
_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
         556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278,
         500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469,
         556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500,
         278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]


def _units(s):
    """`s`'s Helvetica advance width in thousandths of an em (Helvetica-Bold's taken as Helvetica's)."""
    return sum(_HELV[ord(ch) - 32] if 32 <= ord(ch) <= 126 else 556 for ch in s)


def _fits(units, size, max_w, bold=False):
    """Whether a run of `units` at `size` points fits in `max_w` points, in integers so no rounding decides it (a
    bold run counted 6% wider)."""
    return units * size * (106 if bold else 100) <= max_w * 1000 * 100


def wrap(s, size, max_w, bold=False):
    """`s` in lines of whole words that fit `max_w` points (a word wider than that alone on its line)."""
    lines, cur, cur_u = [], [], 0
    space = _units(" ")
    for word in s.split():
        u = _units(word)
        if cur and not _fits(cur_u + space + u, size, max_w, bold):
            lines.append(" ".join(cur))
            cur, cur_u = [word], u
        else:
            cur_u = cur_u + space + u if cur else u
            cur.append(word)
    if cur:
        lines.append(" ".join(cur))
    return lines


def pdf_string(s):
    """`s` as a PDF literal string's bytes in WinAnsiEncoding (cp1252), with octal escapes; ValueError when a
    character has no place there."""
    out = []
    for b in s.encode("cp1252"):
        c = chr(b)
        if c in "\\()":
            out.append("\\" + c)
        elif 32 <= b <= 126:
            out.append(c)
        else:
            out.append("\\%03o" % b)
    return "".join(out)


def pdf_title(s):
    """A title as a PDFDocEncoding literal string: ASCII and the Latin-1 letters only (cp1252's 0x80-0x9F differ
    from PDFDocEncoding); ValueError otherwise."""
    out = []
    for ch in s:
        b = ord(ch)
        if 32 <= b <= 126:
            out.append("\\" + ch if ch in "\\()" else ch)
        elif 0xC0 <= b <= 0xFF and ch.isalpha():
            out.append("\\%03o" % b)
        else:
            raise ValueError
    return "".join(out)


def _tj(x, y, size, bold, s):
    return "BT /%s %d Tf %d %d Td (%s) Tj ET" % ("F2" if bold else "F1", size, x, y, pdf_string(s))


def page_ops(header, body, footer):
    """One page's content stream: the header, the body lines from the top, the footer. A body item is ("text",
    s, size, bold), ("row", cells) or ("blank",)."""
    ops = []
    if header:
        ops.append(_tj(LEFT, HEAD_Y, EDGE_SIZE, False, header))
    y = TOP_Y
    for item in body:
        if item[0] == "text":
            ops.append(_tj(LEFT, y, item[2], item[3], item[1]))
        elif item[0] == "row":
            step = TEXT_W // len(item[1])
            for i, cell in enumerate(item[1]):
                if cell:
                    ops.append(_tj(LEFT + i * step, y, BODY_SIZE, False, cell))
        y -= LEADING
    ops.append(_tj(LEFT, FOOT_Y, EDGE_SIZE, False, footer))
    return "\n".join(ops) + "\n"


def pdf_bytes(pages, title=None):
    """A PDF 1.4 file of A4 pages, each a content stream's text (page_ops), with the two Helvetica fonts, no
    compression, no /ID, no dates, no producer; /Info only when there is a title."""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
    kids = []
    for ops in pages:
        data = ops.encode("ascii")
        objs.append(b"<< /Length %d >>\nstream\n" % len(data) + data + b"endstream")
        objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /Font << /F1 3 0 R "
                     "/F2 4 0 R >> >> /Contents %d 0 R >>" % (PAGE_W, PAGE_H, len(objs))).encode("ascii"))
        kids.append("%d 0 R" % len(objs))
    objs[1] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(kids), len(kids))).encode("ascii")
    info = None
    if title:
        objs.append(("<< /Title (%s) >>" % pdf_title(title)).encode("ascii"))
        info = len(objs)
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R" % (len(objs) + 1)
    if info:
        out += b" /Info %d 0 R" % info
    out += b" >>\nstartxref\n%d\n%%%%EOF\n" % xref
    return bytes(out)

# ------------------------------------------------------------------ the data files

PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
BUILT_IN = {"family": ("sender", "period", "doc_date", "yyyy", "mm", "q", "n"), "file": ("doc_date", "yyyy"),
            "long": ("doc_date", "yyyy"), "oneoff": ("sender", "doc_date", "yyyy"), "filler": ()}
ENTRY_LISTS = (("family", "families"), ("long", "long"), ("oneoff", "oneoffs"), ("file", "files"),
               ("filler", "filler"))
SLOT_TYPES = ("amount", "choice", "date", "duration", "id", "month", "number")
FACT_SLOTS = {"amount": ("amount",), "date": ("date",), "duration": ("duration",), "id": ("id", "choice"),
              "month": ("month",), "name": ("choice",), "number": ("number",), "text": ("choice",)}
PATH_OK = re.compile(r"^[A-Za-z0-9 ._()/-]+$")
TITLE_STYLES = ("specific", "generic", "none")
RESERVED = set(BUILT_IN["family"] + BUILT_IN["oneoff"] + ("name", "period_en", "year"))


def script_dir():
    return Path(os.path.abspath(__file__)).parent


def read_data(path, name):
    """The JSON object in the data file `path`; DataError when it isn't there or isn't one."""
    try:
        with open(str(path), "rb") as f:
            raw = f.read()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as e:
        raise DataError(type(e).__name__, name)
    if not isinstance(data, dict):
        raise DataError("not a JSON object", name)
    return data, hashlib.sha256(raw).hexdigest()


def load_text(path):
    data, sha = read_data(path, TEXT_FILE)
    if data.get("contract") != TEXT_CONTRACT or data.get("version") != DATA_VERSION:
        raise DataError("contract, version")
    return data, sha


def load_questions(path):
    """{id: question} from the questions file: {"questions": [{"id": ..., "question": ...}, ...]}, with its contract
    and version when it names them."""
    data, sha = read_data(path, QUESTIONS_FILE)
    if data.get("contract", QUESTIONS_CONTRACT) != QUESTIONS_CONTRACT or data.get("version", DATA_VERSION) != 1:
        raise DataError("contract, version", QUESTIONS_FILE)
    if set(data) - {"contract", "version", "questions"} or not isinstance(data.get("questions"), list):
        raise DataError("questions", QUESTIONS_FILE)
    out = {}
    for i, q in enumerate(data["questions"]):
        if (not isinstance(q, dict) or set(q) != {"id", "question"} or not isinstance(q["id"], str)
                or not isinstance(q["question"], str) or not q["question"].strip() or q["id"] in out):
            raise DataError("questions[%d]" % i, QUESTIONS_FILE)
        out[q["id"]] = q["question"]
    return out, sha


def _need(obj, key, kind, where):
    v = obj.get(key) if isinstance(obj, dict) else None
    ok = {"str": isinstance(v, str), "list": isinstance(v, list), "dict": isinstance(v, dict),
          "int": isinstance(v, int) and not isinstance(v, bool)}[kind]
    if not ok:
        raise DataError("%s.%s" % (where, key))
    return v


def _range(obj, key, where, default=None):
    v = obj.get(key, default) if isinstance(obj, dict) else default
    if (not isinstance(v, list) or len(v) != 2 or not all(isinstance(x, int) and not isinstance(x, bool) for x in v)
            or v[0] > v[1]):
        raise DataError("%s.%s" % (where, key))
    return v


def _iso_date(s, where):
    try:
        return dt.date(int(s[0:4]), int(s[5:7]), int(s[8:10])) if re.match(r"^\d{4}-\d{2}-\d{2}$", s) else None
    except (TypeError, ValueError):
        return None


def _date_of(obj, key, where):
    d = _iso_date(_need(obj, key, "str", where), where)
    if d is None:
        raise DataError("%s.%s" % (where, key))
    return d

# ------------------------------------------------------------------ the documents


class Value(object):
    """A slot's value: as the document writes it, as a fact names it, and the forms an answer may give it in."""

    def __init__(self, kind, text, value, accept):
        self.kind, self.text, self.value, self.accept = kind, text, value, accept


class Doc(object):
    """One document of the set, before and after it is written out."""

    def __init__(self, entry, kind, where, key, lang, fmt, group):
        self.entry, self.kind, self.where, self.key = entry, kind, where, key
        self.lang, self.format, self.group = lang, fmt, group
        self.path = self.title = self.header = None
        self.date = None
        self.places = {}          # built-in placeholders
        self.period_en = self.year = None
        self.facts = []           # (fact index, fact spec) of the entry
        self.siblings = []        # the family's other documents
        self.targets = {}         # long documents: fact index -> where in the text the plan puts its line
        self.text = self.data = self.norm = None
        self.fact_at = {}         # fact index -> {"line", "offset", "depth", "page", "value"}
        self.pages = None


def _bounds(spec, where):
    """A slot's lo and hi: whole numbers with 0 <= lo <= hi (the formats write no minus sign)."""
    lo, hi = _need(spec, "lo", "int", where), _need(spec, "hi", "int", where)
    if lo < 0 or hi < lo:
        raise DataError(where + ".lo")
    return lo, hi


def draw(spec, key, doc, where):
    """The value of slot `spec`, chosen by `key`, for `doc`."""
    t = spec.get("type")
    lang = doc.lang
    if t == "amount":
        lo, hi = _bounds(spec, where)
        cur = _need(spec, "currency", "str", where)
        h = num(key, lo, hi)
        return Value(t, fmt_amount(h, lang), "%d.%02d %s" % (h // 100, h % 100, cur), amount_forms(h))
    if t == "number":
        n = num(key, *_bounds(spec, where))
        unit = spec.get("unit")
        return Value(t, fmt_number(n, lang), "%d %s" % (n, unit) if unit else str(n), number_forms(n))
    if t == "choice":
        options = _need(spec, "options", "list", where)
        if not options or not all(isinstance(o, str) and o for o in options):
            raise DataError(where + ".options")
        v = pick(key, options)
        return Value(t, v, v, [v])
    if t == "date":
        lo, hi = _range(spec, "offset_days", where)
        d = doc.date + dt.timedelta(days=num(key, lo, hi))
        style = spec.get("style", "long")
        if style not in ("long", "numeric"):
            raise DataError(where + ".style")
        return Value(t, fmt_date(d, lang, style), d.isoformat(), date_forms(d))
    if t == "month":
        lo, hi = _range(spec, "offset_months", where)
        y, m = add_months(doc.date.year, doc.date.month, num(key, lo, hi))
        return Value(t, fmt_month(y, m, lang), "%d-%02d" % (y, m), month_forms(y, m))
    if t == "duration":
        unit = _need(spec, "unit", "str", where)
        if unit not in DURATION_WORDS:
            raise DataError(where + ".unit")
        n = num(key, *_bounds(spec, where))
        return Value(t, fmt_duration(n, unit, lang), "%d %s" % (n, unit), duration_forms(n, unit))
    if t == "id":
        pattern = _need(spec, "pattern", "str", where)
        out = []
        for i, ch in enumerate(pattern):
            if ch == "#":
                out.append(str(num("%s/%d" % (key, i), 0, 9)))
            elif ch == "@":
                out.append(chr(ord("A") + num("%s/%d" % (key, i), 0, 25)))
            else:
                out.append(ch)
        v = "".join(out)
        if not v or not all(32 < ord(c) < 127 for c in v) or re.search(r"\d{12}", v):
            raise DataError(where + ".pattern")
        return Value(t, v, v, [v])
    raise DataError(where + ".type")


def fill(template, values, doc, where):
    """`template` with each {name} given: a slot's value as written, or a built-in placeholder."""
    def one(m):
        name = m.group(1)
        if name in values:
            return values[name].text
        if name in doc.places:
            return doc.places[name]
        raise DataError("%s: {%s}" % (where, name))
    if not isinstance(template, str):
        raise DataError(where)
    return PLACEHOLDER.sub(one, template)


def _period_list(period, where):
    """The twelve periods of a family: (kind, year, month or quarter or date, the document's date)."""
    every = period.get("every") if isinstance(period, dict) else None
    count = period.get("count", 12) if isinstance(period, dict) else None
    if count != 12:
        raise DataError(where + ".period.count")
    out = []
    if every == "month":
        m = re.match(r"^(\d{4})-(\d{2})$", str(period.get("first")))
        day = _need(period, "issue_day", "int", where + ".period")
        if not m:
            raise DataError(where + ".period.first")
        for i in range(12):
            y, mo = add_months(int(m.group(1)), int(m.group(2)), i)
            iy, im = add_months(y, mo, 1)
            out.append(("month", y, mo, _day(iy, im, day, where)))
    elif every == "quarter":
        m = re.match(r"^(\d{4})-Q([1-4])$", str(period.get("first")))
        day = _need(period, "issue_day", "int", where + ".period")
        if not m:
            raise DataError(where + ".period.first")
        for i in range(12):
            qi = int(m.group(1)) * 4 + int(m.group(2)) - 1 + i
            y, q = qi // 4, qi % 4 + 1
            iy, im = add_months(y, 3 * q, 1)
            out.append(("quarter", y, q, _day(iy, im, day, where)))
    elif every == "year":
        m = re.match(r"^(\d{4})$", str(period.get("first")))
        im = _need(period, "issue_month", "int", where + ".period")
        day = _need(period, "issue_day", "int", where + ".period")
        if not m:
            raise DataError(where + ".period.first")
        for i in range(12):
            y = int(m.group(1)) + i
            out.append(("year", y, None, _day(y, im, day, where)))
    elif every == "dates":
        dates = period.get("dates")
        if not isinstance(dates, list) or len(dates) != 12:
            raise DataError(where + ".period.dates")
        for i, s in enumerate(dates):
            d = _iso_date(s, where) if isinstance(s, str) else None
            if d is None:
                raise DataError("%s.period.dates[%d]" % (where, i))
            out.append(("dates", d.year, d, d))
    else:
        raise DataError(where + ".period.every")
    return out


def _day(y, m, day, where):
    try:
        return dt.date(y, m, day)
    except ValueError:
        raise DataError(where + ".period")


def _period_places(p, lang):
    kind, y, x, d = p
    if kind == "month":
        return fmt_month(y, x, lang), fmt_month(y, x, "en"), x
    if kind == "quarter":
        return ("%d. kvartal %d" % (x, y) if lang == "no" else "Q%d %d" % (x, y)), "Q%d %d" % (x, y), 3 * x - 2
    if kind == "year":
        return str(y), str(y), 1
    return fmt_date(x, lang), fmt_date(x, "en"), x.month


def expand(data):
    """Every document the text file describes, in the file's order: [Doc], before any slot is drawn."""
    docs = []
    for kind, list_name in ENTRY_LISTS:
        entries = data.get(list_name)
        if not isinstance(entries, list):
            raise DataError(list_name)
        for i, e in enumerate(entries):
            where = "%s[%d]" % (list_name, i)
            if not isinstance(e, dict):
                raise DataError(where)
            lang = _need(e, "lang", "str", where)
            fmt = _need(e, "format", "str", where)
            if lang not in ("no", "en") or fmt not in (("pdf",) if kind in ("family", "long", "oneoff")
                                                         else ("md", "txt")):
                raise DataError(where + ".lang, format")
            eid = _need(e, "id", "str", where)
            group = eid if kind in ("family", "long") else _need(e, "group", "str", where)
            facts = e.get("facts", [])
            if not isinstance(facts, list) or not isinstance(e.get("slots", {}), dict):
                raise DataError(where + ".facts, slots")
            if kind in ("family", "long", "oneoff") and ((e.get("title") is None) != (e.get("title_style") == "none")
                                                         or e.get("title_style") not in TITLE_STYLES):
                raise DataError(where + ".title_style")
            if kind == "family":
                periods = _period_list(e.get("period"), where)
                order = sorted(range(12), key=lambda j: (keyed("%s/n/%02d" % (eid, j + 1)), j))
                fam = []
                for j, p in enumerate(periods):
                    d = Doc(e, kind, where, "%s/%02d" % (eid, j + 1), lang, fmt, group)
                    d.date = p[3]
                    period, period_en, mm = _period_places(p, lang)
                    d.places = {"sender": _need(e, "sender", "str", where), "period": period,
                                "doc_date": fmt_date(d.date, lang), "yyyy": "%d" % p[1], "mm": "%02d" % mm,
                                "q": "%d" % ((mm - 1) // 3 + 1), "n": "%d" % (order.index(j) + 1)}
                    d.period_en, d.year = period_en, "%d" % p[1]
                    fam.append(d)
                for d in fam:
                    d.siblings = [s for s in fam if s is not d]
                docs += fam
                continue
            d = Doc(e, kind, where, eid, lang, fmt, group)
            d.date = FILLER_DATE if kind == "filler" else _date_of(e, "date", where)
            d.places = {"doc_date": fmt_date(d.date, lang), "yyyy": "%d" % d.date.year}
            if kind == "oneoff" and isinstance(e.get("sender"), str):
                d.places["sender"] = e["sender"]
            d.places = {k: v for k, v in d.places.items() if k in BUILT_IN[kind]}
            d.year = "%d" % d.date.year
            docs.append(d)
    for d in docs:
        d.facts = [(i, f) for i, f in enumerate(d.entry.get("facts", []))]
        for i, f in d.facts:
            w = "%s.facts[%d]" % (d.where, i)
            if not isinstance(f, dict):
                raise DataError(w)
            slot = _need(f, "slot", "str", w)
            spec = d.entry["slots"].get(slot)
            if not isinstance(spec, dict) or spec.get("type") not in FACT_SLOTS.get(f.get("type"), ()):
                raise DataError(w + ".slot, type")
            if d.kind == "family" and spec.get("same_in_family"):
                raise DataError(w + ".slot")
            kinds = f.get("kinds")
            if not isinstance(kinds, list) or not kinds or not set(kinds) <= set(KINDS):
                raise DataError(w + ".kinds")
            if ("literal" in kinds) != (f.get("type") == "id"):
                raise DataError(w + ".type")
            _need(f, "want", "str", w)
    return docs


def slot_values(d, salt):
    """Every slot of `d`'s entry, drawn: a family's same_in_family slots once for the family, the rest for this
    document (`salt` above 0 draws them again)."""
    out = {}
    for name in sorted(d.entry.get("slots", {})):
        spec = d.entry["slots"][name]
        where = "%s.slots.%s" % (d.where, name)
        if not isinstance(spec, dict) or spec.get("type") not in SLOT_TYPES:
            raise DataError(where)
        if name in RESERVED:
            raise DataError(where)
        if d.kind == "family" and spec.get("same_in_family"):
            key = "%s/%s" % (d.entry["id"], name)
        else:
            key = "%s/%s" % (d.key, name) + ("/again/%d" % salt if salt else "")
        out[name] = draw(spec, key, d, where)
    return out


def bank_paragraph(banks, bank_id, n_range, key, lang, where):
    """n sentences of the bank, one paragraph: n by `key` in n_range, the sentences a keyed choice of the bank's,
    none twice."""
    bank = banks.get(bank_id) if isinstance(banks, dict) else None
    lines = bank.get("lines") if isinstance(bank, dict) else None
    if not isinstance(lines, list) or not lines or not all(isinstance(x, str) and x for x in lines):
        raise DataError("%s: bank %s" % (where, bank_id))
    if bank.get("lang") != lang:
        raise DataError("%s: bank %s" % (where, bank_id))
    n = min(num(key + "/n", n_range[0], n_range[1]), len(lines))
    chosen = keyed_order(range(len(lines)), lambda j: "%s/%d" % (key, j))[:max(n, 1)]
    return " ".join(lines[j] for j in chosen)


def logical_lines(d, values, banks):
    """The entry's lines for `d`, filled in: ("text", s, fact indexes), ("h", s), ("para", s), ("blank",),
    ("row", cells) or ("page",)."""
    fact_slot = {f["slot"]: i for i, f in d.facts}
    out = []
    lines = d.entry.get("lines")
    if not isinstance(lines, list):
        raise DataError(d.where + ".lines")
    for li, ln in enumerate(lines):
        where = "%s.lines[%d]" % (d.where, li)
        if isinstance(ln, str):
            if ln == "":
                out.append(("blank",))
                continue
            holds_fact = [fact_slot[m] for m in PLACEHOLDER.findall(ln) if m in fact_slot]
            out.append(("text", fill(ln, values, d, where), holds_fact))
        elif isinstance(ln, dict) and set(ln) == {"h"}:
            out.append(("h", fill(ln["h"], values, d, where)))
        elif isinstance(ln, dict) and "bank" in ln:
            out.append(("para", bank_paragraph(banks, ln["bank"], _range(ln, "n", where),
                                               "%s/line%d" % (d.key, li), d.lang, where)))
        elif isinstance(ln, dict) and "row" in ln and d.format == "pdf":
            cells = ln["row"]
            if not isinstance(cells, list) or not cells:
                raise DataError(where)
            if "repeat" in ln:
                lo, hi = _range(ln, "repeat", where)
                for rep in range(num("%s/line%d/repeat" % (d.key, li), lo, hi)):
                    vals = dict(values)
                    for name in set(m for c in cells for m in PLACEHOLDER.findall(str(c))):
                        spec = d.entry.get("slots", {}).get(name)
                        if isinstance(spec, dict):
                            vals[name] = draw(spec, "%s/line%d/%d/%s" % (d.key, li, rep, name), d, where)
                    out.append(("row", [fill(c, vals, d, where) for c in cells]))
            else:
                out.append(("row", [fill(c, values, d, where) for c in cells]))
        elif isinstance(ln, dict) and ln == {"page": True} and d.format == "pdf":
            out.append(("page",))
        else:
            raise DataError(where)
    return out


def long_lines(d, values, banks):
    """A long document's lines: its front, then its chapters filled from their banks to its page count, each fact's
    line at the place the plan gives it (d.targets: a share of the text)."""
    e = d.entry
    pages = _need(e, "pages", "int", d.where)
    front = []
    for li, ln in enumerate(_need(e, "front", "list", d.where)):
        where = "%s.front[%d]" % (d.where, li)
        if ln == "":
            front.append(("blank",))
        elif isinstance(ln, str):
            front.append(("text", fill(ln, values, d, where), []))
        elif isinstance(ln, dict) and set(ln) == {"h"}:
            front.append(("h", fill(ln["h"], values, d, where)))
        elif isinstance(ln, dict) and ln == {"page": True}:
            front.append(("page",))
        else:
            raise DataError(where)
    chapters = _need(e, "chapters", "list", d.where)
    if not chapters or not all(isinstance(c, dict) and isinstance(c.get("h"), str) for c in chapters):
        raise DataError(d.where + ".chapters")
    facts = []
    for i, f in d.facts:
        line = fill(_need(f, "line", "str", "%s.facts[%d]" % (d.where, i)), values, d, "%s.facts[%d]" % (d.where, i))
        facts.append((d.targets[i], i, line))
    facts.sort()
    used = layout(front, None)[1]            # the body lines the front takes, page breaks included
    heads = [("h", fill(c["h"], values, d, "%s.chapters[%d]" % (d.where, ci))) for ci, c in enumerate(chapters)]
    fixed = sum(len(physical(h)) + 1 for h in heads) + 2 * len(facts)
    room = pages * LINES_PER_PAGE - used - fixed
    if room < len(chapters) * 8:
        raise DataError(d.where + ".pages")
    body, filled, pi = [], 0, 0
    for ci, c in enumerate(chapters):
        body.append([heads[ci], ("blank",)])
        share_end = room * (ci + 1) // len(chapters)
        while True:
            p = ("para", bank_paragraph(banks, c.get("bank"), (3, 6), "%s/p%d" % (d.key, pi), d.lang,
                                        "%s.chapters[%d]" % (d.where, ci)))
            n = len(physical(p)) + 1
            if filled + n > room or (ci < len(chapters) - 1 and filled >= share_end):
                break
            body.append([p, ("blank",)])
            filled += n
            pi += 1
    # each fact's line goes in before the paragraph whose start is nearest its target share of the body's text
    sizes = [sum(len(x[1]) + 1 for x in blk if len(x) > 1) for blk in body]
    total = float(sum(sizes)) or 1.0
    starts, cum = [], 0
    for bi, blk in enumerate(body):
        if blk[0][0] == "para":
            starts.append((cum / total, bi))
        cum += sizes[bi]
    if not starts:
        raise DataError(d.where + ".pages")
    before = {}
    for t, i, line in facts:
        bi = min(starts, key=lambda s: (abs(s[0] - t), s[1]))[1]
        before.setdefault(bi, []).append(("text", line, [i]))
    out = list(front)
    for bi, blk in enumerate(body):
        for item in before.get(bi, []):
            out += [item, ("blank",)]
        out += blk
    return out


def physical(item):
    """The lines of the page one logical line takes: ("text", s, size, bold), ("row", cells) or ("blank",)."""
    if item[0] == "blank":
        return [("blank",)]
    if item[0] == "row":
        return [("row", item[1])]
    if item[0] == "h":
        return [("text", s, HEADING_SIZE, True) for s in wrap(item[1], HEADING_SIZE, TEXT_W, True)] or [("blank",)]
    if item[0] == "para" or (item[0] == "text" and not item[2]):
        return [("text", s, BODY_SIZE, False) for s in wrap(item[1], BODY_SIZE, TEXT_W)] or [("blank",)]
    size = BODY_SIZE                                           # a fact's line: one run, smaller if it must be
    while size > SMALLEST and not _fits(_units(item[1]), size, TEXT_W):
        size -= 1
    return [("text", item[1], size, False, item[2])]


def layout(lines, header):
    """Pages of physical lines from logical ones: (pages, the lines the last page holds counted from the first
    page's top, page breaks included)."""
    pages, cur = [[]], 0
    for item in lines:
        if item[0] == "page":
            if pages[-1]:
                pages.append([])
            continue
        for ph in physical(item):
            if len(pages[-1]) >= LINES_PER_PAGE:
                pages.append([])
            pages[-1].append(ph)
    used = (len(pages) - 1) * LINES_PER_PAGE + len(pages[-1])
    return pages, used


def render(d, values, banks):
    """`d`'s bytes and text: the text is what each line says, in order (a PDF's header, body and footer page by
    page; a row's cells one after another), and each fact's line, offset and page."""
    lines = long_lines(d, values, banks) if d.kind == "long" else logical_lines(d, values, banks)
    facts_at, parts, pos = {}, [], 0

    def add(s, fact_ids=(), page=None):
        nonlocal pos
        for i in fact_ids:
            facts_at.setdefault(i, []).append({"line": s, "offset": pos, "page": page})
        parts.append(s)
        pos += len(s) + 1

    if d.format == "pdf":
        header = fill(_need(d.entry, "header", "str", d.where), values, d, d.where + ".header")
        pages, _used = layout(lines, header)
        streams = []
        for pn, body in enumerate(pages, 1):
            footer = FOOTER[d.lang] % (pn, len(pages))
            add(header)
            for ph in body:
                if ph[0] == "text":
                    add(ph[1], ph[4] if len(ph) > 4 else (), pn)
                elif ph[0] == "row":
                    add(" ".join(ph[1]))
                else:
                    add("")
            add(footer)
            try:
                streams.append(page_ops(header, [p[:4] for p in body], footer))
            except UnicodeEncodeError:
                raise DataError(d.where + ".lines")
        title = d.entry.get("title")
        d.title = fill(title, values, d, d.where + ".title") if title is not None else None
        try:
            d.data = pdf_bytes(streams, d.title)
        except ValueError:
            raise DataError(d.where + ".title")
        d.pages = len(pages)
        d.header = header
    else:
        for item in lines:
            if item[0] in ("row", "page"):
                raise DataError(d.where + ".lines")
            add(item[1] if len(item) > 1 else "", item[2] if item[0] == "text" else ())
        d.data = ("\n".join(parts) + "\n").encode("utf-8")
    d.text = "\n".join(parts) + "\n"
    return facts_at


def make_path(d, values):
    path = fill(_need(d.entry, "path", "str", d.where), values, d, d.where + ".path")
    if (not PATH_OK.match(path) or path.startswith("/") or "//" in path or {".", ".."} & set(path.split("/"))
            or not path.endswith("." + d.format)):
        raise DataError(d.where + ".path")
    return path


def build_docs(docs, banks):
    """Draw, render and check every document, a family's after the ones before it: each fact's forms once in its
    document (at its own line) and in no sibling, each text distinct, each path once and each folder named one way,
    in any letter case (a Mac's disk doesn't tell "a/x.md" from "A/X.md")."""
    paths, texts, folders = {}, {}, {}
    for d in docs:
        done = [s for s in d.siblings if s.text is not None]
        for salt in range(REDRAWS):
            values = slot_values(d, salt)
            facts_at = render(d, values, banks)
            if ok_facts(d, values, facts_at, done):
                break
        else:
            raise DataError(d.where + ".facts")
        d.path = make_path(d, values)
        parts = d.path.split("/")
        for i in range(1, len(parts)):
            folder = "/".join(parts[:i])
            if folders.setdefault(folder.casefold(), folder) != folder or folder.casefold() in paths:
                raise DataError(d.where + ".path")
        if d.path.casefold() in paths or d.path.casefold() in folders:
            raise DataError(d.where + ".path")
        paths[d.path.casefold()] = d
        h = hashlib.sha256(d.text.encode("utf-8")).hexdigest()
        if h in texts:
            raise DataError(d.where + ".lines")
        texts[h] = d
        if d.format == "pdf":
            pr = _range(d.entry, "pages", d.where) if d.kind != "long" else [d.entry["pages"]] * 2
            if not pr[0] <= d.pages <= pr[1]:
                raise DataError(d.where + ".pages")
    return docs


def ok_facts(d, values, facts_at, done):
    """Whether every fact of `d` is on one line that fits, its forms occur once in `d`'s text and in no sibling
    already made, and no fact of those siblings occurs in `d`'s text. Records each fact's place."""
    norm = d.norm = normalise(d.text + ("\n" + d.title if d.title else ""))
    total = float(len(d.text))
    for i, f in d.facts:
        at = facts_at.get(i) or []
        v = values[f["slot"]]
        if (len(at) != 1 or len(at[0]["line"]) > FACT_LINE_MAX
                or (d.format == "pdf" and not _fits(_units(at[0]["line"]), SMALLEST, TEXT_W))):
            raise DataError("%s.facts[%d]" % (d.where, i))
        if occurrences(norm, v.accept) != 1:
            return False
        if any(occurrences(s.norm, v.accept) for s in done):
            return False
        d.fact_at[i] = dict(at[0], depth=round(at[0]["offset"] / total, 4), value=v)
    for s in done:
        for i, f in s.facts:
            if occurrences(norm, s.fact_at[i]["value"].accept):
                return False
    return True

# ------------------------------------------------------------------ the plan: which fact each question asks for


class Slot(object):
    def __init__(self, doc, fact, kind, fmt):
        self.doc, self.fact, self.kind, self.format = doc, fact, kind, fmt
        self.id = self.pair = self.band = None
        self.chat = False

    @property
    def name(self):
        return "%s/%s" % (self.doc.key, self.fact[1]["slot"])


PUBLISHED_PLAN = {"quotas": QUOTAS, "formats": FORMATS, "bands": BANDS, "chat": CHAT}


def _split(totals, formats, avail, kind):
    """How many of each format's questions ask about Norwegian documents: the split nearest the even one that the
    documents' facts allow."""
    fmts = sorted(formats)
    t_no = totals["no"]
    t_all = float(sum(formats.values())) or 1.0
    best = None

    def walk(i, acc):
        nonlocal best
        if i == len(fmts):
            if sum(acc) != t_no:
                return
            cost = sum((x - formats[f] * t_no / t_all) ** 2 for x, f in zip(acc, fmts))
            if best is None or (cost, acc) < best:
                best = (cost, list(acc))
            return
        f = fmts[i]
        for x in range(0, formats[f] + 1):
            if x <= avail.get((f, "no"), 0) and formats[f] - x <= avail.get((f, "en"), 0):
                walk(i + 1, acc + [x])
    walk(0, [])
    if best is None:
        raise DataError("plan: %s" % kind)
    return {f: {"no": x, "en": formats[f] - x} for f, x in zip(fmts, best[1])}


def _choose(cands, n, kind, f, lang):
    """n of `cands`: in turns over their groups, each group's next in keyed order, a document not yet chosen first."""
    queues = {}
    for c in keyed_order(cands, lambda c: "plan/%s/%s" % (kind, c.name)):
        queues.setdefault(c.doc.group, []).append(c)
    out, used = [], set()
    while len(out) < n:
        moved = False
        for g in sorted(queues):
            q = queues[g]
            c = next((c for c in q if c.doc.key not in used), None) or (q[0] if q else None)
            if c is None:
                continue
            q.remove(c)
            out.append(c)
            used.add(c.doc.key)
            moved = True
            if len(out) == n:
                break
        if not moved:
            raise DataError("plan: %s, %s, %s" % (kind, f, lang))
    return out


def make_plan(docs, plan=None):
    """The question slots: per kind, the facts that can answer it by format and the document's language, chosen by
    keyed turns over their groups; then each slot's pair, a deep slot's band, its id and whether chat asks it."""
    plan = plan or PUBLISHED_PLAN
    taken, slots = set(), []
    for kind in KINDS:
        quotas, formats = plan["quotas"].get(kind, {}), plan["formats"].get(kind, {})
        if sum(quotas.values()) != sum(formats.values()):
            raise DataError("plan: %s" % kind)
        cands = [Slot(d, (i, f), kind, d.format) for d in docs for i, f in d.facts
                 if kind in f["kinds"] and d.format in formats]
        avail = {}
        for c in cands:
            avail[(c.format, c.doc.lang)] = avail.get((c.format, c.doc.lang), 0) + 1
        totals = {"no": sum(n for p, n in quotas.items() if p.endswith(">no")),
                  "en": sum(n for p, n in quotas.items() if p.endswith(">en"))}
        split = _split(totals, formats, avail, kind)
        chosen = []
        for f in sorted(split):
            for lang in ("en", "no"):
                pool = [c for c in cands if c.format == f and c.doc.lang == lang and c.name not in taken]
                chosen += _choose(pool, split[f][lang], kind, f, lang)
        for c in chosen:
            taken.add(c.name)
        for lang in ("en", "no"):
            mine = keyed_order([c for c in chosen if c.doc.lang == lang], lambda c: "pair/%s" % c.name)
            ask = [p for p in PAIRS if p.endswith(">" + lang)]
            other = [p for p in ask if not p.startswith(lang)][0]
            n_other = quotas.get(other, 0)
            for j, c in enumerate(mine):
                c.pair = other if j < n_other else "%s>%s" % (lang, lang)
        if kind == "deep":
            _bands(chosen, plan["bands"])
        slots += chosen
    for j, c in enumerate(keyed_order(slots, lambda c: "id/" + c.name)):
        c.id = "q%03d" % (j + 1)
    for kind in KINDS:
        for lang, n in sorted(plan["chat"].get(kind, {}).items()):
            pool = keyed_order([c for c in slots if c.kind == kind and c.pair.startswith(lang)],
                               lambda c: "chat/" + c.id)
            if len(pool) < n:
                raise DataError("plan: chat, %s, %s" % (kind, lang))
            for c in pool[:n]:
                c.chat = True
    return sorted(slots, key=lambda c: c.id)


def _bands(chosen, bands):
    """The deep slots' bands: the mid band's share of each document language's slots, the rest late."""
    total = float(len(chosen)) or 1.0
    by_lang = {}
    for c in chosen:
        by_lang.setdefault(c.doc.lang, []).append(c)
    want = {lang: bands["mid"] * len(v) / total for lang, v in by_lang.items()}
    mid = {lang: int(math.floor(w)) for lang, w in want.items()}
    for lang in sorted(want, key=lambda x: (-(want[x] - mid[x]), x))[:bands["mid"] - sum(mid.values())]:
        mid[lang] += 1
    for lang, v in by_lang.items():
        for j, c in enumerate(keyed_order(v, lambda c: "band/" + c.name)):
            c.band = "mid" if j < mid[lang] else "late"


def place_facts(docs, slots):
    """Where each long document's fact lines go: a planned deep fact inside its band, any other fact by keyed
    choice (a deep one past the middle)."""
    band_of = {(c.doc.key, c.fact[0]): c.band for c in slots if c.kind == "deep"}
    for d in docs:
        if d.kind != "long":
            continue
        for i, f in d.facts:
            b = band_of.get((d.key, i))
            lo, hi = BAND_SPAN[b] if b else ((0.5, 0.97) if "deep" in f["kinds"] else (0.08, 0.95))
            d.targets[i] = lo + (hi - lo) * share("place/%s/%d" % (d.key, i))

# ------------------------------------------------------------------ the set


class Set(object):
    """The documents, the plan and what generate writes: key.json, cards.json, MANIFEST.json."""

    def __init__(self, docs, slots, questions, text_sha256, questions_sha256):
        self.docs, self.slots, self.questions = docs, slots, questions
        self.text_sha256, self.questions_sha256 = text_sha256, questions_sha256
        self.by_path = {d.path: d for d in docs}

    @property
    def ids(self):
        return [c.id for c in self.slots]

    def manifest(self):
        return {"documents": [{"path": d.path, "sha256": hashlib.sha256(d.data).hexdigest(), "size": len(d.data)}
                              for d in sorted(self.docs, key=lambda d: d.path)], "set": SET_NAME}

    def corpus_sha256(self):
        return hashlib.sha256(json_bytes(self.manifest())).hexdigest()

    def counts(self):
        pdfs = sum(1 for d in self.docs if d.format == "pdf")
        return {"documents": len(self.docs), "pdfs": pdfs, "files": len(self.docs) - pdfs,
                "questions": len(self.slots)}

    def fact(self, c):
        i, f = c.fact
        at = c.doc.fact_at[i]
        return f, at

    def key(self):
        out = {}
        for c in self.slots:
            f, at = self.fact(c)
            d = c.doc
            q = self.questions.get(c.id) if self.questions else None
            literal = at["value"].value if c.kind == "literal" else None
            row = {"kind": c.kind, "pair": c.pair, "format": d.format, "path": d.path,
                   "name_style": d.entry.get("name_style"),
                   "title_style": d.entry.get("title_style") if d.format == "pdf" else None,
                   "page": at["page"], "offset": at["offset"], "depth": at["depth"], "line": at["line"],
                   "fact": {"type": f["type"], "value": at["value"].value, "accept": at["value"].accept},
                   "question": q, "copy_run": copy_run(q, d.text, literal) if q is not None else None,
                   "chat": c.chat}
            if c.kind == "lookalike":
                row["siblings"] = sorted(s.path for s in d.siblings)
            if c.kind == "deep":
                row["band"] = c.band
            out[c.id] = row
        return {"questions": out, "rule": RULE}

    def cards(self):
        out = {}
        for c in self.slots:
            f, at = self.fact(c)
            d = c.doc
            where = "%s.facts[%d]" % (d.where, c.fact[0])
            places = {"year": d.year}
            if d.period_en:
                places["period_en"] = d.period_en

            def one(m, places=places, where=where):
                if m.group(1) not in places:
                    raise DataError("%s: {%s}" % (where, m.group(1)))
                return places[m.group(1)]
            about = _need(d.entry, "about", "str", d.where)
            want = PLACEHOLDER.sub(one, _need(f, "want", "str", where)).strip()
            text = "%s You want: %s%s" % (about.strip(), want, "" if want.endswith((".", "?", "!")) else ".")
            card = {"kind": c.kind, "language": c.pair.split(">")[0], "card": text}
            if c.kind == "literal":
                card["literal"] = at["value"].value
            out[c.id] = card
        return {"cards": out}


def build_set(data, questions=None, plan=None, text_sha256=None, questions_sha256=None):
    """The set from the text file's data (and the questions, when there are any): documents, plan, facts."""
    banks = data.get("banks")
    if not isinstance(banks, dict):
        raise DataError("banks")
    docs = expand(data)
    slots = make_plan(docs, plan)
    place_facts(docs, slots)
    build_docs(docs, banks)
    for c in slots:
        if c.kind == "deep":
            lo, hi = BAND_LIMIT[c.band]
            depth = c.doc.fact_at[c.fact[0]]["depth"]
            if not (lo <= depth < hi or (hi == 1.0 and depth >= lo)):
                raise DataError(c.doc.where + ".pages")
    if questions is not None:
        unknown = sorted(set(questions) - set(c.id for c in slots))
        if unknown:
            raise DataError(unknown[0], QUESTIONS_FILE)
    return Set(docs, slots, questions, text_sha256, questions_sha256)


def load_set(data_dir=None, plan=None, need_questions=False):
    """The set from the data files in `data_dir` (default this script's folder), with its questions when their file
    is there; `need_questions` needs it, and a question for every id."""
    d = Path(data_dir) if data_dir else script_dir()
    data, text_sha = load_text(d / TEXT_FILE)
    questions, q_sha = None, None
    if need_questions or (d / QUESTIONS_FILE).exists():
        questions, q_sha = load_questions(d / QUESTIONS_FILE)
    s = build_set(data, questions, plan, text_sha, q_sha)
    if need_questions:
        missing = [i for i in s.ids if i not in questions]
        if missing:
            raise DataError(missing[0], QUESTIONS_FILE)
    return s


NOT_PUBLISHED = "%s isn't the published one (its SHA-256 differs), so the set isn't the published set"
OTHER_BYTES = "the set came out with other bytes than the published ones (its manifest's SHA-256 differs)"


def data_hashes(s):
    """How the set's data files stand against the pins: "match", "differ" (or not pinned yet: "unset"), and the
    message for the first that differs (or isn't pinned)."""
    pins = ((TEXT_SHA256, s.text_sha256, TEXT_FILE), (QUESTIONS_SHA256, s.questions_sha256, QUESTIONS_FILE))
    for pin, got, name in pins:
        if pin is not None and got != pin:
            return "differ", NOT_PUBLISHED % name
    for pin, _got, name in pins:
        if pin is None:
            return "unset", NOT_PUBLISHED % name
    return "match", None


def _holds(path, data):
    """Whether `path` is a plain file (not a link) holding exactly `data`."""
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return False
    with os.fdopen(fd, "rb") as f:
        return stat.S_ISREG(os.fstat(f.fileno()).st_mode) and f.read(len(data) + 1) == data


def write_set(s, corpus, keep=False):
    """The documents under `corpus` (folders 0700, files 0600), each file's time its document's date at 12:00 UTC.
    Nothing is written over or through what is there already (FileExistsError); with `keep` (a run in a test home
    this script made before), a document there already as a plain file with the same bytes is kept, and anything
    else in its place or its folder's fails the run (OTHER_BYTES)."""
    def taken(p):
        if keep:
            raise CheckFailed(OTHER_BYTES)
        raise FileExistsError(17, "File exists", str(p))
    corpus = Path(corpus)
    corpus.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not stat.S_ISDIR(os.lstat(str(corpus)).st_mode):
        taken(corpus)
    os.chmod(str(corpus), 0o700)
    for d in sorted(s.docs, key=lambda d: d.path):
        p = corpus / d.path
        folder = corpus
        for part in d.path.split("/")[:-1]:
            folder = folder / part
            try:
                folder.mkdir(mode=0o700)
            except FileExistsError:
                if not stat.S_ISDIR(os.lstat(str(folder)).st_mode):
                    taken(folder)
            os.chmod(str(folder), 0o700)
        try:
            fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            if not (keep and _holds(p, d.data)):
                taken(p)
        else:
            with os.fdopen(fd, "wb") as f:
                f.write(d.data)
        os.chmod(str(p), 0o600)
        t = file_time(d.date)
        os.utime(str(p), (t, t))


def file_time(day):
    return dt.datetime(day.year, day.month, day.day, 12, 0, 0, tzinfo=dt.timezone.utc).timestamp()


def generate(out_dir, data_dir=None, plan=None):
    """Write the set into `out_dir`, a new or empty folder: corpus/, key.json, cards.json, MANIFEST.json. Returns
    generate's last line."""
    out = Path(out_dir)
    not_empty = "%s isn't empty: generate writes only into a new or empty folder" % out_dir
    if os.path.lexists(str(out)) and (not out.is_dir() or os.listdir(str(out))):
        raise Refused(not_empty)
    s = load_set(data_dir, plan)
    status, msg = data_hashes(s)
    if status == "differ":
        raise CheckFailed(msg)
    sha = s.corpus_sha256()
    if CORPUS_SHA256 is not None and sha != CORPUS_SHA256:
        raise CheckFailed(OTHER_BYTES)
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(str(out), 0o700)
    try:                            # another writer in the same folder meanwhile: its files are left as they are
        write_set(s, out / "corpus")
        for name, doc in (("key.json", s.key()), ("cards.json", s.cards()), ("MANIFEST.json", s.manifest())):
            fd = os.open(str(out / name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(json_bytes(doc))
    except FileExistsError:
        raise Refused(not_empty)
    line = {"corpus_sha256": sha, "matches": sha == CORPUS_SHA256}
    line.update(s.counts())
    return line


def tokens(text, literal=None):
    """`text`'s words as copy_run counts them: NFC, lower case, Python's \\w+ runs, a literal string one word."""
    t = unicodedata.normalize("NFC", text).casefold()
    if not literal:
        return re.findall(r"\w+", t)
    parts = t.split(unicodedata.normalize("NFC", literal).casefold())
    out = []
    for i, p in enumerate(parts):
        if i:
            out.append("\0")
        out += re.findall(r"\w+", p)
    return out


def copy_run(question, text, literal=None):
    """The longest run of words `question` shares with `text`."""
    q, d = tokens(question, literal), tokens(text, literal)
    at = {}
    for i, w in enumerate(d):
        at.setdefault(w, []).append(i)
    best = 0
    for i in range(len(q)):
        if len(q) - i <= best:
            break
        for p in at.get(q[i], ()):
            n = 0
            while i + n < len(q) and p + n < len(d) and q[i + n] == d[p + n]:
                n += 1
            best = max(best, n)
    return best

# ------------------------------------------------------------------ the measures


def rank_of(ranked, gold):
    """The gold document's place in `ranked` (from 1), or 0."""
    for i, d in enumerate(ranked, 1):
        if d == gold:
            return i
    return 0


def measures(ranks):
    """MRR, MRR@10, Recall@1, @5 and @10 of a list of ranks (0: not found); None each for an empty list."""
    n = len(ranks)
    if not n:
        return {k: None for k in METRICS}
    rr = [1.0 / r if r else 0.0 for r in ranks]
    return {"mrr": round(sum(rr) / n, 4),
            "mrr@10": round(sum(x for x, r in zip(rr, ranks) if r and r <= 10) / n, 4),
            "recall@1": round(sum(1 for r in ranks if 1 <= r <= 1) / float(n), 4),
            "recall@5": round(sum(1 for r in ranks if 1 <= r <= 5) / float(n), 4),
            "recall@10": round(sum(1 for r in ranks if 1 <= r <= 10) / float(n), 4)}


def group_values(groups, dim, value):
    """The positions (in the questions' order) of the questions in a group: dim "all", "kind", "pair" or "format"."""
    n = len(groups.get("kind") or [])
    if dim == "all":
        return list(range(n))
    return [i for i, v in enumerate(groups.get(dim) or []) if v == value]


def quality_of(ranks, groups):
    out = {"all": measures(ranks)}
    for dim, values in (("kind", KINDS), ("pair", PAIRS), ("format", ("pdf", "file"))):
        out[dim] = {v: measures([ranks[i] for i in group_values(groups, dim, v)]) for v in values}
    return out


def fuse(fast_ids, exact_ids, k=FUSE_K):
    """Reciprocal rank fusion of the fast list and the exact list (each its top 50): a document scores 1/(k + its
    rank) in each list that holds it, the two added, the higher first; on a tie the better fast rank, then the better
    exact rank, then the smaller id. Exact fractions, so no order depends on rounding."""
    scores = {}
    for ranked in (fast_ids, exact_ids):
        for rank, d in enumerate(ranked, 1):
            scores[d] = scores.get(d, Fraction(0)) + Fraction(1) / (k + rank)
    fr = {d: i for i, d in enumerate(fast_ids, 1)}
    er = {d: i for i, d in enumerate(exact_ids, 1)}
    absent = len(fast_ids) + len(exact_ids) + 1
    return sorted(scores, key=lambda d: (-scores[d], fr.get(d, absent), er.get(d, absent), d))


def compare(a_rr, b_rr):
    """hayfind.report.compare's arithmetic, copied (the script runs alone): two equal-length lists of reciprocal
    ranks (the same questions, in the same order)."""
    a_rr, b_rr = [float(x) for x in a_rr], [float(x) for x in b_rr]
    if len(a_rr) != len(b_rr):
        raise ValueError("compare needs the same searches on both sides (%d vs %d)" % (len(a_rr), len(b_rr)))
    if not a_rr:
        return {"n": 0, "d_mrr": None, "lo": None, "hi": None, "wins": 0, "losses": 0, "p": 1.0,
                "d_r1": 0, "d_r5": 0, "verdict": "no data"}
    d = [x - y for x, y in zip(a_rr, b_rr)]
    wins = sum(1 for x in d if x > 1e-9)
    losses = sum(1 for x in d if x < -1e-9)
    n = wins + losses
    p = min(1.0, 2 * sum(math.comb(n, k) for k in range(0, min(wins, losses) + 1)) / 2 ** n) if n else 1.0
    rnd = random.Random(64)
    boots = sorted(statistics.fmean(rnd.choices(d, k=len(d))) for _ in range(5000))
    lo, hi = boots[124], boots[4874]
    r1 = sum(1 for x in a_rr if x >= 1 - 1e-12) - sum(1 for y in b_rr if y >= 1 - 1e-12)
    r5 = sum(1 for x in a_rr if x >= 0.2 - 1e-12) - sum(1 for y in b_rr if y >= 0.2 - 1e-12)
    verdict = "A better" if lo > 0 and p < 0.05 else "B better" if hi < 0 and p < 0.05 else "no measurable difference"
    return {"n": len(d), "d_mrr": statistics.fmean(d), "lo": lo, "hi": hi, "wins": wins, "losses": losses, "p": p,
            "d_r1": r1, "d_r5": r5, "verdict": verdict}


def rr_list(ranks):
    return [1.0 / r if r else 0.0 for r in ranks]


def compare_runs(results):
    """compare's printed lines for two runs on the same questions, fast mode."""
    if len(results) != 2:
        raise CheckFailed("give compare two runs: two result files, or set files that hold two runs between them")
    a, b = results
    keys = ("set", "ids_sha256", "corpus_sha256", "questions_sha256")
    da, db = [r.get("dataset") if isinstance(r.get("dataset"), dict) else {} for r in (a, b)]
    if [da.get(k) for k in keys] != [db.get(k) for k in keys] or not da.get("ids_sha256"):
        raise CheckFailed("%s and %s ran on other questions or another set, so they don't compare"
                          % (a.get("run"), b.get("run")))
    for r in (a, b):
        if not isinstance((r.get("ranks") or {}).get("fast"), list):
            raise CheckFailed("%s has no fast phase to compare" % r.get("run"))
    la, lb = _cell_text(a.get("run")), _cell_text(b.get("run"))
    groups = a.get("groups") or {}
    ra, rb = rr_list(a["ranks"]["fast"]), rr_list(b["ranks"]["fast"])
    lines = ["Paired by question, fast mode: %s (%s) against %s (%s), %d questions. Difference is %s's MRR minus %s's."
             % (la, _cell_text((a.get("profile") or {}).get("embedder")), lb,
                _cell_text((b.get("profile") or {}).get("embedder")), len(ra), la, lb), "",
             "| Questions | n | MRR, %s | MRR, %s | Difference | 95%% interval | Better for %s | Better for %s | "
             "Sign test p | Verdict |" % (la, lb, la, lb), "|" + "---|" * 10]
    for label, dim, value in GROUP_ROWS:
        idx = group_values(groups, dim, value)
        x, y = [ra[i] for i in idx], [rb[i] for i in idx]
        c = compare(x, y)
        if not c["n"]:
            lines.append("| %s | 0 | - | - | - | - | - | - | - | - |" % label)
            continue
        verdict = {"A better": "%s better" % la, "B better": "%s better" % lb}.get(c["verdict"], c["verdict"])
        lines.append("| %s | %d | %s | %s | %+.3f | [%+.3f, %+.3f] | %d | %d | %.3f | %s |"
                     % (label, c["n"], _f(sum(x) / len(x)), _f(sum(y) / len(y)), c["d_mrr"], c["lo"], c["hi"],
                        c["wins"], c["losses"], c["p"], verdict))
    return "\n".join(lines)

# ------------------------------------------------------------------ grade


def grade(set_dir, answers_path):
    """grade's printed lines: how many answers in `answers_path` keep their question's fact (key.json in
    `set_dir`, the folder generate wrote). Writes nothing."""
    try:
        key = json.loads((Path(set_dir) / "key.json").read_text(encoding="utf-8"))["questions"]
    except (OSError, ValueError, KeyError, TypeError):
        raise CheckFailed("%s holds no key.json: give grade the folder generate wrote" % set_dir)
    name = os.path.basename(str(answers_path))
    try:
        text = Path(answers_path).read_text(encoding="utf-8-sig")      # a byte order mark first is dropped
    except (OSError, ValueError) as e:
        raise CheckFailed("%s can't be read as JSON (%s)" % (name, type(e).__name__))
    answers = {}
    for n, ln in enumerate(text.split("\n"), 1):       # a newline ends a line; U+2028 or U+0085 in an answer doesn't
        ln = ln[:-1] if ln.endswith("\r") else ln
        if not ln.strip():
            continue
        try:
            row = json.loads(ln)
        except ValueError:
            row = None
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or not isinstance(row.get("answer"), str)):
            raise CheckFailed('line %d of %s isn\'t a JSON object with an "id" and an "answer"' % (n, name))
        answers[row["id"]] = row["answer"]
    unknown = sorted(set(answers) - set(key))
    if unknown:
        raise CheckFailed("%s answers %d questions the set doesn't have, such as %s" % (name, len(unknown), unknown[0]))
    ids = sorted(key)
    kept = [holds(answers[i], key[i]["fact"]["accept"]) if i in answers else False for i in ids]
    groups = {"kind": [key[i]["kind"] for i in ids], "pair": [key[i]["pair"] for i in ids],
              "format": ["pdf" if key[i]["format"] == "pdf" else "file" for i in ids]}
    rows = [("All", list(range(len(ids)))), ("Chat questions", [j for j, i in enumerate(ids) if key[i].get("chat")])]
    rows += [(label, group_values(groups, dim, value)) for label, dim, value in GROUP_ROWS[1:]]
    lines = ["Facts kept, of the answers in %s (an answer missing counts as not kept):" % name, "",
             "| Questions | n | Kept | Share |", "|---|---|---|---|"]
    for label, idx in rows:
        if idx:
            k = sum(1 for j in idx if kept[j])
            lines.append("| %s | %d | %d | %.3f |" % (label, len(idx), k, k / float(len(idx))))
    return "\n".join(lines)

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

# ------------------------------------------------------------------ hayfind's package: its tiers and models


def package_text(name, wheel=None, src=None):
    """The text of hayfind/<name> in the wheel (read with zipfile) or in the source tree `src`; None if absent."""
    try:
        if wheel:
            with zipfile.ZipFile(str(wheel)) as z:
                return z.read("hayfind/" + name).decode("utf-8")
        return (Path(src) / "hayfind" / name).read_text(encoding="utf-8")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None


def tier_models(tier, embedder=None, wheel=None, src=None):
    """(embedder, reranker or None, {model key: its download's repo and revision}) of `tier` as the package's
    tiers.json defines it; `embedder` must be the tier's own or one it offers."""
    text = package_text("tiers.json", wheel, src)
    try:
        data = json.loads(text) if text is not None else None
    except ValueError:
        data = None
    tiers = {t.get("name"): t for t in (data or {}).get("tiers") or [] if isinstance(t, dict)}
    t = tiers.get(tier)
    if t is None or not t.get("embedder"):
        if wheel:
            raise CheckFailed("the wheel holds no hayfind/tiers.json to read the tier's models from")
        raise CheckFailed("no hayfind package in %s (its hayfind/tiers.json can't be read)" % src)
    offered = [t["embedder"]] + list(t.get("embedder_options") or [])
    emb = embedder or t["embedder"]
    if emb not in offered:
        raise CheckFailed("tier %s runs %s, not %s" % (tier, " or ".join(offered), emb))
    rr = t.get("reranker") or None
    models = data.get("models") or {}
    repos = {}
    for key in (emb, rr):
        if key:
            dl = (models.get(key) or {}).get("download") or {}
            repos[key] = {"repo": dl.get("repo"), "revision": dl.get("revision"), "bytes": dl.get("bytes"),
                          "files": dl.get("files")}
    return emb, rr, repos


def moved_from_of(key, repo, wheel=None, src=None):
    """The repository id `key`'s weights were cached under before the hub renamed it `repo`: the moved_from of its
    row in the package's hayfind/models.py (MODELS or RERANKERS, read as text with ast, never imported), only when
    that row's id is `repo`; else None."""
    try:
        tree = ast.parse(package_text("models.py", wheel, src) or "")
    except (ValueError, SyntaxError):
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


def has_revision(folder, rev):
    """Whether the model folder `folder` holds a snapshot of exactly the revision `rev`: a folder of that name as
    written, in its letter case, and a folder of its own, never a link to another revision's."""
    snaps = os.path.join(folder, "snapshots")
    try:
        return (bool(rev) and rev in os.listdir(snaps)
                and stat.S_ISDIR(os.lstat(os.path.join(snaps, rev)).st_mode))
    except OSError:
        return False


def make_profile(th, tier, embedder, reranker, lock_dir=None):
    """The run's profile: the tier and its models, the corpus as the one root, every other source off, alerts to
    the built-in log, no job ever loaded, the index's zone UTC."""
    prof = {"contract": "profile", "contract_version": 1, "tier": tier,
            "models": {"embedder": embedder, "reranker": reranker},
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
            "memory_gb": round(int(mem) / 2 ** 30) if mem.isdigit() else None,
            "macos": _text(["/usr/bin/sw_vers", "-productVersion"]).strip() or None,
            "macos_build": _text(["/usr/bin/sw_vers", "-buildVersion"]).strip() or None,
            "arch": platform.machine() or None}


def find_tool(name):
    """The absolute path of `name` on PATH or in Homebrew's folders, or None."""
    dirs = [d for d in (os.environ.get("PATH") or "").split(os.pathsep) + list(TOOL_DIRS) if d.startswith("/")]
    found = shutil.which(name, path=os.pathsep.join(dirs))
    return found if found and os.path.isabs(found) else None


def tool_version(exe):
    """What `exe -v` says its version is (poppler's tools print it on stderr), or None."""
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "-v"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"version ([0-9][0-9A-Za-z.\-]*)", r.stdout + r.stderr)
    return m.group(1) if m else None


def pdf_facts_read(s, exe, corpus):
    """How many of the set's questions with a PDF answer have a fact line that pdftotext, reading the file under
    `corpus` as hayfind does, doesn't give as written (whitespace collapsed); of how many."""
    texts, bad, n = {}, 0, 0
    for c in s.slots:
        if c.doc.format != "pdf":
            continue
        n += 1
        if c.doc.path not in texts:
            try:
                r = subprocess.run([exe, "-enc", "UTF-8", str(Path(corpus) / c.doc.path), "-"],
                                   stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
                out = r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""
            except (OSError, subprocess.SubprocessError):
                out = ""
            texts[c.doc.path] = " ".join(unicodedata.normalize("NFC", out).split())
        line = " ".join(c.doc.fact_at[c.fact[0]]["line"].split())
        if line not in texts[c.doc.path]:
            bad += 1
    return bad, n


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
        self.notes = []
        self.lock_dir = check_lock_dir(a.gpu_lock_dir, self.th, a.share_gpu_lock)
        self.rules = OFFLINE_RULES
        self.state = os.path.join(self.th, ".hayfind")
        self.n_call = 0
        self.current_pid = None
        self.emb, self.rr, self.repos = tier_models(a.tier, a.embedder, a.wheel, None if a.wheel else a.hayfind_src)
        self.data_dir = getattr(a, "data_dir", None)       # the data files' folder: this script's, but in tests
        self.plan = getattr(a, "plan", None)
        self.docs = 0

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
        return e

    def hayfind(self, *args):
        if self.a.fake_models:
            return ["/usr/bin/python3", "-I", "-B", os.path.join(self.a.hayfind_src, "hayfind", "libexec", "hayfind")] \
                + list(args)
        return [os.path.join(self.th, ".local", "bin", "hayfind")] + list(args)

    def call(self, argv, name, env=None, timeout=None):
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
                pr.lines.append((round(time.monotonic() - t0, 2), raw.decode("utf-8", "replace").rstrip("\n")))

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
            time.sleep(0.05)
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

    # -- the steps

    def profile(self):
        """make_profile's, with Betterleaks and gitleaks, as this run's PATH or the caller's finds them, named in tools
        (collect refuses to store text it couldn't scan)."""
        prof = make_profile(self.th, self.a.tier, self.emb, self.rr, self.lock_dir)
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
                   {"made_by": "scripts/bench_files.py", "label": self.a.label, "made_utc": utc_now()})
        os.makedirs(os.path.join(self.th, "tmp"), mode=0o700, exist_ok=True)

    def make_state(self, state):
        """The state folders setup makes, for a state folder setup doesn't make (fake models)."""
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
        """Clone the account's Python, uv cache and model cache into the test home (a moved model's snapshot under
        its pinned name too), then uv tool install and hayfind setup --venv, timed."""
        a, h = self.a, self.home
        py_root = Path(a.python_from or os.path.join(h, ".local", "share", "uv", "python"))
        found = sorted(p for p in py_root.glob("cpython-%s-macos-*-none" % PYTHON_VERSION) if p.is_dir()
                       and not p.is_symlink())
        if not found:
            raise CheckFailed("no uv-managed CPython %s in %s" % (PYTHON_VERSION, py_root))
        hub = Path(self.th) / ".cache" / "huggingface" / "hub"
        clones = [(found[0], Path(self.th) / ".local" / "share" / "uv" / "python" / found[0].name),
                  (Path(a.uv_cache_from or os.path.join(h, ".cache", "uv")), Path(self.th) / ".cache" / "uv"),
                  (Path(a.hub_from or os.path.join(h, ".cache", "huggingface", "hub")), hub)]
        t0 = time.monotonic()
        for src, dst in clones:
            if not src.is_dir():
                raise CheckFailed("%s isn't there to clone" % src.name)
            clone_tree(src, dst)
            bad = links_leaving(dst)
            if bad and dst.name != "uv":
                raise Refused("%d links in the clone of %s lead out of it" % (len(bad), src.name))
        self.clone_moved(hub)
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
        pr = self.call(self.hayfind("setup", "--venv"), "setup", timeout=7200)
        steps = [int(m.group(1)) for m in (STEP_LINE.match(ln) for ln in pr.out.splitlines()) if m]
        if pr.rc != 0:
            raise CheckFailed("hayfind setup exited %d" % pr.rc)
        return {"clone_s": clone_s, "uv_tool_install_s": tool_s, "setup_s": pr.wall_s,
                "setup_steps_said": sorted(set(steps)), "wheel_sha256": sha256_file(a.wheel)}

    def clone_moved(self, hub):
        """In the test home's hub: a model whose pinned revision is only in the folder of the name its repository had
        before (moved_from_of) is cloned from there under its pinned name, and the result says so."""
        for key, r in sorted(self.repos.items()):
            if not r.get("repo"):
                continue
            new = hub / ("models--" + r["repo"].replace("/", "--"))
            if os.path.lexists(str(new)):
                continue
            old = moved_from_of(key, r["repo"], self.a.wheel)
            old_dir = hub / ("models--" + old.replace("/", "--")) if old else None
            if old_dir is not None and has_revision(str(old_dir), r["revision"]):
                clone_tree(old_dir, new)
                if links_leaving(hub):
                    raise Refused("%d links in the clone of %s lead out of it" % (len(links_leaving(hub)), key))
                self.notes.append("%s's files were in the cache only under %s, the name its repository had before: "
                                  "cloned into the test home under %s" % (key, old, r["repo"]))

    def install_sizes(self):
        th = Path(self.th)
        out = {"app": du_kib(th / ".local" / "share" / "uv" / "tools" / "hayfind"),
               "code": du_kib(os.path.realpath(os.path.join(self.state, "code"))) if os.path.exists(
                   os.path.join(self.state, "code")) else 0,
               "python": sum(du_kib(p) for p in (th / ".local" / "share" / "uv" / "python").glob("cpython-*")
                             if p.is_dir() and not p.is_symlink()),
               "venv": du_kib(os.path.join(self.state, "venv")), "models": {}}
        hub = th / ".cache" / "huggingface" / "hub"
        for key, r in sorted(self.repos.items()):
            if r.get("repo") and r.get("revision"):
                snap = hub / ("models--" + r["repo"].replace("/", "--")) / "snapshots" / r["revision"]
                out["models"][key] = {"snapshot_kib": du_kib(snap, follow=True), "download_bytes": r.get("bytes"),
                                      "download_files": r.get("files")}
        return out

    def collect(self):
        pr = self.call(self.hayfind("collect", "--json"), "collect", timeout=7200)
        if pr.rc != 0:
            raise CheckFailed("collect exited %d" % pr.rc)
        doc = _last_json(pr.out) or {}
        changed = doc.get("docs_changed")
        if changed != self.docs:
            raise CheckFailed("collect changed %s documents, not %d" % (changed, self.docs))
        count = lambda k: int(doc.get(k) or 0)          # noqa: E731
        if count("redactions") or count("chunks_withheld") or count("meta_withheld"):
            raise CheckFailed("collect redacted %d and withheld %d of the set's chunks: the set must reach the index "
                              "whole" % (count("redactions"), count("chunks_withheld") + count("meta_withheld")))
        if count("pdf_no_text"):
            raise CheckFailed("collect found no text in %d of the set's PDFs" % count("pdf_no_text"))
        if count("errors"):
            raise CheckFailed("collect reported %d errors" % count("errors"))
        return {"wall_s": pr.wall_s, "docs_changed": changed, "chunks": doc.get("chunks_added"),
                "redactions": count("redactions"), "chunks_withheld": count("chunks_withheld"),
                "pdf_no_text": count("pdf_no_text"), "errors": count("errors")}

    def embed(self):
        env = self.env()
        attempts, exits, waited, run_s = 0, [], 0.0, 0.0
        t_start = time.monotonic()
        while True:
            attempts += 1
            if attempts > EMBED_TRIES:
                raise CheckFailed("embed didn't finish in %d tries (exits %s)" % (EMBED_TRIES, exits))
            waited += self.wait_gpu(env)
            pr = self.call(self.hayfind("embed", "run", "--model", "main", "--full", "--wait-gpu", "30"), "embed",
                           env=env, timeout=86400)
            exits.append(pr.rc)
            run_s += pr.wall_s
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
        perf = perf_records(self.state)
        return {"wall_s": round(time.monotonic() - t_start, 1), "run_s": round(run_s, 1),
                "waited_s": round(waited, 1), "attempts": attempts, "exits": exits, "chunks": perf.get("chunks"),
                "tokens": perf.get("tokens"), "tok_s": perf.get("tok_s"),
                "peak_footprint_mb": perf.get("peak_footprint_mb")}

    def search_phase(self, phase, s):
        """Every question in `phase` (fast, exact or full), in the order of their ids: the first cold (after server
        stop), the rest warm; then server stop. Returns (the phase's record, each question's ranked paths)."""
        env = self.env()
        self.server_stop(env)
        ranked_by, per, busy, modes = {}, [], 0, {}
        flag = {"fast": ["--fast"], "exact": ["--exact"], "full": []}[phase]
        for i, c in enumerate(s.slots):
            if i == 0:
                self.wait_gpu(env)
            argv = self.hayfind("search", "--json", "--no-log", "-k", str(K)) + flag + ["--", s.questions[c.id]]
            for _try in range(SEARCH_BUSY_TRIES):
                pr = self.call(argv, "search-%s-%s" % (phase, c.id), env=env, timeout=1800)
                if pr.rc == 4 and "busy" in pr.err:
                    busy += 1
                    self.wait_gpu(env)
                    continue
                break
            if pr.rc not in (0, 1):
                raise CheckFailed("search %s exited %d" % (c.id, pr.rc))
            resp = json.loads(pr.out) if pr.out.strip() else {}
            paths = []
            for r in resp.get("results") or []:
                doc_id = str(r.get("doc_id") or "")
                path = doc_id[len("file:"):] if doc_id.startswith("file:") else doc_id
                if path not in s.by_path:
                    raise CheckFailed("a search result names %s, which isn't one of the set's documents" % path)
                paths.append(path)
            ranked_by[c.id] = _unique(paths)
            used = resp.get("mode_used")
            modes[used] = modes.get(used, 0) + 1
            t = resp.get("timings") or {}
            per.append({"id": c.id, "client_ms": round(pr.wall_s * 1000, 1), "server_ms": t.get("total_ms")})
        self.server_stop(env)
        write_answers(self.out / ("answers-%s.jsonl" % phase), ranked_by)
        warm = per[1:]
        return ({"mode": phase, "queries": len(per),
                 "cold": {k: per[0][k] for k in ("client_ms", "server_ms")} if per else None,
                 "warm": {"client_ms": summary(r["client_ms"] for r in warm),
                          "server_total_ms": summary(r["server_ms"] for r in warm)},
                 "busy_retries": busy, "modes_used": modes, "per_query": per}, ranked_by)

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

    def check_set(self, s):
        """The set against its pins: its status ("match", "differ" or "unset"); a run on any but "match" only with
        --accept-other-data, and its result says so."""
        status, msg = data_hashes(s)
        if status == "match" and s.corpus_sha256() != CORPUS_SHA256:
            status = "differ"
            msg = OTHER_BYTES
        if status != "match":
            if not self.a.accept_other_data:
                raise CheckFailed(msg)
            self.notes.append("the set or its data files aren't the published ones (--accept-other-data)")
        return status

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
        block = rec.result(work={"documents": self.docs})
        write_json(self.out / "conditions-full.json", block)
        return published_conditions(block)

    # -- the whole run

    def run(self):
        a = self.a
        s = load_set(self.data_dir, self.plan, need_questions=True)
        self.docs = len(s.docs)
        hashes = self.check_set(s)
        if (self.out / "result.json").exists():
            raise Refused("%s holds a result already: give each run its own --out" % self.out)
        if os.path.lexists(os.path.join(self.th, ".config", "hayfind", "profile.json")):
            raise Refused("%s has a profile already" % self.th)     # an earlier run's: its index is there too
        self.make_home()
        ids = s.ids
        groups = {"kind": [c.kind for c in s.slots], "pair": [c.pair for c in s.slots],
                  "format": ["pdf" if c.doc.format == "pdf" else "file" for c in s.slots]}
        result = {"contract": CONTRACT, "version": SCRIPT_VERSION, "run": a.label, "fake_models": bool(a.fake_models),
                  "started_utc": utc_now(), "machine": machine(), "notes": self.notes, "script_sha256": SCRIPT_SHA256,
                  "dataset": dict({"set": SET_NAME, "corpus_sha256": s.corpus_sha256(), "text_sha256": s.text_sha256,
                                   "questions_sha256": s.questions_sha256,
                                   "ids_sha256": hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest(),
                                   "hashes_match": hashes}, **s.counts()),
                  "profile": {"tier": a.tier, "embedder": self.emb, "reranker": self.rr,
                              "gpu_lock": "shared" if self.lock_dir and not _inside(self.lock_dir, self.th)
                              else "the test home's own"},
                  "install": {"measured": None, "sizes_kib": None}, "groups": groups}
        try:
            corpus = os.path.join(self.th, "corpus")
            write_set(s, corpus, keep=True)
            exe = find_tool("pdftotext")
            if not exe:
                raise CheckFailed("pdftotext isn't there: hayfind reads PDFs with poppler's pdftotext "
                                  "(brew install poppler)")
            result["tools"] = {"pdftotext": tool_version(exe), "pdfinfo": tool_version(find_tool("pdfinfo"))}
            bad, n = pdf_facts_read(s, exe, corpus)
            if bad:
                raise CheckFailed("pdftotext %s reads the fact of %d of the %d questions with a PDF answer otherwise "
                                  "than it was written, so this Mac's run wouldn't compare with others"
                                  % (result["tools"]["pdftotext"], bad, n))
            if a.fake_models:
                self.make_state(self.state)
                write_profile(self.th, self.profile())
                result["hayfind"] = {"wheel_sha256": None, "version": _version_of(a.hayfind_src)}
            else:
                result["install"]["measured"] = self.install()
                result["install"]["sizes_kib"] = self.install_sizes()
                result["hayfind"] = {"wheel_sha256": result["install"]["measured"]["wheel_sha256"],
                                     "version": self._installed_version()}
            result["tools"]["scanner"] = self.scanner_said()
            rec = self.recorder()
            if rec is not None:
                rec.wait_until_cool(max_wait=getattr(a, "gate", COOL_WAIT_S))
            with rec if rec is not None else contextlib.nullcontext():
                result["index"] = {"collect": self.collect(), "embed": self.embed(),
                                   "index_kib": index_sizes(self.state)}
                phases = ("fast", "exact", "full") if self.rr else ("fast", "exact")
                if not self.rr:
                    self.notes.append("tier %s has no reranker: a full search would be a fast one, so the run asked "
                                      "fast and exact only" % a.tier)
                result["search"], ranked = {}, {}
                for ph in phases:
                    result["search"][ph], ranked[ph] = self.search_phase(ph, s)
            if rec is not None:
                result["conditions"] = self.conditions(rec)
            ranked["fused"] = {c.id: fuse(ranked["fast"][c.id], ranked["exact"][c.id]) for c in s.slots}
            write_answers(self.out / "answers-fused.jsonl", ranked["fused"])
            result["ranks"] = {ph: ([rank_of(ranked[ph][c.id], c.doc.path) for c in s.slots] if ph in ranked
                                    else None) for ph in PHASES}
            result["quality"] = {ph: quality_of(result["ranks"][ph], groups) for ph in PHASES if ph in ranked}
        except BaseException as e:                  # what was measured before the failure, for the record
            result["failed"] = "%s: %s" % (type(e).__name__, e)
            for failed in (result["failed"], type(e).__name__):     # its text may name the test home: then its kind
                result["failed"] = failed
                try:
                    self.finish(result, "result-failed.json")
                    break
                except CheckFailed:
                    continue
                except OSError:
                    break
            raise
        finally:
            if os.path.isdir(self.state):           # a run that failed mid-search lets go of the GPU at once
                try:
                    self.server_stop(self.env())
                except (OSError, subprocess.SubprocessError, CheckFailed):
                    pass
        return self.finish(result)

    def finish(self, result, name="result.json"):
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
    """Embed's own perf records of this state folder, summed: chunks, tokens, the encode rate, the peak."""
    recs = []
    for p in sorted(Path(state, "vec").glob("*/perf-*.json")):
        try:
            recs.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    if not recs:
        return {}
    num_of = lambda k: sum(float(r.get(k) or 0) for r in recs)        # noqa: E731
    enc = num_of("embed_s")
    return {"chunks": int(num_of("chunks")), "tokens": int(num_of("tokens")),
            "tok_s": round(num_of("tokens") / enc) if enc else None,
            "peak_footprint_mb": max(int(r.get("peak_footprint_mb") or 0) for r in recs) or None}


def write_answers(path, ranked_by):
    with open(str(path), "w", encoding="utf-8") as f:
        for qid in sorted(ranked_by):
            f.write(canonical_line({"id": qid, "ranked": ranked_by[qid]}))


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
    """The keys under which `obj` holds what could be a question's text: a key in QUERY_TEXT_KEYS anywhere. A run's
    result holds question ids, counts and ranks only. Only these keys are named, never the keys above them, which
    may be anything."""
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
        raise CheckFailed("%s ran on another set than the published one" % name)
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


def mac_of(result):
    m = result.get("machine") if isinstance(result.get("machine"), dict) else {}
    return json.dumps([m.get("model"), m.get("chip"), m.get("memory_gb")])


def combine(paths, out, refuse=(), home=None, names=None):
    """Write the runs in `paths` (result.json files) to `out` as one set: {"contract": SET_CONTRACT, "version":
    SET_VERSION, "runs": [...]}, the runs in label order, the keys sorted, each run's start and end cut to their
    dates (dates_only). `home` and `names` default to the account's home folder and own_names(); `refuse` adds
    names. Each input's private strings, a time of day among them, are looked for first, so no later message can
    repeat one. Returns the labels written."""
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
        dates_only(result)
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
    """The runs in `paths`, in the order given: a result.json file is one run, a set file its runs in its order.
    A file that can't be read as JSON, or is neither, fails (CheckFailed)."""
    out = []
    for p in paths:
        name = os.path.basename(str(p))
        try:
            doc = json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise CheckFailed("%s can't be read as JSON (%s)" % (name, type(e).__name__))
        if not isinstance(doc, dict):
            raise CheckFailed("%s isn't a run's result (not a JSON object)" % name)
        if doc.get("contract") == SET_CONTRACT:
            v = doc.get("version")
            if (not isinstance(v, int) or isinstance(v, bool) or v != SET_VERSION
                    or not isinstance(doc.get("runs"), list)):
                raise CheckFailed("%s is a set of another version (%s), or holds no runs"
                                  % (name, json.dumps(doc.get("version"))))
            out.extend(doc["runs"])
        elif doc.get("contract") != CONTRACT:
            raise CheckFailed("%s isn't a run's result: its contract is %s, not %s"
                              % (name, json.dumps(doc.get("contract")), CONTRACT))
        else:
            out.append(doc)
    return out

# ------------------------------------------------------------------ the summary table


def _f(v, n=3):
    return "-" if v is None else ("%." + str(n) + "f") % v


def _models(profile):
    p = profile or {}
    return (p.get("embedder") or "-") + (" + %s" % p["reranker"] if p.get("reranker") else "")


def table(results):
    """Per run: a line naming it (its Mac, hayfind, pdftotext and models), a table of each phase's measures over
    all questions and one of each group's MRR per phase, then the run's notes. The cells are plain text
    (_cell_text)."""
    out = []
    for r in results:
        m = r.get("machine") or {}
        phases = [ph for ph in PHASES if ph in (r.get("quality") or {})]
        if out:
            out.append("")
        out.append("%s: %s, %s GB, %s, macOS %s; hayfind %s; pdftotext %s; %s" % (
            _cell_text(r.get("run")), _cell_text(m.get("chip")), _cell_text(m.get("memory_gb")),
            _cell_text(m.get("model")), _cell_text(m.get("macos")), _cell_text((r.get("hayfind") or {}).get("version")),
            _cell_text((r.get("tools") or {}).get("pdftotext")), _cell_text(_models(r.get("profile")))))
        out += ["", "| Mode | MRR | MRR@10 | Recall@1 | Recall@5 | Recall@10 |", "|" + "---|" * 6]
        for ph in phases:
            q = r["quality"][ph].get("all") or {}
            out.append("| %s | %s |" % (ph, " | ".join(_f(q.get(k)) for k in METRICS)))
        cols = [ph for ph in PHASES if ph != "full" or "full" in phases]
        out += ["", "| Questions | n | %s |" % " | ".join(cols), "|" + "---|" * (2 + len(cols))]
        groups = r.get("groups") or {}
        for label, dim, value in GROUP_ROWS:
            n = len(group_values(groups, dim, value))
            cells = []
            for ph in cols:
                q = (r.get("quality") or {}).get(ph) or {}
                g = q.get("all") if dim == "all" else (q.get(dim) or {}).get(value)
                cells.append(_f((g or {}).get("mrr")) if n else "-")
            out.append("| %s | %d | %s |" % (label, n, " | ".join(cells)))
        if r.get("notes"):
            out.append("")
            out += [str(n) for n in r["notes"]]
    return "\n".join(out)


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
    """The command line. run's options keep their names and defaults: every Mac's runs use a pinned copy of this
    script, and their result files must combine as they are."""
    ap = argparse.ArgumentParser(prog="bench_files.py",
                                 description="hayfind on a set of files and PDFs this script makes")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("generate", help="write the set's documents, answers and cards into a new folder, and "
                                        "check them")
    p.add_argument("--out", required=True, metavar="DIR",
                   help="a new or empty folder for corpus/, key.json, cards.json and MANIFEST.json")
    p = sub.add_parser("run", help="write the set into a test home, index it, ask the questions, and measure")
    p.add_argument("--test-home", required=True, metavar="DIR",
                   help="a new or empty folder that becomes HOME for every hayfind and uv command; refused, among "
                        "other cases, if it is the account's home folder or holds it, lies in a protected or "
                        "synced folder, or holds files this script didn't make")
    p.add_argument("--tier", required=True, choices=TIER_NAMES,
                   help="the tier whose models the run uses (large wants a Mac with 48 GB)")
    p.add_argument("--embedder", metavar="KEY",
                   help="another model the tier offers, instead of its default, such as voyage-4-nano on small")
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
    p.add_argument("--accept-other-data", action="store_true",
                   help="run even if the set or its data files aren't the published ones (the result says so, and "
                        "combine refuses it)")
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
    p = sub.add_parser("compare", help="two runs' MRR question by question, and which is better, for each group of "
                                       "questions")
    p.add_argument("results", nargs="+", metavar="RESULT.json|SET.json",
                   help="two result files, or set files that hold two runs between them")
    p = sub.add_parser("grade", help="how many answers keep their question's fact")
    p.add_argument("dir", metavar="DIR", help="the folder generate wrote (its key.json)")
    p.add_argument("answers", metavar="ANSWERS.jsonl", help='one {"id": ..., "answer": ...} a line')
    p = sub.add_parser("combine", help="put runs' result.json files into one set file, the one to publish")
    p.add_argument("--out", required=True, metavar="FILE",
                   help="the set file to write; refused if it is there already")
    p.add_argument("--refuse", action="append", default=[], metavar="NAME",
                   help="another name the set must not hold, such as the other Mac's host or account name "
                        "(repeatable; at least %d characters; matched as a whole word in any letter case)"
                        % NAME_MIN)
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
        if a.cmd == "generate":
            print(json.dumps(generate(a.out), sort_keys=True))
            return 0
        if a.cmd == "compare":
            print(compare_runs(load_results(a.results)))
            return 0
        if a.cmd == "grade":
            print(grade(a.dir, a.answers))
            return 0
        if a.cmd == "table":
            print(table(load_results(a.results)))
            return 0
        if a.cmd == "combine":
            short = [n for n in a.refuse if len(n.strip()) < NAME_MIN]
            if short:
                ap.error("--refuse takes names of %d characters or more" % NAME_MIN)
            labels = combine(a.results, a.out, refuse=a.refuse)
            print(json.dumps({"set": os.path.basename(a.out), "runs": labels}, sort_keys=True))
            return 0
        if a.fake_models == bool(a.wheel):
            ap.error("give --wheel (a real install) or --fake-models (with --hayfind-src and --venv-python)")
        if a.fake_models and not (a.hayfind_src and a.venv_python):
            ap.error("--fake-models needs --hayfind-src and --venv-python")
        result = Runner(a).run()
        print(table([result]))
        return 0
    except Refused as e:
        say("refused: %s" % e)
        return 3
    except CheckFailed as e:
        say("failed: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
