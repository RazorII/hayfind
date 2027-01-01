#!/usr/bin/env python3
"""benchmark_results.py: adds a benchmark run's file to docs/benchmarks/, and writes the tables and charts of
every run on docs/benchmarks.md.

    python3 scripts/benchmark_results.py check FILE (--ours | --issue N --author LOGIN [--credit])
                                               [--data DIR] [--refuse NAME ...] [--ref REF]
    python3 scripts/benchmark_results.py add FILE (--ours | --issue N --author LOGIN [--credit])
                                             [--data DIR] [--refuse NAME ...] [--ref REF]
    python3 scripts/benchmark_results.py uncredit FILE
    python3 scripts/benchmark_results.py page [--check]

FILE is the file a benchmark script's combine step wrote: a SciFact set (scripts/bench_scifact.py), a Belebele set
(scripts/bench_belebele.py), a Files and PDFs set (scripts/bench_files.py) or a runner speed pair
(scripts/bench_runner_speed.py). check reads it and changes
nothing. It finds the version of the script that made the file by the SHA-256 the file holds, among the versions REF
(main by default) has held. It runs that version's combine on the file's runs again, in a new temporary folder, with
the options the file records (for a pair, --same-weights as same_weights_declared says), with --refuse for each NAME
given and, unless --credit, for the issue author's username. The file passes only if combine writes the same file
again, apart from its count of values left out, whatever combine's exit code. So the file is what that version's
combine writes from the runs in it, and that version's refusals run again here: for the kinds it looks for anywhere,
and for the names of this Mac, of the issue's author and of --refuse. The tester's own names were looked for on the
tester's Mac. When combine refuses the runs only because of the author's username, check says so. check also fails a
file whose runs come from two Macs, a pair that isn't Ollama's run and then Osaurus's, and a run that is in
docs/benchmarks/ already. --data is for SciFact: the folder fetch wrote, so no query's text goes in.

One file is taken without a SHA-256: the SciFact set that was docs/benchmarks/scifact-2026-11.json until 0.1.4,
known by its own SHA-256. check reruns it with the bench_scifact.py it was published with, and it needs no --data,
since all it holds was public already. Its runs come from two Macs, which check takes for this file only, since add
writes each run to a file of its own.

add runs check, then writes each run of a set, or the pair, to docs/benchmarks/<benchmark>/<date>-<mac>-<n>.json,
never over a file, and runs page. <date> is the UTC day the run ended (for a pair, the later of its two). <mac> is
the Mac's model in lower case, with each run of other characters made one hyphen (Mac14,2 is mac14-2). <n> is one
more than the highest number that day and Mac has had, in the folder or in REF's history, so no number is used
twice. --credit puts the issue author's username in the file, when the report asked for it. uncredit takes it out
again, when its author asks, and runs page.

Each file holds: contract and version (the file's own, hayfind-bench-result 1); benchmark (its folder's name);
result_contract and result_version (the run's); script_sha256 and script_commit (the script that made the run, both
null for the set taken without one); hayfind (the version the run measured, or null); date; mac (model, chip,
memory_gb and macos); source (ours or issue), issue and credit; attachment_sha256 (the file as it came in); and
result (the run, unchanged).

page writes the tables and charts between the two markers on docs/benchmarks.md from the files: per benchmark a
Mermaid chart of every version's runs, then a table per version, the newest version first, with the rows in the
order of the files' names. Under each version's table comes a Test conditions table for each of its runs that
recorded the conditions it ran under (a run's `conditions` block, drawn by scripts/bench_conditions.py's table, the
same table every tool's benchmarks page uses). A run whose block says it wasn't clean shows no timings: its timed
cells say "not clean", and its Test conditions table says why. A run with no block predates them. A chart leaves out a point whose label holds anything but ASCII letters, digits, spaces and
. ( ) + - or is longer than 56 characters, or whose value isn't a number from 0 to 10 (from 0 to 1 on the nDCG@10 and
MRR charts, whose axes end at 1); its row stays in the table. With --check it writes nothing and fails when the page
differs. tests/test_s_benchmark_results.py fails then too.

Exit codes: 0 done; 1 a check failed; 2 usage; 3 refused for what the file holds. When the benchmark script's
combine fails or refuses the runs, check passes on its line and its exit code as they are.

No file holds anything about the room a run was made in: check, add and page refuse (exit 3) a file that holds a
room reader's field (ROOM_FIELDS) at any depth, naming the file and the field, and the page draws no row for the
room.

Standard library only; Python 3.9 and later (the Mac's /usr/bin/python3 runs it). check and add need git and the
repository's history.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = "docs/benchmarks"
PAGE = "docs/benchmarks.md"
HISTORY = ("history.json", "history.svg")                # scripts/bench_history.py's files in FOLDER, no run of their own
CONTRACT, VERSION = "hayfind-bench-result", 1            # the envelope's own shape
BEGIN = ("<!-- Written by scripts/benchmark_results.py page from the files in docs/benchmarks/. Edit those, not this "
         "part. -->")
END = "<!-- End of the part scripts/benchmark_results.py page writes. -->"
MAX_BYTES = 5 * 1000 * 1000                              # a file bigger than this isn't read
ISSUES = "https://github.com/RazorII/hayfind/issues/"
DEFAULT_REF = "main"
GIT_TIMEOUT_S = 120
COMBINE_TIMEOUT_S = 900
NAME_MIN = 3                                             # the scripts' --refuse takes no shorter name
SHA256 = re.compile(r"[0-9a-f]{64}")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
MAC_MODEL = re.compile(r"[A-Za-z]{2,30}\d{1,3},\d{1,3}", re.ASCII)
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")    # a GitHub username
FILE_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})-([a-z0-9]+(?:-[a-z0-9]+)*)-([1-9][0-9]*)\.json", re.ASCII)

# The one file taken without a SHA-256 in its runs: the SciFact set that was docs/benchmarks/scifact-2026-11.json until
# 0.1.4, known by its own SHA-256, rechecked with the bench_scifact.py it was published with (that file's SHA-256).
NOVEMBER_SET_SHA256 = "9f1944e4a1318a196f3978b00da1a616f5a4ef0fc4b5bb26df582da9a3d5ff27"
NOVEMBER_SCRIPT_SHA256 = "191d5444a1a8abed32bfbea64d0690c393eb9ecdd55e7806bbc883dfaf91f9c2"

# The kit's matched pairs (scripts/bench_runner_speed.py's MATCHED_PAIRS), by the names its page and form give them:
# key, name, Ollama's ids, Osaurus's ids. A test holds this to the kit's keys and ids.
PAIRS = (
    ("qwen3.5-4b-nvfp4", "4B", ("qwen3.5:4b-nvfp4", "qwen3.5:4b-mlx"), ("mlx-community/qwen3.5-4b-nvfp4",)),
    ("qwen3.8-27b-nvfp4", "27B NVFP4", ("qwen3.8:27b-mlx", "qwen3.8:27b-nvfp4"), ("mlx-community/qwen3.8-27b-nvfp4",)),
    ("qwen3.8-27b-dflash2", "27B DFlash 2", ("qwen3.8:27b-dflash2-nvfp4",), ("mlx-community/qwen3.8-27b-nvfp4",)),
    ("qwen3.8-27b-mxfp8", "27B MXFP8", ("qwen3.8:27b-mxfp8",), ("osaurusai/qwen3.8-27b-mxfp8",)),
)
ANOTHER_MODEL = "another model"
# A short tag that held a pair's own build when it ran, told by its size and quantization: a short tag can move on.
SAME_BUILD = {("qwen3.5:4b", 3973305013, "nvfp4"): "qwen3.5:4b-nvfp4"}


class Stop(Exception):
    """The line to print and the exit code."""

    def __init__(self, code, line):
        Exception.__init__(self, line)
        self.code, self.line = code, line


def failed(msg):
    return Stop(1, "failed: " + msg)


def refused(msg):
    return Stop(3, "refused: " + msg)


def usage(msg):
    return Stop(2, "usage: " + msg)


def dump(doc):
    """JSON as the benchmark scripts write it: keys sorted, indent 1, a final newline."""
    return json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def canonical(doc):
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_of(data):
    return hashlib.sha256(data).hexdigest()


def mac_part(model):
    """A Mac's model as a file name has it: lower case, each run of other characters one hyphen."""
    return re.sub(r"[^a-z0-9]+", "-", model.lower()).strip("-")


def _get(d, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v not in (float("inf"),
                                                                                            float("-inf"))


def cell(v):
    """A table cell's text: "-" for no value, and no character that would end the cell or the row."""
    if v is None or v == "":
        return "-"
    return re.sub(r"[|\r\n]+", " ", str(v)).strip() or "-"


MARKUP = re.compile(r"[\\`*_~\[\]!<>&:@$#]")             # what GFM and HTML read in a line, and GitHub's #, $ and @


def plain(v):
    """cell()'s text as plain text: a backslash before each character of MARKUP (and before the dot of "www."), so a
    Markdown reader shows the value as it is, never as a link, an HTML tag or emphasis. That was checked with a GFM
    reader, not on GitHub, which finds @mentions, #references and :emoji: in the text the Markdown gives: a
    backslash may not stop those."""
    t = MARKUP.sub(lambda m: "\\" + m.group(0), cell(v))
    return re.sub(r"(?i)(www)\.", lambda m: m.group(1) + "\\.", t)


def code(v):
    """cell()'s text as a code span: between runs of one backtick more than the longest run in it (with a space
    inside each end when it starts or ends with one), so nothing in it reads as Markdown or HTML."""
    t = cell(v)
    fence = "`" * (max([len(r) for r in re.findall(r"`+", t)] or [0]) + 1)
    if t.startswith("`") or t.endswith("`"):
        t = " %s " % t
    return fence + t + fence

# ------------------------------------------------------------------ the benchmarks


def scifact_facts(run):
    """(date, mac, hayfind) of one run of a SciFact set."""
    m = run.get("machine") if isinstance(run.get("machine"), dict) else {}
    return (run.get("ended_utc"), {"model": m.get("model"), "chip": m.get("chip"), "memory_gb": m.get("memory_gib"),
                                   "macos": m.get("macos")}, _get(run, "hayfind", "version"))


def belebele_facts(run):
    """(date, mac, hayfind) of one run of a Belebele set."""
    m = run.get("machine") if isinstance(run.get("machine"), dict) else {}
    return (run.get("date"), {"model": m.get("model"), "chip": m.get("chip"), "memory_gb": m.get("memory_gb"),
                              "macos": m.get("macos")}, _get(run, "hayfind", "version"))


def files_facts(run):
    """(date, mac, hayfind) of one run of a Files and PDFs set: the day it ended (a set keeps it as a date only), the
    Mac with its memory_gb."""
    m = run.get("machine") if isinstance(run.get("machine"), dict) else {}
    return (run.get("ended_utc"), {"model": m.get("model"), "chip": m.get("chip"), "memory_gb": m.get("memory_gb"),
                                   "macos": m.get("macos")}, _get(run, "hayfind", "version"))


def runner_speed_facts(pair):
    """(date, mac, hayfind) of a runner speed pair: the later day of its two runs, the first run's Mac, no hayfind."""
    days = [d for d in (_get(pair, "first", "date"), _get(pair, "second", "date")) if isinstance(d, str)]
    m = _get(pair, "first", "machine")
    m = m if isinstance(m, dict) else {}
    return (max(days) if len(days) == 2 else None, {"model": m.get("model"), "chip": m.get("chip"),
                                                    "memory_gb": m.get("memory_gb"), "macos": m.get("macos")}, None)


def _secs(ms):
    return "%.2f s" % (ms / 1000.0) if _num(ms) else "-"


def _three(v):
    return "%.3f" % v if _num(v) else "-"


def mac_cell(mac):
    return "%s, %s GB, %s" % (plain(mac.get("chip")), plain(mac.get("memory_gb")), plain(mac.get("model")))


def from_cell(env):
    if env.get("source") == "ours":
        return "ours"
    link = "[#%d](%s%d)" % (env["issue"], ISSUES, env["issue"])
    return link + (", %s" % env["credit"] if env.get("credit") else "")


def _row(cells):
    return "| %s |" % " | ".join(cells)


def scifact_fused(r):
    """A SciFact run's fused list (version 2): `fused` beside `search`, where the script's schema puts it, and only
    there; None when the run has none."""
    f = r.get("fused")
    return f if isinstance(f, dict) else None


def _bench_conditions():
    """The vendored scripts/bench_conditions.py, loaded only when a file holds a conditions block."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("bench_conditions",
                                                  os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                               "bench_conditions.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def conditions_of(env):
    """A run's conditions block, or None for a run (or a pair) that has none."""
    c = env["result"].get("conditions") if isinstance(env.get("result"), dict) else None
    return c if isinstance(c, dict) else None


def timings_shown(env):
    """Whether a run's timed figures go on the page: a run with no conditions block predates them; one with a block
    only when it was clean."""
    c = conditions_of(env)
    return c is None or c.get("clean") is True


NOT_CLEAN = "not clean"
# What a Test conditions table gives energy per, per benchmark: (the block's work name, factor, words), or None.
CONDITIONS_PER = {"scifact": ("documents", 1000, "1,000 documents indexed and searched"),
                  "files": ("documents", 1000, "1,000 documents indexed and searched"),
                  "belebele": None}


def conditions_lines(b, rel, env):
    """The lines under a version's table for one run's conditions block: which run it is, then its table."""
    r, mac = env["result"], env["mac"]
    models = r.get("profile") if isinstance(r.get("profile"), dict) else r.get("models")
    models = models if isinstance(models, dict) else {}
    table = _bench_conditions().table(conditions_of(env), "hayfind", CONDITIONS_PER.get(b))
    return ["", "Test conditions of the run of [%s](%s) on %s with %s:" % (env["date"], rel, mac_cell(mac),
                                                                          code(models.get("embedder"))),
            ""] + table.split("\n")


def scifact_rows(rel, env, version=1):
    """A row per search mode of the run: full first, then fast. From version 2 also exact, then the fast and exact
    lists fused, with no times (hayfind's searches don't fuse), and MRR@10 after Recall@10."""
    r, mac = env["result"], env["mac"]
    b0 = (r.get("builds") or [{}])[0] if isinstance(r.get("builds"), list) else {}
    b0 = b0 if isinstance(b0, dict) else {}
    collect, embed = _get(b0, "collect", "wall_s"), _get(b0, "embed", "run_s")
    index = "%.1f min" % ((collect + embed) / 60.0) if _num(collect) and _num(embed) else "-"
    profile = r.get("profile") if isinstance(r.get("profile"), dict) else {}
    search = r.get("search") if isinstance(r.get("search"), dict) else {}

    def row(models, mode, quality, times):
        cells = ["[%s](%s)" % (env["date"], rel), mac_cell(mac), plain(mac.get("macos")), plain(env.get("hayfind")),
                 models, plain(mode), _three(_get(quality, "ndcg@10")), _three(_get(quality, "recall@10"))]
        if version > 1:
            cells.append(_three(_get(quality, "mrr@10")))
        return _row(cells + list(times) + [from_cell(env)])

    rows = []
    for phase in ("full", "fast") if version == 1 else ("full", "fast", "exact"):
        p = search.get(phase)
        if not isinstance(p, dict):
            continue
        used = sorted(p.get("modes_used") or {}) if isinstance(p.get("modes_used"), dict) else []
        mode = " and ".join(used) if used else cell(p.get("mode"))
        models = code(profile.get("embedder"))
        if mode == "full" and profile.get("reranker"):
            models += " and %s" % code(profile.get("reranker"))
        times = ((index, _secs(_get(p, "cold", "client_ms")), _secs(_get(p, "warm", "client_ms", "p50")))
                 if phase != "exact" else ("-", "-", "-"))
        if phase != "exact" and not timings_shown(env):
            times = (NOT_CLEAN,) * 3
        rows.append(row(models, mode, p.get("quality"), times))
    fused = scifact_fused(r) if version > 1 else None
    if fused is not None:
        rows.append(row(code(profile.get("embedder")), "fused", fused.get("quality"), ("-", "-", "-")))
    return rows


def scifact_rows_2(rel, env):
    return scifact_rows(rel, env, 2)


# Belebele's languages, by the codes bench_belebele.py's pairs use.
LANGUAGES = {"en": "English", "es": "Spanish", "th": "Thai", "hu": "Hungarian", "de": "German",
             "nb": "Norwegian Bokmal"}


def belebele_rows(rel, env, version=1):
    """A row per pair of languages of the run, in its order: the vectors' order, then the reranker's where the run
    has one. From version 2 the vectors' row also has the pair's fused list (the vectors' and the exact search's,
    fused); the reranker's row has none."""
    r, mac = env["result"], env["mac"]
    models = r.get("models") if isinstance(r.get("models"), dict) else {}
    rows = []
    for e in r.get("pairs") if isinstance(r.get("pairs"), list) else []:
        if not isinstance(e, dict):
            continue
        langs = "%s, %s" % tuple(LANGUAGES[x] if isinstance(x, str) and x in LANGUAGES else plain(x)
                                 for x in (e.get("q_lang"), e.get("p_lang")))
        for mode in ("vectors", "reranked"):
            q = e.get(mode)
            if not isinstance(q, dict):
                continue
            names = code(models.get("embedder"))
            if mode == "reranked":
                names += " and %s" % code(models.get("reranker"))
            cells = ["[%s](%s)" % (env["date"], rel), mac_cell(mac), plain(env.get("hayfind")), names, langs,
                     _three(q.get("mrr")), _three(q.get("recall@1")), _three(q.get("recall@5"))]
            if version > 1:
                f = e.get("fused") if mode == "vectors" and isinstance(e.get("fused"), dict) else {}
                cells += [_three(f.get("mrr")), _three(f.get("recall@1")), _three(f.get("recall@5"))]
            rows.append(_row(cells + [from_cell(env)]))
    return rows


def belebele_rows_2(rel, env):
    return belebele_rows(rel, env, 2)


def _reranked(profile, phase):
    """Whether a Files and PDFs run's reranker ran in the search `phase`: profile.reranker set and the phase's
    modes_used holding full."""
    used = phase.get("modes_used") if isinstance(phase, dict) and isinstance(phase.get("modes_used"), dict) else {}
    return bool(profile.get("reranker")) and "full" in used


# A Files and PDFs run's modes, in the order of its rows: its three searches and the fused list, the fast and exact
# lists joined, which hayfind's searches don't give; full only for a tier with a reranker.
FILES_MODES = ("fast", "exact", "fused", "full")
FILES_MEASURES = ("mrr", "mrr@10", "recall@1", "recall@5", "recall@10")


def files_rows(rel, env):
    """A row per mode of the run, over all its questions: fast, exact and the fused list, then full where the run
    has its quality. The full row names the reranker beside the embedder where the reranker ran (_reranked), as the
    chart's label does."""
    r, mac = env["result"], env["mac"]
    profile = r.get("profile") if isinstance(r.get("profile"), dict) else {}
    search = r.get("search") if isinstance(r.get("search"), dict) else {}
    quality = r.get("quality") if isinstance(r.get("quality"), dict) else {}
    rows = []
    for mode in FILES_MODES:
        if mode == "full" and not isinstance(quality.get("full"), dict):
            continue
        names = code(profile.get("embedder"))
        if mode == "full" and _reranked(profile, search.get("full")):
            names += " and %s" % code(profile.get("reranker"))
        q = _get(quality, mode, "all")
        q = q if isinstance(q, dict) else {}
        rows.append(_row(["[%s](%s)" % (env["date"], rel), mac_cell(mac), plain(env.get("hayfind")),
                          plain(_get(r, "tools", "pdftotext")), names, plain(mode)]
                         + [_three(q.get(k)) for k in FILES_MEASURES] + [from_cell(env)]))
    return rows


def pair_name(pair):
    """The kit's matched pair the two runs' models are (as its check 5 finds it), by its name, or another model."""
    a = (_get(pair, "first", "model", "id") or "").lower() if isinstance(_get(pair, "first", "model", "id"), str) \
        else ""
    b = (_get(pair, "second", "model", "id") or "").lower() if isinstance(_get(pair, "second", "model", "id"), str) \
        else ""
    size, quant = _get(pair, "first", "model", "size_bytes"), _get(pair, "first", "model", "quantization")
    if isinstance(size, int) and isinstance(quant, str):
        a = SAME_BUILD.get((a, size, quant), a)
    for _key, name, ollama, osaurus in PAIRS:
        if a in ollama and b in osaurus:
            return name
    return ANOTHER_MODEL


def _overall(pair, measure):
    o = _get(pair, "results", "overall", measure)
    o = o if isinstance(o, dict) else {}
    ratio, verdict = o.get("ratio"), o.get("verdict")
    if _num(ratio):
        return "%.2f, %s" % (ratio, cell(verdict))
    return cell(verdict)


def runner_speed_rows(rel, env):
    pair, mac = env["result"], env["mac"]
    checks = [c for c in pair.get("checks") or [] if isinstance(c, dict)]
    held = sum(1 for c in checks if c.get("held") is True)
    return ["| [%s](%s) | %s | %s | %s | %s | %s | %d of %d | %s | %s | %s |" % (
        env["date"], rel, mac_cell(mac), cell(mac.get("macos")), pair_name(pair),
        cell(_get(pair, "first", "runner", "version")), cell(_get(pair, "second", "runner", "version")), held,
        len(checks), _overall(pair, "prefill"), _overall(pair, "decode"), from_cell(env))]

# Each reader's third function gives a file's points on its benchmark's chart: [(order, label, bar, line)], line
# None where the chart has none. chart() takes a point only when its label and values are safe to draw, takes the
# median of the points that share their order and label where the chart says so, and sorts them by order.

TIERS = {"small": 1, "medium": 2, "large": 3}


def _model_label(tier, embedder, reranked):
    """`<embedder> (tier N)`, or `<embedder> reranked (tier N)`; None when the run names no tier 1 to 3 or no
    embedder."""
    if not (isinstance(tier, str) and tier in TIERS and isinstance(embedder, str) and embedder):
        return None
    return "%s%s (tier %d)" % (embedder, " reranked" if reranked else "", TIERS[tier])


def scifact_points(env):
    """A SciFact run's points: nDCG@10 per phase, full then fast, by its tier, embedder and whether the reranker ran
    (profile.reranker set and the phase's modes_used holding full); a phase whose models an earlier phase of the run
    measured gives none."""
    r = env["result"]
    profile = r.get("profile") if isinstance(r.get("profile"), dict) else {}
    search = r.get("search") if isinstance(r.get("search"), dict) else {}
    out, seen = [], set()
    for phase in ("full", "fast"):
        p = search.get(phase)
        if not isinstance(p, dict):
            continue
        used = p.get("modes_used") if isinstance(p.get("modes_used"), dict) else {}
        reranked = bool(profile.get("reranker")) and "full" in used
        label = _model_label(profile.get("tier"), profile.get("embedder"), reranked)
        if label is None or reranked in seen:
            continue
        seen.add(reranked)
        out.append(((TIERS[profile["tier"]], reranked), label, _get(p, "quality", "ndcg@10"), None))
    return out


# The pairs bench_belebele.py measures by default (its DEFAULT_PAIRS) after English over English: the chart's caption
# calls them the other 15 pairs. A test holds this to the script's.
BELEBELE_PAIRS = ("es>es", "th>th", "hu>hu", "de>de", "nb>nb", "en>es", "es>en", "en>th", "th>en", "en>hu", "hu>en",
                  "en>de", "de>en", "en>nb", "nb>en")


def belebele_points(env):
    """A Belebele run's points: per mode, the vectors then the reranker, the mean of its pairs' drops in MRR and the
    largest of them, over the pairs that have a drop for that mode; no number when those pairs aren't BELEBELE_PAIRS,
    each once (a run of other pairs, which bench_belebele.py's --pairs makes, isn't what the caption's bar is), or
    when one of those drops isn't a number from -VALUE_MAX to VALUE_MAX (a mean of those can't overflow a float)."""
    r = env["result"]
    models = r.get("models") if isinstance(r.get("models"), dict) else {}
    pairs = [e for e in r.get("pairs") if isinstance(e, dict)] if isinstance(r.get("pairs"), list) else []
    out = []
    for mode in ("vectors", "reranked"):
        have = [e for e in pairs if isinstance(_get(e, "drop", mode), dict)]
        drops = [_get(e, "drop", mode, "mrr") for e in have]
        label = _model_label(models.get("tier"), models.get("embedder"), mode == "reranked")
        if not drops or label is None:
            continue
        names = [e.get("pair") for e in have]
        ok = (all(isinstance(n, str) for n in names) and sorted(names) == sorted(BELEBELE_PAIRS)
              and all(_num(d) and -VALUE_MAX <= d <= VALUE_MAX for d in drops))
        out.append(((TIERS[models["tier"]], mode == "reranked"), label, sum(drops) / len(drops) if ok else None,
                    max(drops) if ok else None))
    return out


def files_points(env):
    """A Files and PDFs run's points: MRR over all its questions per phase, full then fast, by its tier, embedder and
    whether the reranker ran (_reranked); a phase whose models an earlier phase of the run measured gives none. The
    exact search and the fused list give none: the chart compares the tiers' models."""
    r = env["result"]
    profile = r.get("profile") if isinstance(r.get("profile"), dict) else {}
    search = r.get("search") if isinstance(r.get("search"), dict) else {}
    out, seen = [], set()
    for phase in ("full", "fast"):
        p = search.get(phase)
        if not isinstance(p, dict):
            continue
        reranked = _reranked(profile, p)
        label = _model_label(profile.get("tier"), profile.get("embedder"), reranked)
        if label is None or reranked in seen:
            continue
        seen.add(reranked)
        out.append(((TIERS[profile["tier"]], reranked), label, _get(r, "quality", phase, "all", "mrr"), None))
    return out


def _label_piece(v):
    """A value as a chart's label shows it: a string as it is, a number as Python writes it; None for anything
    else."""
    if isinstance(v, str):
        return v
    return "%s" % v if _num(v) else None


def runner_speed_points(env):
    """A runner speed pair's points: per measure, prefill then decode, its Overall ratio, unless the measure's
    verdict is "not comparable"; the line at 1. The label names the pair, the measure, the second run's Osaurus and
    the file's Mac."""
    pair, mac = env["result"], env["mac"]
    chip = mac.get("chip")
    if isinstance(chip, str) and chip.startswith("Apple "):
        chip = chip[len("Apple "):]
    pieces = tuple(_label_piece(v) for v in (_get(pair, "second", "runner", "version"), chip, mac.get("memory_gb")))
    out = []
    for measure in ("prefill", "decode"):
        o = _get(pair, "results", "overall", measure)
        o = o if isinstance(o, dict) else {}
        if o.get("verdict") == "not comparable" or None in pieces:
            continue
        out.append(((), "%s %s (Osaurus %s on %s %s GB)" % ((pair_name(pair), measure) + pieces), o.get("ratio"),
                    1.0))
    return out


SCIFACT_HEAD = ["| Date | Mac | macOS | hayfind | Models | Mode | nDCG@10 | Recall@10 | Index time | "
                "First search (loads the model) | Later searches (median) | From |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|"]
SCIFACT_HEAD_2 = ["| Date | Mac | macOS | hayfind | Models | Mode | nDCG@10 | Recall@10 | MRR@10 | Index time | "
                  "First search (loads the model) | Later searches (median) | From |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
BELEBELE_HEAD = ["| Date | Mac | hayfind | Models | Questions, passages | MRR | Recall@1 | Recall@5 | From |",
                 "|---|---|---|---|---|---|---|---|---|"]
BELEBELE_HEAD_2 = ["| Date | Mac | hayfind | Models | Questions, passages | MRR | Recall@1 | Recall@5 | Fused MRR | "
                   "Fused Recall@1 | Fused Recall@5 | From |",
                   "|---|---|---|---|---|---|---|---|---|---|---|---|"]
FILES_HEAD = ["| Date | Mac | hayfind | pdftotext | Models | Mode | MRR | MRR@10 | Recall@1 | Recall@5 | Recall@10 | "
              "From |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
RUNNER_SPEED_HEAD = ["| Date | Mac | macOS | Pair | Ollama | Osaurus | Checks held | Prefill | Decode | From |",
                     "|---|---|---|---|---|---|---|---|---|---|"]
PRE_RELEASE = ("hayfind 0.0.0 is the pre-release of 0.1.0 that our runs of November installed, as "
               "[The runs](#the-runs) says.")

# Each benchmark: its folder, its title in messages, its heading on the page, its script, the file its combine writes
# (contract, the versions this copy takes, and the run files' contract), a reader per result contract and version
# ever read: (the run's facts, its table's rows, its points on the chart), a table per result version: (the lines
# under its heading, its head), and its chart: the caption, the value axis's title, the axis's top in thousandths
# from the bars and the lines drawn, whether the runs that share a label give one bar, their median, and, for a fixed
# axis, the largest value it shows ("most", VALUE_MAX when not given).
BENCHMARKS = {
    "scifact": {
        "title": "SciFact", "heading": "SciFact", "script": "scripts/bench_scifact.py",
        "attachment": ("hayfind-bench-scifact-set", (1,)), "run": "hayfind-bench-scifact",
        "readers": {("hayfind-bench-scifact", 1): (scifact_facts, scifact_rows, scifact_points),
                    ("hayfind-bench-scifact", 2): (scifact_facts, scifact_rows_2, scifact_points)},
        "tables": {
            1: (["Each row is one search mode of one run. Index time is the first build's collect and embed. Search "
                 "times up to hayfind 0.1.7 are rounded up, as Across releases says."], SCIFACT_HEAD),
            2: (["Each row is one search mode of one run. Index time is the first build's collect and embed. Search "
                 "times up to hayfind 0.1.7 are rounded up, as Across releases says. The fused rows fuse the fast "
                 "and exact lists, as Fused with exact search says; hayfind's searches don't fuse."], SCIFACT_HEAD_2)},
        "chart": {"caption": "nDCG@10 for each tier's models, from the runs below: the median where the same models "
                             "ran more than once.",
                  "axis": "nDCG@10", "top": lambda bars, lines: 1000, "median": True, "most": 1}},
    "belebele": {
        "title": "Belebele", "heading": "Belebele", "script": "scripts/bench_belebele.py",
        "attachment": ("hayfind-bench-belebele-set", (1,)), "run": "hayfind-bench-belebele",
        "readers": {("hayfind-bench-belebele", 1): (belebele_facts, belebele_rows, belebele_points),
                    ("hayfind-bench-belebele", 2): (belebele_facts, belebele_rows_2, belebele_points)},
        "tables": {
            1: (["Each row is one model, or a model and its reranker, on one pair of languages: the questions in the "
                 "first, the passages in the second."], BELEBELE_HEAD),
            2: (["Each row is one model, or a model and its reranker, on one pair of languages: the questions in the "
                 "first, the passages in the second. The fused columns are measured, not shipped (Fused with exact "
                 "search)."], BELEBELE_HEAD_2)},
        "chart": {"caption": "What the languages cost each model: the bar is its mean drop in MRR from English over "
                             "English across the other 15 pairs, and the line its largest drop.",
                  "axis": "Drop in MRR", "top": lambda bars, lines: _above(max(lines or bars), 50), "median": True}},
    "files": {
        "title": "Files and PDFs", "heading": "Files and PDFs", "script": "scripts/bench_files.py",
        "attachment": ("hayfind-bench-files-set", (1,)), "run": "hayfind-bench-files",
        "readers": {("hayfind-bench-files", 1): (files_facts, files_rows, files_points)},
        "tables": {
            1: (["Each row is one search mode of one run, or its fused list: its fast and exact results joined, as",
                 "[Files and PDFs](#files-and-pdfs) says."], FILES_HEAD)},
        "chart": {"caption": "MRR for each tier's models, from the runs below: the median where the same models ran "
                             "more than once.",
                  "axis": "MRR", "top": lambda bars, lines: 1000, "median": True, "most": 1}},
    "runner-speed": {
        "title": "runner speed", "heading": "Runner speed", "script": "scripts/bench_runner_speed.py",
        "attachment": ("hayfind-bench-runner-speed-pair", (1,)), "run": "hayfind-bench-runner-speed",
        "readers": {("hayfind-bench-runner-speed-pair", 1): (runner_speed_facts, runner_speed_rows,
                                                             runner_speed_points)},
        "tables": {
            1: (["Each row is one pair. Prefill and Decode are its Overall rows: Osaurus's rate over Ollama's, then "
                 "the verdict, as", "[docs/runner-speed.md](runner-speed.md#reading-the-table) says."],
                RUNNER_SPEED_HEAD)},
        "chart": {"caption": "Osaurus's rate over Ollama's for each pair below, from its Overall rows. The line is 1, "
                             "the same speed: a bar past it means Osaurus was faster. A measure that wasn't comparable "
                             "has no bar.",
                  "axis": "Osaurus over Ollama", "top": lambda bars, lines: max(1500, _above(max(bars), 250)),
                  "median": False}},
}
ORDER = ("scifact", "belebele", "files", "runner-speed")
NO_RESULT = "No result yet."

# ------------------------------------------------------------------ the charts

# A chart is a Mermaid block: horizontal bars, one bar series and maybe a line, a value axis from 0, values with three
# decimals. Its first line gives the plot less of the chart's width, so labels of up to LABEL_MAX characters keep
# their room: at Mermaid's default size a longer label hides every label on its axis.
CHART_INIT = '%%{init: {"xyChart": {"plotReservedSpacePercent": 40}}}%%'
LABEL = re.compile(r"[A-Za-z0-9 .()+-]+")                # all a label may hold: nothing ends the block or opens markup
LABEL_MAX = 56
VALUE_MAX = 10


def _drawable(v, most=VALUE_MAX):
    return _num(v) and 0 <= v <= most


def _median(values):
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _thousandths(v):
    """A value as the chart writes it, in thousandths."""
    return int(_three(v).replace(".", ""))


def _above(v, step):
    """The next multiple of `step` above `v`, both in thousandths."""
    return (v // step + 1) * step


def _axis_number(m):
    """A number of thousandths as the axis shows it: 1, 1.5, 0.15."""
    return ("%d.%03d" % divmod(m, 1000)).rstrip("0").rstrip(".")


def chart(benchmark, items):
    """The lines of `benchmark`'s caption and chart, from its files `items` [(name, envelope)] in page order: a blank
    line, the caption, a blank line and the block. [] when the benchmark has no chart or no point to draw.

    A point is left out when a value isn't a number from 0 to VALUE_MAX (or to the chart's "most") or its label
    holds anything but LABEL's characters or is longer than LABEL_MAX. Where the chart says so, the points that share
    their order and label are one bar, the median of their values. The bars are sorted by order, then by first
    appearance. A label another bar has already gets " 2" (" 3", ...) after the cap is checked, so no bar hides
    another and a bar is left out only for its own label. A value of -0.0 is written 0.000."""
    spec = BENCHMARKS[benchmark].get("chart")
    if spec is None:
        return []
    most = spec.get("most", VALUE_MAX)
    groups = []                                         # [(order, label, bars, lines)] in first appearance
    by_key = {}
    for _name, env in items:
        reader = reader_of(benchmark, env["result_contract"], env["result_version"])
        for order, label, bar, line in reader[2](env):
            if not (isinstance(label, str) and LABEL.fullmatch(label) and len(label) <= LABEL_MAX
                    and _drawable(bar, most) and (line is None or _drawable(line, most))):
                continue
            key = (order, label) if spec["median"] else len(groups)
            if key not in by_key:
                by_key[key] = (order, label, [], [])
                groups.append(by_key[key])
            by_key[key][2].append(bar)
            by_key[key][3].append(line)
    groups.sort(key=lambda g: g[0])                     # stable: first appearance within an order
    drawn, taken = [], set()
    for _order, label, bars, lines in groups:
        name, n = label, 1
        while name in taken:
            n += 1
            name = "%s %d" % (label, n)
        taken.add(name)
        drawn.append((name, _median(bars) + 0.0, None if None in lines else _median(lines) + 0.0))  # -0.0 is 0.0
    if not drawn:
        return []
    bars = [b for _n, b, _l in drawn]
    lines = [ln for _n, _b, ln in drawn] if all(ln is not None for _n, _b, ln in drawn) else []
    top = spec["top"]([_thousandths(b) for b in bars], [_thousandths(ln) for ln in lines])
    out = ["", spec["caption"], "", "```mermaid", CHART_INIT, "xychart-beta horizontal",
           "    x-axis [%s]" % ", ".join('"%s"' % n for n, _b, _l in drawn),
           '    y-axis "%s" 0 --> %s' % (spec["axis"], _axis_number(top)),
           "    bar [%s]" % ", ".join(_three(b) for b in bars)]
    if lines:
        out.append("    line [%s]" % ", ".join(_three(ln) for ln in lines))
    return out + ["```"]

# ------------------------------------------------------------------ git


def git(root, args, binary=False):
    """git's output in the repository at `root`, or None when it fails."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    try:
        r = subprocess.run(["git", "-C", root] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


def script_versions(root, ref, script):
    """{the SHA-256 of a copy of `script`: (the first commit of REF's history that holds it, the copy's bytes)}."""
    out = git(root, ["log", "--format=%H", "--full-history", "--reverse", "--end-of-options", ref, "--", script])
    found, blobs = {}, {}
    for commit in (out or "").split():
        blob = git(root, ["rev-parse", "--verify", "--quiet", "%s:%s" % (commit, script)])
        if not blob:
            continue
        blob = blob.strip()
        if blob not in blobs:
            data = git(root, ["cat-file", "blob", blob], binary=True)
            blobs[blob] = (sha256_of(data), data) if data is not None else None
        if blobs[blob] and blobs[blob][0] not in found:
            found[blobs[blob][0]] = (commit, blobs[blob][1])
    return found


def names_in_history(root, ref, folder):
    """Every file name under `folder` that REF's history has held."""
    out = git(root, ["log", "--format=", "--name-only", "--full-history", "--end-of-options", ref, "--", folder])
    return {os.path.basename(p) for p in (out or "").splitlines() if p.strip()}

# ------------------------------------------------------------------ the files in docs/benchmarks/

# No run file holds anything about the room a run was made in. These are a room reader's fields: the ambient and
# ambient_failure that bench_conditions.py 0.1.8 and earlier write in every conditions block ("not recorded" when no
# reader ran), and the fields such a reader prints. check, add and page refuse a file that holds one at any depth.
ROOM_FIELDS = ("ambient", "ambient_failure", "room", "temp_c", "humidity_pct")
# The row bench_conditions.py 0.1.8 and earlier draw for the room in a Test conditions table; the page leaves it out.
ROOM_ROW = re.compile(r"\|\s*The room\s*\|", re.I)


def room_fields(value):
    """Where the JSON value `value` holds a field of ROOM_FIELDS, at any depth, as sorted dotted paths (a field's own
    fields aren't listed again). A key from the file shows as _shown() shows a value."""
    found, stack = [], [("", value)]
    while stack:
        at, v = stack.pop()
        if isinstance(v, dict):
            for k, x in v.items():
                here = "%s.%s" % (at, _shown(k)) if at else _shown(k)
                if k in ROOM_FIELDS:
                    found.append(here)
                else:
                    stack.append((here, x))
        elif isinstance(v, list):
            stack.extend(("%s[%d]" % (at, i), x) for i, x in enumerate(v))
    return sorted(found)


def refuse_room(rel, value, where):
    """Stop (refused, exit 3) when the file `rel`, holding `value`, holds a field of ROOM_FIELDS, naming each and
    `where` it is to be taken out."""
    found = room_fields(value)
    if found:
        raise refused("%s holds %s: no run file may hold anything about the room a run was made in; take %s out of %s"
                      % (rel, ", ".join(found), "it" if len(found) == 1 else "them", where))


def read_envelope(path):
    """The envelope a file in docs/benchmarks/ holds, or None when it isn't one."""
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        env = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError):
        return None
    if len(raw) > MAX_BYTES or not isinstance(env, dict) or env.get("contract") != CONTRACT \
            or env.get("version") != VERSION or not isinstance(env.get("result"), dict):
        return None
    return env


def accepted(root):
    """{benchmark: [(file name, envelope), ...] in the order of the files' names}. Stop for a file that isn't a
    benchmark's, or isn't named by its own date and Mac."""
    top = os.path.join(root, FOLDER)
    out = {b: [] for b in ORDER}
    if not os.path.isdir(top):
        return out
    for entry in sorted(os.listdir(top)):
        path = os.path.join(top, entry)
        rel = "%s/%s" % (FOLDER, entry)
        if entry in HISTORY and os.path.isfile(path) and not os.path.islink(path):
            continue
        if entry not in BENCHMARKS or not os.path.isdir(path) or os.path.islink(path):
            raise failed("%s isn't a benchmark's file" % rel)
        for name in sorted(os.listdir(path)):
            frel = "%s/%s" % (rel, name)
            env = read_envelope(os.path.join(path, name))
            if env is not None:
                refuse_room(frel, env, "the file")
            if name.startswith(".") or not FILE_NAME.fullmatch(name) or env is None \
                    or os.path.islink(os.path.join(path, name)) or not envelope_ok(entry, env):
                raise failed("%s isn't a benchmark's file" % frel)
            m = FILE_NAME.fullmatch(name)
            if (m.group(1), m.group(2)) != (env["date"], mac_part(env["mac"]["model"])):
                raise failed("%s isn't named by its own date and Mac" % frel)
            out[entry].append((name, env))
    for b in out:
        out[b].sort(key=lambda ne: name_key(ne[0]))
    return out


def name_key(name):
    m = FILE_NAME.fullmatch(name)
    return (m.group(1), m.group(2), int(m.group(3))) if m else (name, "", 0)


def reader_of(benchmark, contract, version):
    """`benchmark`'s reader of the result `contract` at `version`, or None; a version is a whole number, never 2.0 or
    true, which would read as 2 and 1."""
    if not isinstance(version, int) or isinstance(version, bool):
        return None
    return BENCHMARKS[benchmark]["readers"].get((contract, version))


def envelope_ok(benchmark, env):
    """Whether `env` is an envelope this copy reads, in `benchmark`'s folder."""
    mac = env.get("mac")
    source, issue, credit = env.get("source"), env.get("issue"), env.get("credit")
    return (env.get("benchmark") == benchmark
            and reader_of(benchmark, env.get("result_contract"), env.get("result_version")) is not None
            and isinstance(env.get("date"), str) and DATE.fullmatch(env["date"]) is not None
            and isinstance(mac, dict) and isinstance(mac.get("model"), str) and MAC_MODEL.fullmatch(mac["model"])
            and ((source == "ours" and issue is None and credit is None)
                 or (source == "issue" and isinstance(issue, int) and not isinstance(issue, bool) and issue > 0
                     and (credit is None or (isinstance(credit, str) and LOGIN.fullmatch(credit) is not None)))))


def render(root):
    """The part of docs/benchmarks.md between the two markers, the markers included, from the files."""
    files = accepted(root)
    lines = [BEGIN]
    for b in ORDER:
        spec = BENCHMARKS[b]
        if not files[b] and not os.path.isfile(os.path.join(root, spec["script"])):
            continue                                  # a benchmark gets its heading with its script
        lines += ["", "### %s" % spec["heading"]]
        # A table per version, the newest first, each under its own heading when there are two or more; with no
        # file, the newest version's lines and no table.
        versions = sorted({env["result_version"] for _n, env in files[b]}, reverse=True) or [max(spec["tables"])]
        # The chart draws every version's files, in page order: under the heading, before the versions' own
        # headings; with one version, after its lines.
        drawn = chart(b, [(n, env) for v in versions for n, env in files[b] if env["result_version"] == v])
        if len(versions) > 1:
            lines += drawn
        for v in versions:
            intro, head = spec["tables"][v]
            if len(versions) > 1:
                lines += ["", "#### Version %d" % v]
            lines += [""] + list(intro)
            if len(versions) == 1:
                lines += drawn
            if b == "scifact" and any(env.get("hayfind") == "0.0.0" for _n, env in files[b]
                                      if env["result_version"] == v):
                lines += ["", PRE_RELEASE]            # a paragraph of its own
            lines.append("")
            if not files[b]:
                lines.append(NO_RESULT)
                continue
            lines += list(head)
            for name, env in files[b]:
                if env["result_version"] == v:
                    rows = spec["readers"][(env["result_contract"], v)][1]
                    lines += rows("benchmarks/%s/%s" % (b, name), env)
            for name, env in files[b]:
                if env["result_version"] == v and conditions_of(env) is not None:
                    lines += [line for line in conditions_lines(b, "benchmarks/%s/%s" % (b, name), env)
                              if not ROOM_ROW.match(line)]
    lines += ["", END]
    return "\n".join(lines) + "\n"


def page_text(root):
    path = os.path.join(root, PAGE)
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    lines = text.split("\n")
    if lines.count(BEGIN) != 1 or lines.count(END) != 1 or lines.index(BEGIN) > lines.index(END):
        raise failed("docs/benchmarks.md needs each of its two markers once")
    a, b = lines.index(BEGIN), lines.index(END)
    before, after = "\n".join(lines[:a]), "\n".join(lines[b + 1:])
    return text, (before + "\n" if a else "") + render(root) + after


def page(root, check=False, say=print):
    old, new = page_text(root)
    if check:
        if old != new:
            raise failed("docs/benchmarks.md doesn't show what docs/benchmarks/ holds; run python3 "
                         "scripts/benchmark_results.py page")
        return
    if old != new:
        write_over(os.path.join(root, PAGE), new.encode("utf-8"))
    say("wrote %s" % PAGE)


def write_over(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)

# ------------------------------------------------------------------ check


def read_attachment(path):
    name = os.path.basename(path)
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        doc = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        doc = None
    if not isinstance(doc, dict):
        raise failed("%s can't be read as JSON, or is bigger than 5 MB" % name)
    return name, raw, doc


def _shown(v):
    """A value from the file as a message may show it: plain text as it is, anything else as JSON in ASCII."""
    if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", v):
        return v
    return json.dumps(v, ensure_ascii=True)[:80]


def kind_of(name, doc):
    """The benchmark a file combine wrote belongs to, or Stop."""
    contract, version = doc.get("contract"), doc.get("version")
    for b in ORDER:
        spec = BENCHMARKS[b]
        if contract == spec["run"]:
            raise failed("%s is one run's file; send the file combine wrote" % name)
        if contract == spec["attachment"][0]:
            if not (isinstance(version, int) and not isinstance(version, bool) and version in spec["attachment"][1]):
                break
            return b
    raise failed("%s is %s version %s, which this copy of benchmark_results.py doesn't take"
                 % (name, _shown(contract), _shown(version)))


def runs_of(benchmark, doc):
    """The runs a file holds: a set's, or the pair's two. None when they aren't there as combine writes them."""
    if benchmark == "runner-speed":
        runs = [doc.get("first"), doc.get("second")]
    else:
        runs = doc.get("runs") if isinstance(doc.get("runs"), list) else []
    return runs if runs and all(isinstance(r, dict) for r in runs) else None


def values_in(value):
    """How many values the JSON value `value` holds: each value of a mapping and each item of a list, at any depth."""
    n, stack = 0, [value]
    while stack:
        v = stack.pop()
        items = list(v.values()) if isinstance(v, dict) else v if isinstance(v, list) else []
        n += len(items)
        stack.extend(items)
    return n


def left_out_ok(v, runs):
    """Whether a pair's left_out is what combine writes there: for each of its runs (`runs`, the first's and the
    second's), a whole number of 0 or more and no larger than the number of values that run holds (values_in)."""
    return isinstance(v, dict) and set(v) == {"first", "second"} and all(
        isinstance(v[k], int) and not isinstance(v[k], bool) and 0 <= v[k] <= values_in(r)
        for k, r in zip(("first", "second"), runs))


def same_mac(benchmark, runs):
    if benchmark == "runner-speed":
        keys = [(_get(r, "machine", "model"), _get(r, "machine", "chip"), _get(r, "machine", "memory_gb")) for r in runs]
    else:
        mem = "memory_gib" if benchmark == "scifact" else "memory_gb"     # only SciFact's runs say memory_gib
        keys = [(_get(r, "machine", "model"), _get(r, "machine", "chip"), _get(r, "machine", mem)) for r in runs]
    return len({json.dumps(k) for k in keys}) == 1


def run_combine(script_name, script, benchmark, doc, runs, refuse, data):
    """(the file the script's combine wrote, or None; its exit code; the last line it printed)."""
    tmp = tempfile.mkdtemp(prefix="benchmark-results-")
    try:
        sdir, idir, odir = (os.path.join(tmp, d) for d in ("script", "in", "out"))
        for d in (sdir, idir, odir):
            os.mkdir(d)
        sp = os.path.join(sdir, script_name)
        with open(sp, "wb") as f:
            f.write(script)
        args = ["combine"]
        if benchmark == "runner-speed":
            inputs = [os.path.join(idir, n) for n in ("first.json", "second.json")]
            out = os.path.join(odir, "pair.json")
            if doc.get("same_weights_declared") in ("yes", "no"):
                args += ["--same-weights", doc["same_weights_declared"]]
            for n in refuse:
                args += ["--refuse", n]
            args += ["--out", out]
        else:
            inputs = [os.path.join(idir, "run-%d" % i, "result.json") for i in range(1, len(runs) + 1)]
            out = os.path.join(odir, "set.json")
            args += ["--out", out]
            for n in refuse:
                args += ["--refuse", n]
            if data:
                args += ["--data", os.path.abspath(data)]
        for p, run in zip(inputs, runs):
            if not os.path.isdir(os.path.dirname(p)):
                os.mkdir(os.path.dirname(p))
            with open(p, "w", encoding="utf-8") as f:
                f.write(dump(run))
        try:
            r = subprocess.run([sys.executable, "-I", "-B", sp] + args + inputs, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, cwd=tmp, timeout=COMBINE_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError):
            return None, 1, ""
        written = None
        if os.path.isfile(out):
            with open(out, "rb") as f:
                written = f.read()
        lines = [ln for ln in r.stderr.decode("utf-8", "replace").splitlines() if ln.strip()]
        return written, r.returncode, (lines[-1] if lines else "")
    finally:
        shutil.rmtree(tmp, True)


def same_file(benchmark, written, raw):
    """Whether combine wrote the file as it came in: byte for byte, apart from a pair's count of values left out."""
    if written == raw:
        return True
    if benchmark != "runner-speed":
        return False
    try:
        got, want = json.loads(written.decode("utf-8")), json.loads(raw.decode("utf-8"))
    except ValueError:
        return False
    if not (isinstance(got, dict) and isinstance(want, dict) and "left_out" in want):
        return False
    got["left_out"] = want["left_out"]
    return dump(got).encode("utf-8") == raw


def check_options(o):
    if o.credit and (o.ours or o.issue is None):
        raise usage("--credit goes with --issue only")
    if o.ours == (o.issue is not None) or (o.issue is not None) != (o.author is not None) \
            or (o.issue is not None and (o.issue < 1 or not LOGIN.fullmatch(o.author))):
        raise usage("give --ours, or --issue with --author")
    if o.author is not None and not o.credit and len(o.author) < NAME_MIN:
        raise usage("--author shorter than %d characters can't be looked for in the file, so it goes with --credit "
                    "only" % NAME_MIN)


def check(root, o, say=print):
    """Check the file `o.file` with the options `o`; print an ok line per file add would write, and return them as
    [(path in the repository, envelope)]. Stop when it fails."""
    check_options(o)
    name, raw, doc = read_attachment(o.file)
    refuse_room(name, doc, "each run's result.json and combine again")
    benchmark = kind_of(name, doc)
    spec = BENCHMARKS[benchmark]
    november = benchmark == "scifact" and sha256_of(raw) == NOVEMBER_SET_SHA256
    if (benchmark == "scifact" and o.data is None and not november) or (benchmark != "scifact" and o.data):
        raise usage("a SciFact file needs --data, and only a SciFact file takes it")
    runs = runs_of(benchmark, doc)
    if runs is None:
        raise failed("%s isn't what combine writes from its own runs; send the file combine wrote, unchanged" % name)
    if benchmark == "runner-speed" and "left_out" in doc and not left_out_ok(doc["left_out"], runs):
        raise refused("%s holds something in left_out other than a count for each of its two runs; send the file "
                      "combine wrote, unchanged" % name)
    if november:
        sha = NOVEMBER_SCRIPT_SHA256
    else:
        shas = [r.get("script_sha256") for r in runs]
        if not all(isinstance(s, str) and SHA256.fullmatch(s) for s in shas):
            raise failed("%s doesn't say which version of its script made it; get the script again and run the test "
                         "again" % name)
        if len(set(shas)) > 1:
            raise failed("%s holds runs made by two versions of the script; run them again with one" % name)
        sha = shas[0]
    held = script_versions(root, o.ref, spec["script"]).get(sha)
    if held is None:
        raise failed("%s was made by a version of %s that %s never held; get the script again, unchanged, and run "
                     "the test again" % (name, spec["script"], o.ref))
    commit, script = held
    if not november and not same_mac(benchmark, runs):
        raise failed("%s holds runs from more than one Mac" % name)
    if benchmark == "runner-speed":
        who = (_get(runs[0], "runner", "name"), _get(runs[1], "runner", "name"))
        if who == ("osaurus", "ollama"):
            raise failed("%s has Osaurus's run first; give combine Ollama's file first" % name)
        if who != ("ollama", "osaurus"):
            raise failed("%s isn't Ollama against Osaurus" % name)
    refuse = list(o.refuse or [])
    author = o.author if o.author and not o.credit else None
    script_name = os.path.basename(spec["script"])
    written, code, line = run_combine(script_name, script, benchmark, doc, runs, refuse + ([author] if author else []),
                                      o.data)
    if written is None and author:
        again, again_code, again_line = run_combine(script_name, script, benchmark, doc, runs, refuse, o.data)
        if again is not None:
            raise refused("%s holds the issue author's username; check it with --credit only if the report asked for "
                          "credit" % name)
        code, line = again_code, again_line         # refused for something else too: say that, as it says it
    if written is None:
        raise Stop(code or 1, line or "failed: %s isn't what combine writes from its own runs; send the file combine "
                                      "wrote, unchanged" % name)
    if not same_file(benchmark, written, raw):
        raise failed("%s isn't what combine writes from its own runs; send the file combine wrote, unchanged" % name)
    have = accepted(root)
    for fname, env in have[benchmark]:
        theirs = runs_of(benchmark, env["result"]) or [env["result"]] if benchmark == "runner-speed" \
            else [env["result"]]
        if {canonical(r) for r in theirs} & {canonical(r) for r in runs}:
            raise failed("%s is in docs/benchmarks/ already, as %s/%s" % (name, benchmark, fname))
    results = [doc] if benchmark == "runner-speed" else runs
    taken = {}
    planned = []
    for result in results:
        version = result.get("version")
        reader = reader_of(benchmark, result.get("contract"), version)
        if reader is None:
            raise failed("%s is %s version %s, which this copy of benchmark_results.py doesn't take"
                         % (name, _shown(result.get("contract")), _shown(version)))
        date, mac, hayfind = reader[0](result)
        if not (isinstance(mac.get("model"), str) and MAC_MODEL.fullmatch(mac["model"])):
            raise failed("%s doesn't name the Mac's model" % name)
        if not (isinstance(date, str) and DATE.fullmatch(date)):
            raise failed("%s isn't what combine writes from its own runs; send the file combine wrote, unchanged"
                         % name)
        n = next_number(root, o.ref, benchmark, date, mac_part(mac["model"]), taken)
        fname = "%s-%s-%d.json" % (date, mac_part(mac["model"]), n)
        env = {"contract": CONTRACT, "version": VERSION, "benchmark": benchmark,
               "result_contract": result.get("contract"), "result_version": version,
               "script_sha256": None if november else sha, "script_commit": None if november else commit,
               "hayfind": hayfind, "date": date, "mac": mac,
               "source": "ours" if o.ours else "issue", "issue": None if o.ours else o.issue,
               "credit": o.author if o.credit else None, "attachment_sha256": sha256_of(raw), "result": result}
        rel = "%s/%s/%s" % (FOLDER, benchmark, fname)
        planned.append((rel, env))
        say("ok: %s (%s, %s, %s GB, %s, %s, script %s)" % (rel, spec["title"], cell(mac.get("chip")),
                                                          cell(mac.get("memory_gb")), mac["model"], date, commit[:7]))
    return planned


def next_number(root, ref, benchmark, date, mac, taken):
    """One more than the highest number `date` and `mac` have had in the folder, in REF's history and in `taken`
    (the numbers this add gives), which it then holds."""
    folder = os.path.join(root, FOLDER, benchmark)
    names = set(os.listdir(folder)) if os.path.isdir(folder) else set()
    names |= names_in_history(root, ref, "%s/%s" % (FOLDER, benchmark))
    used = [0] + taken.get((date, mac), [])
    for n in names:
        m = FILE_NAME.fullmatch(n)
        if m and (m.group(1), m.group(2)) == (date, mac):
            used.append(int(m.group(3)))
    n = max(used) + 1
    taken.setdefault((date, mac), []).append(n)
    return n


def add(root, o, say=print):
    page_text(root)                                     # the page's markers, before anything is written
    planned = check(root, o, say)
    for rel, env in planned:
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(dump(env))
        say("wrote %s" % rel)
    page(root, say=say)


def holds_name(value, name):
    """Whether a string in the JSON value `value` holds `name` as a whole word, in any letter case, as the benchmark
    scripts' --refuse looks for one."""
    word = re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(name), re.I)
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)
        elif isinstance(v, str) and word.search(v):
            return True
    return False


def uncredit(root, path, say=print):
    full = os.path.realpath(os.path.abspath(path))
    top = os.path.realpath(os.path.join(root, FOLDER))
    rel = os.path.relpath(full, os.path.realpath(root)).replace(os.sep, "/")
    parts = os.path.relpath(full, top).split(os.sep)
    env = read_envelope(full) if os.path.isfile(full) else None
    if len(parts) != 2 or parts[0] not in BENCHMARKS or env is None or not envelope_ok(parts[0], env):
        raise failed("%s isn't a benchmark's file" % rel)
    if env.get("credit") is None:
        raise failed("%s holds no username" % rel)
    if len(env["credit"]) < NAME_MIN:
        raise refused("the username in %s is too short to look for in its run; take the file out instead" % rel)
    if holds_name(env["result"], env["credit"]):
        raise refused("%s holds the author's username in its run; take the file out instead" % rel)
    env["credit"] = None
    write_over(full, dump(env).encode("utf-8"))
    say("wrote %s (the username taken out)" % rel)
    page(root, say=say)

# ------------------------------------------------------------------ the command line


def build_parser():
    ap = argparse.ArgumentParser(prog="benchmark_results.py", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    file_help = "the file a benchmark script's combine wrote (for uncredit, a file in docs/benchmarks/)"
    for cmd, text in (("check", "check a file a benchmark script's combine wrote, and change nothing"),
                      ("add", "check a file, then add each run of a set, or the pair, to docs/benchmarks/ and write "
                              "the page")):
        p = sub.add_parser(cmd, help=text, description=text)
        p.add_argument("file", metavar="FILE", help=file_help)
        p.add_argument("--ours", action="store_true", help="the file is one of our own runs")
        p.add_argument("--issue", type=int, metavar="N", help="the number of the issue the file came from")
        p.add_argument("--author", metavar="LOGIN", help="the GitHub username of the issue's author; unless "
                                                         "--credit, the file must not hold it")
        p.add_argument("--credit", action="store_true", help="put the author's username in the file, as the report "
                                                             "asked")
        p.add_argument("--data", metavar="DIR", help="SciFact only: the folder fetch wrote, so no query's text goes "
                                                     "in")
        p.add_argument("--refuse", metavar="NAME", action="append", default=[],
                       help="another name for combine to refuse, such as a name of the Mac a run of ours was made on")
        p.add_argument("--ref", metavar="REF", default=DEFAULT_REF, help="where to look for the versions of the "
                                                                          "script (default main)")
    text = "take the author's username out of a file, as its author asked, and write the page"
    p = sub.add_parser("uncredit", help=text, description=text)
    p.add_argument("file", metavar="FILE", help=file_help)
    text = "write the tables and charts on docs/benchmarks.md from the files in docs/benchmarks/"
    p = sub.add_parser("page", help=text, description=text)
    p.add_argument("--check", action="store_true", help="write nothing, and fail when the page differs from the "
                                                        "files")
    return ap


def main(argv=None, root=ROOT):
    ap = build_parser()
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 2
    try:
        if a.cmd == "check":
            check(root, a)
        elif a.cmd == "add":
            add(root, a)
        elif a.cmd == "uncredit":
            uncredit(root, a.file)
        else:
            page(root, check=a.check)
        return 0
    except Stop as e:
        print(e.line, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
