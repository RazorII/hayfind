# Benchmarks

How fast hayfind installs, indexes and answers on two Macs, and how well it finds the right documents, measured
on one public retrieval benchmark, SciFact. Every number in the SciFact tables comes from
[`scripts/bench_scifact.py`](../scripts/bench_scifact.py) (the MacBook Air's cold install was measured just before
its run and handed to the script), and our runs' raw results are in [`benchmarks/scifact/`](benchmarks/scifact/),
a file per run. The script reruns on any Mac hayfind runs on (*How to rerun*, below). [All runs](#all-runs) lists
and charts every run of each benchmark, ours and those sent in reports. [Languages](#languages) measures the models
in six languages on a second benchmark, Belebele. [Files and PDFs](#files-and-pdfs) measures them on a third: files
and PDFs in Norwegian and English that a script of ours makes, the set tier 1's default models were chosen on.

## Across releases

What hayfind scored on SciFact and how long a search took, release by release, one line per model and Mac.

![hayfind on SciFact by release: nDCG@10, recall@10 and the median search time, per model and Mac](benchmarks/history.svg)

- `nemotron3-8b-reranked` is a full search on tier 3, where the reranker reorders the top 20. Every other line is a
  search without a reranker, `nemotron3-8b` being tier 3's fast search.
- The search time is the median of the searches after the first one, which loads the model.
- Up to 0.1.7, these times are rounded up to the next step of about 0.11 seconds, because the script checked only
  every 0.1 seconds whether a search was over. From 0.2.0 on they are exact to about a hundredth of a second, so
  don't compare the two.
- In a separate test that timed both versions exactly, on the same MacBook Pro with `f2llm-v2-0.6b` and 44 of the
  questions, the median search took 0.103 s with 0.1.7 and 0.117 s with 0.2.0.
- 0.1.0 and 0.1.6 were measured with a pre-release of each, which their raw runs name as 0.0.0 and 0.1.6rc0.
- [All runs](#all-runs) has the other measures, and the runs on Belebele and on files and PDFs, which aren't in this
  chart.

<!-- bench-history:start -->
| Version | Date | Mac | Dataset | nDCG@10 ↑ | Recall@10 ↑ | Median search time (s) ↓ | Median search time with the reranker (s) ↓ | Raw run |
|---|---|---|---|---|---|---|---|---|
| 0.1.0 | 2026-11-25 | MacBook Pro, Apple M5 Pro, 64 GB (f2llm-v2-0.6b) | `BeIR/scifact` @`b3b5335604bf` | 0.6988 | 0.8328 | 0.112 |  | [`2026-11-25-mac17-8-2.json`](benchmarks/scifact/2026-11-25-mac17-8-2.json) |
| 0.1.0 | 2026-11-25 | MacBook Pro, Apple M5 Pro, 64 GB (nemotron3-8b) | `BeIR/scifact` @`b3b5335604bf` | 0.8264 | 0.94 | 0.222 |  | [`2026-11-25-mac17-8-1.json`](benchmarks/scifact/2026-11-25-mac17-8-1.json) |
| 0.1.0 | 2026-11-25 | MacBook Pro, Apple M5 Pro, 64 GB (nemotron3-8b-reranked) | `BeIR/scifact` @`b3b5335604bf` | 0.8347 | 0.9439 |  | 7.92 | [`2026-11-25-mac17-8-1.json`](benchmarks/scifact/2026-11-25-mac17-8-1.json) |
| 0.1.0 | 2026-11-26 | MacBook Air, Apple M1, 16 GB (f2llm-v2-0.6b) | `BeIR/scifact` @`b3b5335604bf` | 0.6987 | 0.8328 | 0.222 |  | [`2026-11-26-macbookair10-1-1.json`](benchmarks/scifact/2026-11-26-macbookair10-1-1.json) |
| 0.1.1 | 2026-12-01 | no run: SciFact wasn't run with this release; its models, and the code that embeds, searches and ranks, are those of 0.1.0 |  |  |  |  |  |  |
| 0.1.2 | 2026-12-01 | no run: SciFact wasn't run with this release; its models, and the code that embeds, searches and ranks, are those of 0.1.0 |  |  |  |  |  |  |
| 0.1.3 | 2026-12-02 | no run: SciFact wasn't run with this release, whose models are those of 0.1.0; it was measured on Belebele instead |  |  |  |  |  |  |
| 0.1.4 | 2026-12-06 | no run: SciFact wasn't run with this release, whose models are those of 0.1.0 |  |  |  |  |  |  |
| 0.1.5 | 2026-12-15 | no run: SciFact wasn't run with this release, whose models are those of 0.1.0; voyage-4-nano now loads through hayfind's own copy of its model class |  |  |  |  |  |  |
| 0.1.6 | 2026-12-18 | MacBook Pro, Apple M5 Pro, 64 GB (f2llm-v2-0.6b) | `BeIR/scifact` @`b3b5335604bf` | 0.6988 | 0.8328 | 0.112 |  | [`2026-12-18-mac17-8-1.json`](benchmarks/scifact/2026-12-18-mac17-8-1.json) |
| 0.1.6 | 2026-12-18 | MacBook Pro, Apple M5 Pro, 64 GB (f2llm-v2-4b) | `BeIR/scifact` @`b3b5335604bf` | 0.7786 | 0.9233 | 0.224 |  | [`2026-12-18-mac17-8-3.json`](benchmarks/scifact/2026-12-18-mac17-8-3.json) |
| 0.1.6 | 2026-12-18 | MacBook Pro, Apple M5 Pro, 64 GB (voyage-4-nano) | `BeIR/scifact` @`b3b5335604bf` | 0.6613 | 0.7689 | 0.113 |  | [`2026-12-18-mac17-8-2.json`](benchmarks/scifact/2026-12-18-mac17-8-2.json) |
| 0.1.6 | 2026-12-18 | MacBook Air, Apple M1, 16 GB (f2llm-v2-0.6b) | `BeIR/scifact` @`b3b5335604bf` | 0.6987 | 0.8328 | 0.223 |  | [`2026-12-18-macbookair10-1-1.json`](benchmarks/scifact/2026-12-18-macbookair10-1-1.json) |
| 0.1.6 | 2026-12-17 | MacBook Air, Apple M1, 16 GB (voyage-4-nano) | `BeIR/scifact` @`b3b5335604bf` | 0.6613 | 0.7689 | 0.224 |  | [`2026-12-17-macbookair10-1-1.json`](benchmarks/scifact/2026-12-17-macbookair10-1-1.json) |
| 0.1.7 | 2026-12-29 | MacBook Pro, Apple M5 Pro, 64 GB (f2llm-v2-0.6b) | `BeIR/scifact` @`b3b5335604bf` | 0.6988 | 0.8328 | 0.113 |  | [`2026-12-29-mac17-8-1.json`](benchmarks/scifact/2026-12-29-mac17-8-1.json) |
| 0.1.7 | 2026-12-29 | MacBook Pro, Apple M5 Pro, 64 GB (f2llm-v2-4b) | `BeIR/scifact` @`b3b5335604bf` | 0.7786 | 0.9233 | 0.224 |  | [`2026-12-29-mac17-8-3.json`](benchmarks/scifact/2026-12-29-mac17-8-3.json) |
| 0.1.7 | 2026-12-29 | MacBook Pro, Apple M5 Pro, 64 GB (nemotron3-8b) | `BeIR/scifact` @`b3b5335604bf` | 0.8264 | 0.94 | 0.223 |  | [`2026-12-29-mac17-8-4.json`](benchmarks/scifact/2026-12-29-mac17-8-4.json) |
| 0.1.7 | 2026-12-29 | MacBook Pro, Apple M5 Pro, 64 GB (nemotron3-8b-reranked) | `BeIR/scifact` @`b3b5335604bf` | 0.8345 | 0.9439 |  | 6.362 | [`2026-12-29-mac17-8-4.json`](benchmarks/scifact/2026-12-29-mac17-8-4.json) |
| 0.1.7 | 2026-12-29 | MacBook Pro, Apple M5 Pro, 64 GB (voyage-4-nano) | `BeIR/scifact` @`b3b5335604bf` | 0.6613 | 0.7689 | 0.112 |  | [`2026-12-29-mac17-8-2.json`](benchmarks/scifact/2026-12-29-mac17-8-2.json) |
| 0.1.7 | 2026-12-29 | MacBook Air, Apple M1, 16 GB (f2llm-v2-0.6b) | `BeIR/scifact` @`b3b5335604bf` | 0.6987 | 0.8328 | 0.224 |  | [`2026-12-29-macbookair10-1-1.json`](benchmarks/scifact/2026-12-29-macbookair10-1-1.json) |
| 0.1.7 | 2026-12-28 | MacBook Air, Apple M1, 16 GB (voyage-4-nano) | `BeIR/scifact` @`b3b5335604bf` | 0.6613 | 0.7689 | 0.223 |  | [`2026-12-28-macbookair10-1-1.json`](benchmarks/scifact/2026-12-28-macbookair10-1-1.json) |
| 0.2.0 | 2027-01-01 | MacBook Pro, Apple M5 Pro, 64 GB (f2llm-v2-0.6b) | `BeIR/scifact` @`b3b5335604bf` | 0.6988 | 0.8328 | 0.123 |  | [`2027-01-01-mac17-8-1.json`](benchmarks/scifact/2027-01-01-mac17-8-1.json) |
| 0.2.0 | 2027-01-01 | MacBook Pro, Apple M5 Pro, 64 GB (f2llm-v2-4b) | `BeIR/scifact` @`b3b5335604bf` | 0.7786 | 0.9233 | 0.156 |  | [`2027-01-01-mac17-8-3.json`](benchmarks/scifact/2027-01-01-mac17-8-3.json) |
| 0.2.0 | 2027-01-01 | MacBook Pro, Apple M5 Pro, 64 GB (nemotron3-8b) | `BeIR/scifact` @`b3b5335604bf` | 0.8264 | 0.94 | 0.189 |  | [`2027-01-01-mac17-8-4.json`](benchmarks/scifact/2027-01-01-mac17-8-4.json) |
| 0.2.0 | 2027-01-01 | MacBook Pro, Apple M5 Pro, 64 GB (nemotron3-8b-reranked) | `BeIR/scifact` @`b3b5335604bf` | 0.8345 | 0.9439 |  | 6.279 | [`2027-01-01-mac17-8-4.json`](benchmarks/scifact/2027-01-01-mac17-8-4.json) |
| 0.2.0 | 2027-01-01 | MacBook Pro, Apple M5 Pro, 64 GB (voyage-4-nano) | `BeIR/scifact` @`b3b5335604bf` | 0.6613 | 0.7689 | 0.117 |  | [`2027-01-01-mac17-8-2.json`](benchmarks/scifact/2027-01-01-mac17-8-2.json) |

The chart joins a line only between runs on the same Mac and the same dataset revision (and variant, where one is named), so a changed machine or dataset starts a new line.
<!-- bench-history:end -->

## Why these engines, in 0.2.0

**Secrets: Betterleaks in place of gitleaks.** The author of gitleaks has [declared it feature
complete](https://github.com/gitleaks/gitleaks#readme): it gets security fixes only, and the work goes on in
Betterleaks. Before moving, we ran both on 1,686 invented texts, made from the rules of gitleaks and hayfind and from
plain prose, each scanner with hayfind's own rules added. gitleaks 8.30.1 made 1,390 finds in them. Betterleaks 2.0.3
with its own rules missed 152 of those. So hayfind brings along the 132 gitleaks rules that Betterleaks has no equal
of. With them it misses none and finds one only in part. The texts come mostly from gitleaks' own rules, so they
favour gitleaks, and they don't show which scanner does better on real files. Run on 31 December 2026.

**Old character sets: a rule of our own.** A CSV file doesn't say which character set it uses. We compared our rule
with [charset_normalizer](https://github.com/jawah/charset_normalizer) 3.5.1 on 376 invented files in 14 languages,
written after the rule was finished. Ours read 362 of them correctly, letter for letter. The library read 173, and 234
when it was told which character sets to choose from. Our rule is wrong most often on a single short sentence in
Polish, Czech, Slovak or Croatian. The rule and the test files have the same author, so expect less on your own files.

**Office files and archives: our own readers, and two libraries.** hayfind reads `.xlsx`, `.pptx`, OpenDocument,
Pages, Numbers, Keynote, zip and tar with code of its own, on the Python that comes with Apple's Command Line Tools,
so there is nothing more to install for them. The old formats `.xls` and `.ppt` are read with
[xlrd](https://github.com/python-excel/xlrd) and [olefile](https://github.com/decalage2/olefile), which hayfind
includes. We chose these by reading, not by a comparison. This product includes software developed by David Giffin
<david@giffin.org>.

The search models are the same as in 0.1.7.

## The runs

| Run | Mac | Memory | macOS | Tier | Models |
|---|---|---|---|---|---|
| `air-t1` | MacBook Air, Apple M1 (no fan) | 16 GB | 26.6 (25G72) | 1 (small) | `f2llm-v2-0.6b`, no reranker |
| `pro-full` | MacBook Pro, Apple M5 Pro | 64 GB | 27.2.1 (26B131) | 3 (large) | `nemotron3-8b` and `nemotron35-rerank-8b` |
| `pro-t1` | the same MacBook Pro | 64 GB | 27.2.1 (26B131) | 1 (small) | `f2llm-v2-0.6b`, no reranker |

Tier 1 is what `hayfind setup` picks on a Mac with less than 24 GB; tier 3 from 48 GB. `pro-t1` runs tier 1 on
the larger Mac, so the two Macs can be compared on the same model.

All three runs installed the same wheel, a pre-release of 0.1.0: package version 0.0.0, SHA-256
`ae637193add798629facbfa5378727a065c38f05975402f918130ac61606bb06`, as the raw results record it. 0.1.0 adds:

- a version report (`hayfind --version`, and the version in `hayfind doctor --json`);
- a `calibrate-reword` that takes both of its files by name;
- a stricter secret scan in collect: every scan checks where gitleaks reports markers hayfind planted in the text,
  an item of 100,000 bytes or more is scanned in overlapping slices, and a password given to curl's `-u` or written
  in a URL is redacted;
- each reader saying how its own source is listed and shown;
- new load probes, the questions each model must get right every time it loads, checked on the real models;
- docstring edits.

None of the new secret-scan cases occurs in the SciFact abstracts, the largest of which is about 10 KB.

On the path that embeds, searches and ranks:

- `embed`, `replay`, `common`, `exact` and `searchlog` are unchanged;
- `server` and `results` changed in comments and docstrings only;
- `models` changed in its load probes and docstrings only;
- `client`, `cmd_search` and `schema` changed only in code these runs don't reach: the text output's result lines,
  an unused table of source names, and the upgrade of an index made before version 2 (with the pattern it now uses
  and the import it no longer needs).

Replayed from their stored query vectors, 48 logged searches on a real index give the same results on 0.1.0's code
as on the code measured here.

## The data

SciFact as the BEIR benchmark packages it: 5,183 abstracts of scientific papers (title and text), and 300 test
claims (SciFact's own dev set), each written from a sentence in a paper and judged against the abstracts that
sentence cited (339 judgements, every one scored relevant; for 112 of the claims none of those abstracts supports
or refutes it). A claim is the search; a judged abstract in the results is a hit.

- Corpus and queries: [`BeIR/scifact`](https://huggingface.co/datasets/BeIR/scifact), revision
  `b3b5335604bf5ee3c4447671af975ea25143d4f5`.
- Judgements: [`BeIR/scifact-qrels`](https://huggingface.co/datasets/BeIR/scifact-qrels), `test.tsv`, revision
  `2938d17dc3b09882fdb8c12bbbe2e2dc0e75a029`.
- Licence: SciFact's authors release its claims and their annotations under CC BY 4.0, and its abstracts, which
  come from Semantic Scholar's S2ORC, under ODC-By 1.0; until September 2023 the dataset was CC BY-NC 2.0, the
  licence the BEIR paper lists. The BeIR copies on Hugging Face are tagged CC BY-SA 4.0. The data is fetched by the
  script from Hugging Face, never copied into this repository.
- The files the script assembles, and their SHA-256 (the script checks them on every fetch):

| File | Lines | SHA-256 |
|---|---|---|
| `corpus.jsonl` | 5,183 | `6c1d26177e60966e9c153b016ce0e15f09f9d0728aeb41085d75217202aa18b5` |
| `queries.jsonl` | 1,109 | `d12457b94deaf15c382e1bd5a291366a97bd95caea6a63637dd23da438b72d08` |
| `test.tsv` | 340 (a header and 339 judgements) | `0864bb985e0ca2367ba217977e72004d549054b2b06666ed9d4825ac7c21284c` |

Citations: SciFact, Wadden et al., "Fact or Fiction: Verifying Scientific Claims", EMNLP 2020. BEIR, Thakur et al.,
"BEIR: A Heterogeneous Benchmark for Zero-shot Evaluation of Information Retrieval Models", NeurIPS 2021 Datasets
and Benchmarks.

## How a run goes

Each run happens in a fresh test home: a folder that becomes `HOME` for every hayfind command, so hayfind's state,
profile, logs and uv tools land there. The Mac's own hayfind, if it has one, is never touched, except that a run
told to share its GPU lock takes turns with it on that lock. The script:

1. writes the corpus as one text file per abstract (`<id>.txt`: the title, a blank line, the text);
2. installs hayfind there as a new user would (`uv tool install`, then `hayfind setup --venv`), with uv's Python, uv's
   package cache and the Hugging Face model cache copied in as APFS clones, so nothing is downloaded during the run;
3. writes, before setup runs, a profile with the run's tier and models, the corpus folder as the only root, and
   every other source off, so setup doesn't pick a tier itself;
4. times `hayfind collect` and `hayfind embed run --model main --full`, sampling the Mac's thermal state and memory
   pressure every 15 seconds;
5. runs the 300 test claims through `hayfind search --json --no-log -k 50`, in full mode and, where the tier has a
   reranker, again in fast mode (no reranker); each phase starts after `hayfind server stop`, so its first search is
   cold;
6. reads the search server's memory 60 seconds after its last search;
7. scores the answers (nDCG@10, Recall@10, Recall@50).

Every hayfind command runs with the network denied (unix sockets only), and no background job is ever loaded.

Sizes and memory in the tables below are in binary units (1 GiB is 1,024 MiB), as the script prints them.

## Install

| Run | Install time | Downloaded | The app | Python | The venv | Model files |
|---|---|---|---|---|---|---|
| `air-t1` | about 48 s | 48 packages (789 MiB in uv's cache) and the model (1.12 GiB) | 2.4 MiB | already there | 1.03 GiB | 1.12 GiB |
| `pro-full` | 16.5 s (warm) | none (warm) | 1.9 MiB | 76.7 MiB | 1.03 GiB | 30.5 GiB (the embedder 14.83, the reranker 15.63) |
| `pro-t1` | 16.6 s (warm) | none (warm) | 1.9 MiB | 76.7 MiB | 1.03 GiB | 1.12 GiB |

The MacBook Air's install is a cold one, measured as a new user would see it, in a reinstall just before its run:
the packages downloaded from PyPI into a new, empty cache and the model from Hugging Face with no copy of it on the
Mac (uv's Python was already there). Its Downloaded cell gives what the downloads take on disk: uv keeps the
packages unpacked in its cache, and while they downloaded the Mac took in at most about 200 MiB. Its run then
installed again from clones, as the MacBook Pro's do. The MacBook Pro's installs are warm (every package and model
already in its caches), so they show the install's own work, not a download.

Install time is `uv tool install` and `hayfind setup --venv` together; the clones the script makes first aren't
counted. In the MacBook Air's cold install the tool install took under a second and setup 48 s, of which the
packages' download took about 6 s and the model's about 18 s. From clones, like for like, `air-t1` took 0.87 s and
21.1 s, and `pro-full` 0.65 s and 15.8 s (`pro-t1`: 0.66 s and 16.0 s). The MacBook Air's sizes are its
reinstall's; its run's own install, from clones, measured the app at 1.9 MiB, as on the MacBook Pro.

## Indexing

| Run | Collect | Embed | Documents a second | Tokens a second | Peak memory (embed) |
|---|---|---|---|---|---|
| `air-t1` | 7.0 s | 50.4 min | 1.71 | 599 | 3.1 GiB |
| `pro-full` | 5.0 s | 29.5 min | 2.93 | 979 | 22.7 GiB |
| `pro-t1` | 4.8 s | 4.9 min | 17.51 | 6,447 | 3.2 GiB |

Collect reads, redacts and chunks the files (no model); embed computes the vectors. Documents a second is the
5,183 abstracts over the embed time in the table; tokens a second is hayfind's own figure, the tokens over the time
spent encoding alone, without loading and checking the model or writing the vectors. Peak memory is the embed
process's own peak phys_footprint (what Activity Monitor calls Memory), from hayfind's perf record. Collect made
5,258 chunks from the 5,183 abstracts and redacted nothing. Embed is how long `hayfind embed run` ran; a wait for the
shared GPU lock before it started isn't counted (52 s in `pro-t1`).

The MacBook Air's row is its first build; macOS's own background work was busy during its first two builds (*What
these numbers don't show*, below), and its second and third builds embedded in 49.1 and 42.3 minutes (*Heat and
throttling*, below).

## Storage

| Run | Index and vectors on disk | Per 10,000 documents |
|---|---|---|
| `air-t1` | 53 MiB | 103 MiB |
| `pro-full` | 139 MiB | 269 MiB |
| `pro-t1` | 53 MiB | 103 MiB |

The vectors are 26 MiB of that on tier 1 and 112 MiB on tier 3; the rest is the index database, about 27 MiB on
every run.

## Search speed

| Run | Mode | First search (cold) | Warm, median | Warm, 95th percentile |
|---|---|---|---|---|
| `air-t1` | fast (tier 1 has no reranker) | 7.44 s | 0.22 s | 0.22 s |
| `pro-full` | full (reranker) | 22.93 s | 7.92 s | 11.73 s |
| `pro-full` | fast | 7.42 s | 0.22 s | 0.22 s |
| `pro-t1` | fast (tier 1 has no reranker) | 2.69 s | 0.11 s | 0.11 s |

Times are what the command line waited for, end to end, starting a process per search. The cold search includes
starting the server and loading its model (and, in full mode, the reranker); the result files also hold the
server's own timings for every search. The server's own median for a warm search is 102 ms in `air-t1`, 33 ms in
`pro-t1` and 100 ms in `pro-full` (7.80 s with the reranker); the rest is the command line's own process and the
rounding described under [Across releases](#across-releases).

## Quality

| Run | Mode | nDCG@10 | Recall@10 | Recall@50 |
|---|---|---|---|---|
| `air-t1` | fast | 0.699 | 0.833 | 0.925 |
| `pro-full` | full (reranker) | 0.835 | 0.944 | 0.973 |
| `pro-full` | fast | 0.826 | 0.940 | 0.973 |
| `pro-t1` | fast | 0.699 | 0.833 | 0.925 |

Averaged over the 300 test claims; a claim with no judged abstract in its results scores 0. The two tier-1 runs,
the same model on two Macs, give the same top 10 in the same order for 267 of the 300 claims and the same abstracts
in it for 295 (counted from the runs' answers files, which aren't published); one claim's score differs, where two
abstracts swapped ranks 8 and 9.

## Heat and throttling (the fanless MacBook Air)

| Build | Embed time | First slices, texts a second | Last slices, texts a second | Thermal state seen |
|---|---|---|---|---|
| 1 | 50.4 min | 3.24, 3.71, 3.16 | 1.46, 1.17, 0.71 | fair (186 of 200 samples), no warning |
| 2 | 49.1 min | 3.13, 2.56, 2.47 | 1.40, 1.21, 0.89 | fair (all 195 samples), no warning |
| 3 | 42.3 min | 3.90, 3.35, 2.79 | 1.50, 1.27, 0.93 | fair (all 168 samples), no warning |

The MacBook Air builds the index three times back to back (the same corpus, a fresh index each time), so the same
texts can be compared as the Mac warms up. Each build embeds the 5,258 chunks in eleven slices of 512 texts (the last
holds 138); the table shows the first three and the last three, and slice 1 includes loading the model. The thermal
state is macOS's own (NSProcessInfo's: nominal, fair, serious or critical); pmset reported no thermal or performance
warning in any sample. Verdict: not seen. The third build took 0.90 times the first build's time on the same slices
(their median), and the first was the slowest of the three. A run counts as throttled only when `pmset` reports a
thermal or performance warning, or macOS's thermal state reaches serious or critical (fair doesn't count), or the
last build runs at least 1.15 times slower than the first on the same slices of texts (their median). Within a build
the texts went shortest first up to 0.1.6, so its last slices were slower on any Mac. Since 0.1.7 they go in the order
`docs/contracts.md` gives under `order.first`, and by length only within each 1,024 texts.

From 0.1.6 our runs also record the chip's temperature, the fans and the power while they ran, and so does any run
given `--sensors` (*How to rerun*, below): each run's *Test conditions* table, under its benchmark's table in
[All runs](#all-runs), shows them.

## Idle memory

| Run | Server 60 s after its last search |
|---|---|
| `air-t1` | 1.8 GiB |
| `pro-full`, reranker loaded | 38.9 GiB |
| `pro-full`, embedder only | 15.8 GiB |
| `pro-t1` | 1.8 GiB |

The server leaves by itself after ten minutes without a request, and its memory goes with it.

## On a real index

The same MacBook Pro's own hayfind index, for scale: 16,152 documents, 3.80 GB of index and vectors on disk. Its
first full build, of a smaller index than today's, by hayfind's predecessor running the same encode loop, took about
8.9 hours of encoding (532 minutes, recorded on 2026-11-03). Totals only, read from the Mac's own `hayfind status`
and index files and from that build's record, not from the script.

## What these numbers don't show

- **Recall@50, not Recall@100.** hayfind's server returns at most 50 results a search, so that is the deepest
  recall it can be asked for.
- **One corpus.** SciFact is short English abstracts in one field. Longer documents, other languages and a mix of
  sources (files, notes, conversations, pages) behave differently.
- **The reranker reorders the top 20 only,** so Recall@50 is the same with and without it; nDCG@10 and Recall@10
  are where it can move.
- **The MacBook Pro's installs are warm,** as above.
- **The Macs weren't idle.** The MacBook Air ran its benchmark with the Claude app quit, but macOS's own background
  work (Spotlight and media analysis) took up to two CPU cores at times during its first two builds. The MacBook
  Pro's runs took their turn with its own hayfind through hayfind's GPU lock, with light work in other apps beside
  them.

## Languages

How well each tier's models find the right document when the questions and the documents aren't in English,
measured on a second public benchmark, [Belebele](https://huggingface.co/datasets/facebook/belebele): 900 questions
about 488 short passages from FLORES-200, the same questions about the same passages in each language. A question is
the search, the passages in one language are the documents, and the right document is the passage the question is
about. English questions over English passages are the line every other pair is measured from, on the same 900
questions, so a pair's drop is what its languages cost the model. English questions over passages in another
language, and the reverse, measure search across languages. Every number here comes from
[`scripts/bench_belebele.py`](../scripts/bench_belebele.py), which loads the models the way hayfind does (their
pinned revisions, prompts, data type and token cap) and ranks the passages by their vectors; on tier 3 the reranker
then reorders each question's top 20, as a full search does. Our runs' raw results are listed under
[All runs](#all-runs), a file per run. Belebele is released under CC BY-SA 4.0; the script fetches it from Hugging
Face at a pinned commit, and none of it is in this repository.

MRR is the mean of one over the right passage's rank: 1.000 means every question's passage came first. Our runs of
2026-12-05, on an Apple M5 Pro with 64 GB (Mac17,8), macOS 27.2.1:

| Questions, passages | `f2llm-v2-0.6b` | `voyage-4-nano` | `f2llm-v2-4b` | `nemotron3-8b` | `nemotron3-8b` and `nemotron35-rerank-8b` |
|---|---|---|---|---|---|
| English, English | 0.943 | 0.956 | 0.954 | 0.978 | 0.986 |
| Spanish, Spanish | 0.907 | 0.940 | 0.927 | 0.968 | 0.982 |
| Thai, Thai | 0.882 | 0.918 | 0.912 | 0.954 | 0.967 |
| Hungarian, Hungarian | 0.860 | 0.914 | 0.908 | 0.965 | 0.982 |
| German, German | 0.895 | 0.945 | 0.918 | 0.974 | 0.986 |
| Norwegian Bokmal, Norwegian Bokmal | 0.876 | 0.922 | 0.914 | 0.972 | 0.984 |
| English, Spanish | 0.914 | 0.945 | 0.941 | 0.970 | 0.984 |
| Spanish, English | 0.912 | 0.928 | 0.937 | 0.971 | 0.981 |
| English, Thai | 0.914 | 0.935 | 0.939 | 0.965 | 0.980 |
| Thai, English | 0.865 | 0.903 | 0.903 | 0.939 | 0.966 |
| English, Hungarian | 0.886 | 0.930 | 0.940 | 0.967 | 0.982 |
| Hungarian, English | 0.825 | 0.897 | 0.918 | 0.957 | 0.978 |
| English, German | 0.914 | 0.948 | 0.933 | 0.974 | 0.984 |
| German, English | 0.910 | 0.927 | 0.941 | 0.967 | 0.984 |
| English, Norwegian Bokmal | 0.903 | 0.936 | 0.934 | 0.972 | 0.985 |
| Norwegian Bokmal, English | 0.882 | 0.910 | 0.921 | 0.963 | 0.974 |

Each pair's drop from English over English, on the same 900 questions: English's MRR minus the pair's, so the larger
the number, the more the languages cost the model.

| Questions, passages | `f2llm-v2-0.6b` | `voyage-4-nano` | `f2llm-v2-4b` | `nemotron3-8b` | `nemotron3-8b` and `nemotron35-rerank-8b` |
|---|---|---|---|---|---|
| Spanish, Spanish | 0.036 | 0.016 | 0.026 | 0.010 | 0.003 |
| Thai, Thai | 0.061 | 0.038 | 0.041 | 0.024 | 0.018 |
| Hungarian, Hungarian | 0.083 | 0.042 | 0.045 | 0.013 | 0.004 |
| German, German | 0.048 | 0.011 | 0.035 | 0.004 | 0.000 |
| Norwegian Bokmal, Norwegian Bokmal | 0.067 | 0.033 | 0.039 | 0.006 | 0.002 |
| English, Spanish | 0.029 | 0.011 | 0.013 | 0.008 | 0.002 |
| Spanish, English | 0.030 | 0.027 | 0.017 | 0.007 | 0.005 |
| English, Thai | 0.028 | 0.021 | 0.015 | 0.013 | 0.006 |
| Thai, English | 0.078 | 0.053 | 0.051 | 0.039 | 0.020 |
| English, Hungarian | 0.057 | 0.026 | 0.014 | 0.011 | 0.004 |
| Hungarian, English | 0.118 | 0.059 | 0.035 | 0.021 | 0.008 |
| English, German | 0.029 | 0.008 | 0.021 | 0.004 | 0.001 |
| German, English | 0.033 | 0.029 | 0.012 | 0.011 | 0.002 |
| English, Norwegian Bokmal | 0.040 | 0.019 | 0.019 | 0.007 | 0.001 |
| Norwegian Bokmal, English | 0.061 | 0.046 | 0.032 | 0.015 | 0.012 |

Within one language, Hungarian costs the three smaller models the most (0.083 for `f2llm-v2-0.6b`, 0.042 for
`voyage-4-nano`, 0.045 for `f2llm-v2-4b`) and Thai costs `nemotron3-8b` the most (0.024). Across languages, the
direction matters. An English question finds a passage in another language about as well as a question in that
language does, or better: `f2llm-v2-0.6b` loses 0.057 with English questions over Hungarian passages and 0.083 with
Hungarian ones. The hardest pair for every model is Thai or Hungarian questions over English passages: 0.118 for
`f2llm-v2-0.6b` with Hungarian questions, 0.039 for `nemotron3-8b` with Thai ones. For text mostly not in English,
tier 1's `voyage-4-nano` is the better choice: its MRR is higher than `f2llm-v2-0.6b`'s in all 16 pairs, English
over English included, its largest drop is half the default's (0.059 against 0.118), and within one language it
scores as high as tier 2's `f2llm-v2-4b` or higher. The reranker raises `nemotron3-8b`'s MRR in every pair, least for English over English (0.978
to 0.986) and most for Thai questions over English passages (0.939 to 0.966), and narrows every drop: those Thai
questions cost 0.020 with it, not 0.039. It costs time. On this Mac it took 40,073 s to reorder the top 20 for 16
pairs of 900 questions, about 2.8 s a search on passages this short; *Search speed*, above, has a search's time on
SciFact's longer abstracts.

**Exact search splits words at spaces and punctuation.** hayfind's exact search uses SQLite's full-text index with
its `unicode61` tokenizer, which takes a word to end at a space or a punctuation mark. Thai is written without spaces
between words, so hayfind also splits Thai text into overlapping pairs of characters (`common.thai_bigrams`), in the
index and in the search, and an exact search finds a Thai word inside a run of text. Chinese, Japanese and Korean get
no such step, so exact search is weak for them: it finds a word only where a space or a punctuation mark sets it
apart. Search by meaning doesn't split text into words this way, so this limit isn't its own; Chinese, Japanese and
Korean aren't among the languages measured above.

### How to run it

You need hayfind installed and set up (`hayfind setup`), with the models of the tier you measure in its Hugging Face
cache, and a clone of this repository. The run reads the weights where setup put them, as APFS clones in a test home
on the same volume, and downloads nothing.

```bash
python3 scripts/bench_belebele.py fetch --data ~/bench/belebele
python3 scripts/bench_belebele.py run --data ~/bench/belebele --test-home ~/bench/th-belebele \
  --tier small --label my-small --out ~/bench/out-belebele \
  --hayfind-src ~/.hayfind/code --venv-python ~/.hayfind/venv/bin/python \
  --gpu-lock-dir ~/.hayfind/run --share-gpu-lock
python3 scripts/bench_belebele.py combine --out ~/bench/my-belebele.json ~/bench/out-*/result.json
python3 scripts/bench_belebele.py table ~/bench/my-belebele.json
```

`--tier small` measures `f2llm-v2-0.6b` on any Mac, `--tier small --embedder voyage-4-nano` measures `voyage-4-nano`, `--tier medium` tier 2's model, and `--tier large` tier 3's with its reranker (it needs 48 GB). Every run also ranks each question with hayfind's exact search and fuses the two lists (Fused with exact search).
On our Mac a run took 1 to 8 minutes on tiers 1 and 2 and 11 h 20 min on
tier 3, 98% of it reranking. Each run needs its own `--test-home` and `--out`. `--pairs 'es>es,en>es'` (in quotes,
since a shell reads `>` as a redirect) measures only those pairs; English over English is always added, since every
drop is measured from it. The two GPU lock options let the run take turns with the hayfind on the Mac, so the two
never hold models at the same time. `combine` puts finished runs of one Mac into one file. It refuses a run with fake
models, a failed run, a run on other data than Belebele's published files, any path, an email address, this Mac's host or
account name (and any name given with `--refuse`) and a time of day. `table` reads that file too. `python3
scripts/bench_belebele.py run --help` lists every option, and the script's docstring says what it measures and what
it refuses.

To add your runs to [All runs](#all-runs), drag the file `combine` wrote into a
[Belebele report](https://github.com/RazorII/hayfind/issues/new?template=6-belebele.yml). If you say yes on the form
and the file passes our check, we add it, with your GitHub username if you ask for it.

## Files and PDFs

How well each tier's models find the right file or PDF when it has look-alikes, when the answer is deep in a long
PDF, and when the question and the document are in Norwegian or English, either way. SciFact and Belebele have no
PDFs and no look-alikes, and people's own files can't be published. So
[`scripts/bench_files.py`](../scripts/bench_files.py) makes the set itself, from two files beside it: the same
bytes on every Mac, and nothing downloaded. Every name, number and date in it is made up, and no person is named;
any match with a real one is chance. The set, its questions and the script are under hayfind's MIT licence.

**The documents.** 392 of them, about 3.5 MB: 162 PDFs and 230 Markdown and text files, about half in
Norwegian Bokmal and half in English.

- Eight families of twelve PDFs, each from one sender: power bills, payslips, bank statements and broadband
  invoices in Norwegian; a printer's invoices, phone bills, energy statements and insurance renewals in English.
  Some families' file names give the month; others are only a number, as downloads often are.
- Six long PDFs of 60 to 120 pages: a housing co-op's annual report, a municipal plan and a heat pump manual in
  Norwegian; a bread maker manual, a charity's annual report and an engineering firm's design notes in English.
- 60 one-off PDFs: letters, receipts, tickets, contracts and certificates.
- 170 notes, settings references and change logs, in Markdown and plain text, and 60 more files on other topics
  that no question is about.

Each PDF is set in the standard Helvetica font with a clean text layer, so pdftotext, which hayfind reads PDFs
with, gives each line as written. Two in three have a title, which hayfind indexes with the file's name.

**The questions.** 300, each with one right document and one fact in it that answers the question:

| Kind | Questions | What it asks for |
|---|---|---|
| Look-alikes | 90 | one PDF of a family, by its month or by a detail only it holds |
| Deep in a long PDF | 45 | a fact past the middle of a long PDF, 30 of them past three quarters |
| Other words | 105 | a fact, in other words than the document's, with no digit and no word of the file's name or title |
| Exact string | 60 | a fact, by an exact string that exact search takes as it is: an invoice number, a setting's name in quotes, a product code |

105 are Norwegian questions about Norwegian documents, 105 English about English, 45 Norwegian about English and
45 English about Norwegian. 225 have a PDF as the answer and 75 a Markdown or text file. Each question was written
from a short description of its fact, without the documents and before any search; the script's tests refuse a
question that repeats five words in a row from its document. `generate` writes the descriptions into `cards.json`,
so anyone can see what each question's writer saw, and each question's answer into `key.json`. A language
model wrote the documents' text, and the questions from the cards alone. Before the set was frozen, a model checked
each question against its card and the line of the document that holds its fact, and a model that never saw the
cards translated each Norwegian question back into English; a question whose translation asked for something other
than its card was written again from the card. No person checked the questions.

**What is measured.** MRR is the mean of one over the right document's rank among the first 50 results, and 0 when
it isn't there: 1.000 means every question's document came first. Fast is search by meaning without the reranker
(`--fast`), exact the full-text index alone (`--exact`), and full a search with the reranker, which only tier 3
has. Fused joins each question's fast and exact results by reciprocal rank fusion: a document scores one over 60
plus its rank in each list, and the two are added. hayfind doesn't fuse; this column measures whether it should.
Exact search uses no model, so its column is the same for every tier.

Our runs of 2026-12-18, on an Apple M5 Pro with 64 GB (Mac17,8), macOS 27.3, hayfind 0.1.6rc0 (a pre-release of
0.1.6), pdftotext 26.12.0. MRR:

| Questions | `f2llm-v2-0.6b`, fast | `voyage-4-nano`, fast | Exact | `f2llm-v2-0.6b`, fused | `voyage-4-nano`, fused |
|---|---|---|---|---|---|
| All 300 | 0.765 | 0.859 | 0.518 | 0.655 | 0.653 |
| PDF answers (225) | 0.767 | 0.855 | 0.517 | 0.641 | 0.647 |
| File answers (75) | 0.759 | 0.871 | 0.521 | 0.695 | 0.671 |
| Look-alikes (90) | 0.733 | 0.824 | 0.426 | 0.614 | 0.616 |
| Deep in a long PDF (45) | 0.978 | 1.000 | 0.667 | 0.713 | 0.704 |
| Other words (105) | 0.700 | 0.845 | 0.257 | 0.467 | 0.478 |
| Exact string (60) | 0.767 | 0.828 | 1.000 | 1.000 | 0.975 |
| Norwegian, Norwegian (105) | 0.820 | 0.843 | 0.594 | 0.783 | 0.762 |
| English, English (105) | 0.770 | 0.915 | 0.705 | 0.817 | 0.845 |
| Norwegian, English (45) | 0.645 | 0.814 | 0.193 | 0.282 | 0.287 |
| English, Norwegian (45) | 0.744 | 0.809 | 0.229 | 0.351 | 0.315 |

The language rows give the question's language first, then the document's. [All runs](#all-runs) has MRR@10 (0
past rank 10), Recall@1, Recall@5 and Recall@10 for every mode, and the result files have each question's rank.

### Tier 1's default

On our own files, `f2llm-v2-0.6b` found the answers to file and PDF questions better than `voyage-4-nano` (129
questions, MRR 0.07 higher), while on Belebele, above, `voyage-4-nano` did better in every pair. So the open
question was files and PDFs, and this set answered it by a rule written before the runs: `f2llm-v2-0.6b` stays
the default if it is better on all 300 questions or on the 225 with a PDF answer, and otherwise `voyage-4-nano`
becomes it, if indexing with it takes no more memory than with `f2llm-v2-0.6b` on the Macs we measured. Runs
others sent on [#5](https://github.com/RazorII/hayfind/issues/5) count too: where one pointed the other way, we
compared the two before the default was chosen. Better means, comparing the
two question by question in fast mode, that the 95% interval of the mean difference in one over the rank, from
5,000 bootstrap resamples, leaves out zero, and that a two-sided sign test over the questions they ranked
differently gives p below 0.05. Anything else is no measurable difference, and the interval shows how large a
difference the set could have missed. `python3 scripts/bench_files.py compare` prints this table for any two runs.

| Questions | n | `f2llm-v2-0.6b` | `voyage-4-nano` | Difference | 95% interval | Better for `f2llm-v2-0.6b` | Better for `voyage-4-nano` | Sign test p | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| All | 300 | 0.765 | 0.859 | -0.094 | [-0.132, -0.056] | 26 | 83 | 0.000 | `voyage-4-nano` better |
| PDF answers | 225 | 0.767 | 0.855 | -0.088 | [-0.131, -0.042] | 20 | 63 | 0.000 | `voyage-4-nano` better |

The Difference is `f2llm-v2-0.6b`'s MRR minus `voyage-4-nano`'s.

By that rule `f2llm-v2-0.6b` would have stayed the default on every tier 1 Mac: `voyage-4-nano` did better on this
set, but indexing with it took more memory (3.2 against 2.8 GiB at its peak). That memory matters on a Mac with 8 GB
and much less on one with 12 GB or more, so from 0.1.6 the default depends on the Mac: `voyage-4-nano` with 12 GB or
more, `f2llm-v2-0.6b` below that. [Why tier 1's default changed in 0.1.6](#why-tier-1s-default-changed-in-016),
below, has what each model gains and costs, and why the line is at 12 GB.

### Why we made it

Two choices in hayfind needed a test on files and PDFs: which of tier 1's two models new setups get by default, and
whether joining the fast and exact results finds more. SciFact and Belebele can't settle either. They are short
passages of text, with no PDFs and no look-alikes. The evidence we had came from private files, and it disagreed:
our own 129 questions favoured `f2llm-v2-0.6b`, a contributor's 39 favoured `voyage-4-nano` (#5), and neither set
can be published or rerun.

So we looked for a public set first, in December 2026. None has Norwegian PDFs. The sets with PDFs we found are
non-commercial (FinanceBench), licensed document by document by their publishers (ViDoRe), or under licences we
couldn't confirm (M3DocVQA, UDA, JinaVDR), and DocVQA's pages are images behind a login. The Norwegian sets (NorQuAD,
and a retrieval set from Store norske leksikon under a non-commercial licence) are text, not PDFs. Norwegian laws and
public reports are free of copyright, but the government's site, which holds the reports, refused our script, and
Wikipedia makes its PDFs on request with no fixed version, so a rerun can get other bytes. And the look-alikes we
needed, such as a year of bills from one sender, are private by nature.

### What it gives

- **Look-alikes on purpose.** Eight families of twelve PDFs from one sender, which differ only in the month, an
  amount or one detail. That is the case people's own folders are full of, and real ones are private, so they can't
  go into a public set.
- **Every answer known in advance.** The script places each fact, so the right document, its page and the fact's
  exact value are known without anyone reading the documents. It also makes `grade` possible: a chat model's answer is
  marked right or wrong by a rule, not by a person.
- **The same set everywhere.** Nothing is downloaded, and every run checks the set byte for byte before it indexes
  it. A difference between two Macs comes from the Mac, not the data.
- **Free to share.** The text is hayfind's own, under its MIT licence, and names no person. There is no licence per
  document to track and nothing private in it.
- **Depth and language by design.** Facts sit at chosen depths in long PDFs, and the questions go Norwegian to
  Norwegian, English to English, and each way across.

### What it can't show

- **Real wording.** The documents come from templates, so a family's twelve PDFs, and the pages of a long PDF,
  repeat their wording far more than real ones do. A model may find made-up text easier or harder than real
  text, and nothing here says which.
- **Real PDFs.** Every PDF has a clean text layer in one font, with no columns, scans or tables holding the facts,
  so the set measures the models, not how well a PDF's text is read.
- **Real questions.** Each question was written knowing what it was after. Real questions are vaguer, half
  remembered, or about two documents at once.
- **Depth, by rank alone.** A search ranks documents, so a deep question can find its long PDF by its topic however
  deep the fact lies. Depth matters more to reading the document than to finding it.
- **Size.** 392 documents, not tens of thousands, so fewer near misses stand between a question and its answer.
- **Facts that recur.** Each question's fact is unique within its family, not across the set: about 245 fact
  values also appear in a document outside their family, 50 of them a question's fact. A search is scored by where
  it ranks the document the question was written for, so another document with the same value can push it down.
- **Native Norwegian.** No native speaker checked the Norwegian documents or questions.
- **The mix.** How many questions of each kind is our choice, so the line for all 300 weighs the kinds as we did;
  the rows by kind say more.
- **Your files.** This set is one more view, which anyone can rerun. It isn't the answer for every collection.

### Why we use it anyway

- **The choice was this set or no shared test.** A real set with look-alikes can't be published, and the public
  sets we found have no Norwegian PDFs. A made-up set anyone can rerun beats a private one nobody can check.
- **It compares two models on the same text.** Both read the same lines from the same PDFs, so a clean text layer
  takes the PDF reader out of the comparison rather than favouring either model. The made-up wording is the bigger
  unknown: it may suit one model more than the other, which is why the limits above sit beside the results.
- **The closest kind to real questions has its own row.** The 105 questions in other words were written without the
  document, with no digit and no word of the file's name or title, which comes nearest to how people ask.
- **The rule came before the runs.** *Tier 1's default*, above, was written before any model saw the set, and its
  interval says how large a difference the set could have missed. Where 0.1.6's choice differs from what the rule
  gave, *Tier 1's default* says so and why.
- **It isn't the last word.** The two private runs on real files disagreed; this set is the view anyone can check,
  and the form below takes runs from other Macs.

### How to run it

You need what *How to rerun*, below, lists for SciFact (hayfind's wheel, uv, Betterleaks, and `hayfind setup` run
once on the Mac, so the packages and the models are in its caches), and poppler's pdftotext, which hayfind reads
PDFs with. The run writes the set into its test home, indexes it there and downloads nothing.

```bash
python3 scripts/bench_files.py run --test-home ~/bench/th-files --tier small --label my-small \
  --out ~/bench/out-files --wheel ~/bench/hayfind-0.2.0-py3-none-any.whl
python3 scripts/bench_files.py combine --out ~/bench/my-files.json ~/bench/out-files*/result.json
python3 scripts/bench_files.py table ~/bench/my-files.json
```

`--tier small --embedder voyage-4-nano` or `--embedder f2llm-v2-0.6b` picks either of tier 1's models, `--tier
medium` measures tier 2's and `--tier large` tier 3's, with full searches too (it needs 48 GB). A run finds a
model only if it is in hayfind's cache already. Each run needs its own `--test-home` and `--out`. If hayfind
already runs on the Mac, add `--gpu-lock-dir ~/.hayfind/run --share-gpu-lock`, so the two never hold models at
the same time. Like SciFact's runs, it first waits for the Mac to be cool and idle and records the conditions it
ran under (*How to rerun*, below). On our Mac a tier 1 run then took 3 to 4 minutes; on a MacBook Air with 16 GB,
about 18 minutes. Before it indexes anything, the run checks that
the set came out byte for byte as published and that this Mac's pdftotext reads every answer in the PDFs as it
was written; it stops if hayfind's privacy rules hold back any of the set. `compare` takes two runs and says,
for each group of questions, which ranked the right documents better, as *Tier 1's default* does above. `combine`
puts finished runs of one Mac into one file. It refuses a run with fake models, a failed run, a run on another set
than the published one, any path, an email address, this Mac's host or account name (and any name given with
`--refuse`), a time of day, and any field that could hold a question's text. `table` reads that file too. `python3 scripts/bench_files.py
generate --out ~/bench/files-set` writes the set alone, with each question's answer in `key.json`, and `grade
~/bench/files-set answers.jsonl` counts how many of a chat model's answers keep their question's fact.
`python3 scripts/bench_files.py run --help` lists every option, and the script's docstring says what it measures
and what it refuses.

To add your runs to [All runs](#all-runs), drag the file `combine` wrote into a
[Files and PDFs report](https://github.com/RazorII/hayfind/issues/new?template=7-files-and-pdfs.yml), and say there
whether we may add it, with or without your GitHub username. If the file passes our check, we add it.

## Why tier 1's default changed in 0.1.6

Tier 1, for Macs with less than 24 GB, has two models, `f2llm-v2-0.6b` and `voyage-4-nano`. Until 0.1.6,
`f2llm-v2-0.6b` was the default on every tier 1 Mac. From 0.1.6, setup gives `voyage-4-nano` to a Mac with 12 GB or
more, and `f2llm-v2-0.6b` to a Mac with less. A Mac that already runs hayfind keeps its model.

Before 0.1.6 we measured both models on all three benchmarks, in clean runs on a MacBook Pro (Apple M5 Pro, 64 GB)
and a MacBook Air (Apple M1, 16 GB). Each run's *Test conditions* table is in [All runs](#all-runs). Every result
behind the choice:

| Measure | Mac | `f2llm-v2-0.6b` | `voyage-4-nano` |
|---|---|---|---|
| Files and PDFs, MRR, all 300 questions | MacBook Pro | 0.765 | 0.859 |
| Files and PDFs, MRR, the 225 with a PDF answer | MacBook Pro | 0.767 | 0.855 |
| Files and PDFs, MRR@10, all 300 questions | MacBook Pro | 0.763 | 0.857 |
| Files and PDFs, MRR, Norwegian questions about Norwegian documents (105) | MacBook Pro | 0.820 | 0.843 |
| Files and PDFs, MRR, the 14 questions about one sender's Norwegian bank statements | MacBook Pro | 0.782 | 0.077 |
| Belebele, MRR, mean of 16 language pairs | MacBook Pro | 0.893 | 0.928 |
| SciFact, nDCG@10 | MacBook Pro | 0.699 | 0.661 |
| SciFact, Recall@10 | MacBook Pro | 0.833 | 0.769 |
| Peak memory while indexing, Files and PDFs | MacBook Pro | 2.8 GiB | 3.2 GiB |
| Peak memory while indexing, SciFact | MacBook Pro | 3.2 GiB | 3.6 GiB |
| Peak memory while indexing, SciFact | MacBook Air | 3.1 GiB | 3.5 GiB |
| Memory pressure while indexing, SciFact | MacBook Air | normal, no swap | normal, no swap |
| Memory a first build waits for | any | 7.2 GiB | 7.8 GiB |
| Search server's peak memory, SciFact | MacBook Pro | 2.7 GiB | 2.2 GiB |
| Search server's peak memory, SciFact | MacBook Air | 2.6 GiB | 2.2 GiB |
| Index time (collect and embed), Files and PDFs | MacBook Pro | 2.1 min | 1.2 min |
| Index time (collect and embed), SciFact | MacBook Pro | 4.8 min | 2.5 min |
| Index time (collect and embed), SciFact | MacBook Air | 43.0 min | 17.7 min |
| First search (loads the model), SciFact | MacBook Air | 4.70 s | 6.69 s |
| Later searches (median), SciFact | MacBook Pro | 0.11 s | 0.11 s |
| Energy for the whole run, SciFact | MacBook Pro | 5.1 Wh | 2.5 Wh |
| Index and vectors on disk, per 10,000 SciFact documents | any | 103 MiB | 149 MiB |
| Model download | any | 1.2 GB | 0.7 GB |

All search times here are rounded up to steps of about 0.11 seconds.

`voyage-4-nano` had the higher MRR in every group of Files and PDFs questions and in every language pair of Belebele.
In Files and PDFs the difference was measurable on all questions, on PDF answers and on file answers, on questions in
other words, and on questions about English documents in either language. It also indexed in about half the time and
energy, and downloads less. `f2llm-v2-0.6b` did better on SciFact and on one family of look-alike bank statements,
and its vectors take half the space. The quality runs were on the MacBook Pro; `f2llm-v2-0.6b`'s Files and PDFs run
on the MacBook Air scored the same MRR there (0.765).

What `voyage-4-nano` costs is memory while it builds the index: 0.4 to 0.5 GiB more at its peak, in each pair we
measured. A Mac starts a first build only when the model's indexing peak plus 4 GiB is available: 7.8 GiB for
`voyage-4-nano`, 7.2 for `f2llm-v2-0.6b`. A Mac with 12 GB has room for the 7.8 GiB, so Macs with 12 GB or more get
`voyage-4-nano`. On a Mac with 8 GB, a first build with `f2llm-v2-0.6b` already waits until 7.2 of its 8 GiB are
available, so Macs with less than 12 GB keep `f2llm-v2-0.6b`, the model that needs less memory to build the index.
The smallest Mac we ran both models on is the MacBook Air with 16 GB, where indexing SciFact with either model kept
memory pressure normal and used no swap. We haven't measured a Mac with 12 GB, or one with 8 GB.

To use the other model, `hayfind profile set-tier small --embedder voyage-4-nano` or `--embedder f2llm-v2-0.6b`, then
`hayfind setup --models`. On a Mac with less than 12 GB, `voyage-4-nano` is still the one to try for text mostly not
in English.

## Why Osaurus gets Qwen 3.5 4B

From 0.1.7, `hayfind mcp connect osaurus` gives a new hayfind agent Qwen 3.5 4B (`mlx-community/Qwen3.5-4B-nvfp4`),
which Osaurus runs itself. It's small enough for a Mac with 16 GB, and it was already the model in our guide when
Osaurus still needed Ollama.

We compared it with Raptor 0.7 (`OsaurusAI/Raptor-0.7-4B-JANG_6M`), a model of about the same size. Both answered the
same 30 questions about the invented documents of our Files and PDFs benchmark, on a MacBook Air (M1, 16 GB) with
Osaurus 1.0.25 and thinking off. We read every answer ourselves.

| | Qwen 3.5 4B | Raptor 0.7 |
|---|---|---|
| Right answers | 24 of 30 | 18 of 30 |
| Median time per question | 24.7 s | 50.3 s |
| Download | 3.0 GB | 3.4 GB |

We also asked Qwen 3.5 4B nine questions on the same Mac, once in Osaurus and once in Ollama 0.40.19. It took 27.1 s per
question on average in Osaurus and 28.1 s in Ollama. That's about the same, so a new user doesn't need Ollama.

This was a first comparison to pick a model, with one run each. It isn't one of the benchmarks above, and its files
aren't in the repo. The larger model the guide names for Macs with 64 GB wasn't part of it.

## Fused with exact search

These numbers are measured, not shipped: hayfind's searches don't fuse. For each question, the search by meaning's top 50 (fast mode) and hayfind's exact search's top 50 are fused by reciprocal rank fusion with k 60 and equal weights: a document gets 1/(60 + its rank) from each list that holds it, and the sums order them. A document in neither top 50 counts 0. Fusion goes into a release only if a version finds more without pushing the best result down.

| Benchmark | Model | Measure | Fast | Exact | Fused |
|---|---|---|---|---|---|
| SciFact | `f2llm-v2-0.6b` | nDCG@10 | 0.699 | 0.620 | 0.706 |
| SciFact | `f2llm-v2-0.6b` | MRR@10 | 0.665 | 0.590 | 0.670 |
| SciFact | `voyage-4-nano` | nDCG@10 | 0.661 | 0.620 | 0.641 |
| SciFact | `voyage-4-nano` | MRR@10 | 0.635 | 0.590 | 0.610 |
| Belebele, mean of 16 pairs | `f2llm-v2-0.6b` | Recall@1 | 0.851 | 0.361 | 0.694 |
| Belebele, mean of 16 pairs | `f2llm-v2-0.6b` | Recall@5 | 0.944 | 0.461 | 0.873 |
| Belebele, mean of 16 pairs | `voyage-4-nano` | Recall@1 | 0.894 | 0.361 | 0.703 |
| Belebele, mean of 16 pairs | `voyage-4-nano` | Recall@5 | 0.971 | 0.461 | 0.887 |
| Question set, files and PDFs | `f2llm-v2-0.6b` | MRR@10 | 0.763 | 0.512 | 0.644 |
| Question set, files and PDFs | `voyage-4-nano` | MRR@10 | 0.857 | 0.512 | 0.642 |

In these runs the fused list scored below fast search on Belebele and on the question set for both models, and on SciFact for `voyage-4-nano`; on SciFact with `f2llm-v2-0.6b` it scored a little above (nDCG@10 0.706 against 0.699). Each pair of languages, each question set group and Recall@5 for the question set are in the runs' files and in [All runs](#all-runs). Exact search splits words at spaces and punctuation (*Languages*, above), so across languages its list is often empty and the fused list is the fast one.

## All runs

These tables list every run whose file is in [`benchmarks/`](benchmarks/), ours and those sent in reports, with a
chart above each. [`scripts/benchmark_results.py`](../scripts/benchmark_results.py) writes them from the files, and
a test fails when the two differ. Where Markdown has no Mermaid, a chart shows as its source, and the table below it
has the same numbers. Each file holds a run (for runner speed, a pair of runs) as its script wrote it, and says where
it came from. Before we add a file, we run the same version of its script's `combine` on the runs in it, and the file
must come out the same. A benchmark's version goes up when a change to its script measures or judges differently.
Each version gets a table of its own. Under it, each run that recorded the conditions it ran under has a *Test
conditions* table: the Mac and how it was set up, whether it started cool and idle, the chip's
temperature, the fans and the power. A run that wasn't clean keeps its scores, but SciFact's time cells say "not
clean" for it, and its *Test conditions* table says why. To add a run of yours, follow its benchmark's steps: *How to
rerun*, below, for SciFact, *Languages* for Belebele, *Files and PDFs* for files and PDFs, and
[docs/runner-speed.md](runner-speed.md) for runner speed.

<!-- Written by scripts/benchmark_results.py page from the files in docs/benchmarks/. Edit those, not this part. -->

### SciFact

nDCG@10 for each tier's models, from the runs below: the median where the same models ran more than once.

```mermaid
%%{init: {"xyChart": {"plotReservedSpacePercent": 40}}}%%
xychart-beta horizontal
    x-axis ["voyage-4-nano (tier 1)", "f2llm-v2-0.6b (tier 1)", "f2llm-v2-4b (tier 2)", "nemotron3-8b (tier 3)", "nemotron3-8b reranked (tier 3)"]
    y-axis "nDCG@10" 0 --> 1
    bar [0.661, 0.699, 0.779, 0.826, 0.835]
```

#### Version 2

Each row is one search mode of one run. Index time is the first build's collect and embed. Search times up to hayfind 0.1.7 are rounded up, as Across releases says. The fused rows fuse the fast and exact lists, as Fused with exact search says; hayfind's searches don't fuse.

| Date | Mac | macOS | hayfind | Models | Mode | nDCG@10 | Recall@10 | MRR@10 | Index time | First search (loads the model) | Later searches (median) | From |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [2026-12-17](benchmarks/scifact/2026-12-17-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.6rc0 | `voyage-4-nano` | fast | 0.661 | 0.769 | 0.635 | 17.7 min | 6.69 s | 0.22 s | ours |
| [2026-12-17](benchmarks/scifact/2026-12-17-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.6rc0 | `voyage-4-nano` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-17](benchmarks/scifact/2026-12-17-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.6rc0 | `voyage-4-nano` | fused | 0.641 | 0.757 | 0.610 | - | - | - | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.6rc0 | `f2llm-v2-0.6b` | fast | 0.699 | 0.833 | 0.665 | 4.8 min | 2.64 s | 0.11 s | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.6rc0 | `f2llm-v2-0.6b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.6rc0 | `f2llm-v2-0.6b` | fused | 0.706 | 0.841 | 0.670 | - | - | - | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.6rc0 | `voyage-4-nano` | fast | 0.661 | 0.769 | 0.635 | 2.5 min | 2.63 s | 0.11 s | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.6rc0 | `voyage-4-nano` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.6rc0 | `voyage-4-nano` | fused | 0.641 | 0.757 | 0.610 | - | - | - | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.6rc0 | `f2llm-v2-4b` | fast | 0.779 | 0.923 | 0.737 | 17.7 min | 5.48 s | 0.22 s | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.6rc0 | `f2llm-v2-4b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.6rc0 | `f2llm-v2-4b` | fused | 0.734 | 0.874 | 0.694 | - | - | - | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.6rc0 | `f2llm-v2-0.6b` | fast | 0.699 | 0.833 | 0.665 | 43.0 min | 4.70 s | 0.22 s | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.6rc0 | `f2llm-v2-0.6b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-18](benchmarks/scifact/2026-12-18-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.6rc0 | `f2llm-v2-0.6b` | fused | 0.705 | 0.841 | 0.670 | - | - | - | ours |
| [2026-12-28](benchmarks/scifact/2026-12-28-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.7 | `voyage-4-nano` | fast | 0.661 | 0.769 | 0.635 | 17.8 min | 6.56 s | 0.22 s | ours |
| [2026-12-28](benchmarks/scifact/2026-12-28-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.7 | `voyage-4-nano` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-28](benchmarks/scifact/2026-12-28-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.7 | `voyage-4-nano` | fused | 0.641 | 0.757 | 0.610 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `f2llm-v2-0.6b` | fast | 0.699 | 0.833 | 0.665 | 4.9 min | 2.75 s | 0.11 s | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `f2llm-v2-0.6b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `f2llm-v2-0.6b` | fused | 0.706 | 0.841 | 0.670 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `voyage-4-nano` | fast | 0.661 | 0.769 | 0.635 | 2.5 min | 2.64 s | 0.11 s | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `voyage-4-nano` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `voyage-4-nano` | fused | 0.641 | 0.757 | 0.610 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `f2llm-v2-4b` | fast | 0.779 | 0.923 | 0.737 | 17.7 min | 4.29 s | 0.22 s | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `f2llm-v2-4b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `f2llm-v2-4b` | fused | 0.734 | 0.874 | 0.694 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `nemotron3-8b` and `nemotron35-rerank-8b` | full | 0.835 | 0.944 | 0.802 | 26.6 min | 16.70 s | 6.36 s | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `nemotron3-8b` | fast | 0.826 | 0.940 | 0.793 | 26.6 min | 7.33 s | 0.22 s | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `nemotron3-8b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.1.7 | `nemotron3-8b` | fused | 0.750 | 0.897 | 0.711 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.7 | `f2llm-v2-0.6b` | fast | 0.699 | 0.833 | 0.665 | 41.5 min | 6.27 s | 0.22 s | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.7 | `f2llm-v2-0.6b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2026-12-29](benchmarks/scifact/2026-12-29-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 0.1.7 | `f2llm-v2-0.6b` | fused | 0.705 | 0.841 | 0.670 | - | - | - | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `f2llm-v2-0.6b` | fast | 0.699 | 0.833 | 0.665 | 5.0 min | 2.72 s | 0.12 s | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `f2llm-v2-0.6b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `f2llm-v2-0.6b` | fused | 0.706 | 0.841 | 0.670 | - | - | - | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `voyage-4-nano` | fast | 0.661 | 0.769 | 0.635 | 2.6 min | 2.66 s | 0.12 s | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `voyage-4-nano` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `voyage-4-nano` | fused | 0.641 | 0.757 | 0.610 | - | - | - | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `f2llm-v2-4b` | fast | 0.779 | 0.923 | 0.737 | 17.8 min | 3.63 s | 0.16 s | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `f2llm-v2-4b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `f2llm-v2-4b` | fused | 0.734 | 0.874 | 0.694 | - | - | - | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `nemotron3-8b` and `nemotron35-rerank-8b` | full | 0.835 | 0.944 | 0.802 | 26.7 min | 17.52 s | 6.28 s | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `nemotron3-8b` | fast | 0.826 | 0.940 | 0.793 | 26.7 min | 7.33 s | 0.19 s | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `nemotron3-8b` | exact | 0.620 | 0.727 | 0.590 | - | - | - | ours |
| [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.3 | 0.2.0 | `nemotron3-8b` | fused | 0.750 | 0.897 | 0.711 | - | - | - | ours |

Test conditions of the run of [2026-12-17](benchmarks/scifact/2026-12-17-macbookair10-1-1.json) on Apple M1, 16 GB, MacBookAir10,1 with `voyage-4-nano`:

| Condition | |
|---|---|
| The Mac | MacBook Air, Apple M1, 8 CPU cores (4 Efficiency, 4 Performance), 7 GPU cores, 16 GB, macOS 27.3 (26C62) |
| Setup | on mains power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 8789 s |
| Chip temperature | 72.5 °C on average, 83.7 at most |
| Fans | not recorded |
| System power | 11.5 W on average, 17.2 at most; 0.799 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 1.4 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-1.json) on Apple M5 Pro, 64 GB, Mac17,8 with `f2llm-v2-0.6b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 363 s |
| Chip temperature | 54.7 °C on average, 70.4 at most |
| Fans | 2518 rpm on average, 4706 at most |
| System power | 37.9 W on average, 70.5 at most; 0.979 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 1.23 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-2.json) on Apple M5 Pro, 64 GB, Mac17,8 with `voyage-4-nano`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 363 s |
| Chip temperature | 53.1 °C on average, 67.9 at most |
| Fans | 1742 rpm on average, 2717 at most |
| System power | 26.4 W on average, 64.5 at most; 0.483 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 1.39 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-18](benchmarks/scifact/2026-12-18-mac17-8-3.json) on Apple M5 Pro, 64 GB, Mac17,8 with `f2llm-v2-4b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 727 s |
| Chip temperature | 56.8 °C on average, 67.7 at most |
| Fans | 4818 rpm on average, 5793 at most |
| System power | 68.4 W on average, 88.3 at most; 4.74 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 0.88 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-18](benchmarks/scifact/2026-12-18-macbookair10-1-1.json) on Apple M1, 16 GB, MacBookAir10,1 with `f2llm-v2-0.6b`:

| Condition | |
|---|---|
| The Mac | MacBook Air, Apple M1, 8 CPU cores (4 Efficiency, 4 Performance), 7 GPU cores, 16 GB, macOS 27.3 (26C62) |
| Setup | on mains power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 549 s |
| Chip temperature | 76.8 °C on average, 89.3 at most |
| Fans | not recorded |
| System power | 10.8 W on average, 17.7 at most; 1.62 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 1.25 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-28](benchmarks/scifact/2026-12-28-macbookair10-1-1.json) on Apple M1, 16 GB, MacBookAir10,1 with `voyage-4-nano`:

| Condition | |
|---|---|
| The Mac | MacBook Air, Apple M1, 8 CPU cores (4 Efficiency, 4 Performance), 7 GPU cores, 16 GB, macOS 27.3 (26C62) |
| Setup | on mains power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 729 s |
| Chip temperature | 69.6 °C on average, 80.7 at most |
| Fans | not recorded |
| System power | 11.3 W on average, 17.4 at most; 0.8 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 3.61 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-1.json) on Apple M5 Pro, 64 GB, Mac17,8 with `f2llm-v2-0.6b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 182 s |
| Chip temperature | 55.5 °C on average, 69.1 at most |
| Fans | 1527 rpm on average, 2583 at most |
| System power | 37.5 W on average, 66.2 at most; 0.979 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 3.26 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-2.json) on Apple M5 Pro, 64 GB, Mac17,8 with `voyage-4-nano`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 1451 s |
| Chip temperature | 50.1 °C on average, 65.5 at most |
| Fans | 1067 rpm on average, 1534 at most |
| System power | 26.3 W on average, 64.5 at most; 0.483 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 3.66 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-3.json) on Apple M5 Pro, 64 GB, Mac17,8 with `f2llm-v2-4b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 545 s |
| Chip temperature | 59.8 °C on average, 71.2 at most |
| Fans | 3036 rpm on average, 3820 at most |
| System power | 67.5 W on average, 93 at most; 4.68 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 11.44 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-29](benchmarks/scifact/2026-12-29-mac17-8-4.json) on Apple M5 Pro, 64 GB, Mac17,8 with `nemotron3-8b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 363 s |
| Chip temperature | 61.8 °C on average, 70.4 at most |
| Fans | 3978 rpm on average, 4602 at most |
| System power | 84.1 W on average, 106.3 at most; 17.7 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 39.01 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-29](benchmarks/scifact/2026-12-29-macbookair10-1-1.json) on Apple M1, 16 GB, MacBookAir10,1 with `f2llm-v2-0.6b`:

| Condition | |
|---|---|
| The Mac | MacBook Air, Apple M1, 8 CPU cores (4 Efficiency, 4 Performance), 7 GPU cores, 16 GB, macOS 27.3 (26C62) |
| Setup | on mains power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 1642 s |
| Chip temperature | 77.1 °C on average, 88.5 at most |
| Fans | not recorded |
| System power | 11.9 W on average, 18.3 at most; 1.77 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 3.22 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-1.json) on Apple M5 Pro, 64 GB, Mac17,8 with `f2llm-v2-0.6b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 364 s |
| Chip temperature | 56.3 °C on average, 74 at most |
| Fans | 1507 rpm on average, 2563 at most |
| System power | 40.3 W on average, 71.4 at most; 1.05 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 3.26 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-2.json) on Apple M5 Pro, 64 GB, Mac17,8 with `voyage-4-nano`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 6908 s |
| Chip temperature | 52.5 °C on average, 68.8 at most |
| Fans | 1083 rpm on average, 1547 at most |
| System power | 29 W on average, 66.5 at most; 0.532 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 3.66 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-3.json) on Apple M5 Pro, 64 GB, Mac17,8 with `f2llm-v2-4b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 548 s |
| Chip temperature | 60.2 °C on average, 69.8 at most |
| Fans | 3113 rpm on average, 3859 at most |
| System power | 70.7 W on average, 88.6 at most; 4.8 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 11.45 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2027-01-01](benchmarks/scifact/2027-01-01-mac17-8-4.json) on Apple M5 Pro, 64 GB, Mac17,8 with `nemotron3-8b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 365 s |
| Chip temperature | 62.8 °C on average, 73.5 at most |
| Fans | 3916 rpm on average, 4653 at most |
| System power | 87.1 W on average, 105.8 at most; 18.2 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 39 GiB (memory footprint, as Activity Monitor counts it) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

#### Version 1

Each row is one search mode of one run. Index time is the first build's collect and embed. Search times up to hayfind 0.1.7 are rounded up, as Across releases says.

hayfind 0.0.0 is the pre-release of 0.1.0 that our runs of November installed, as [The runs](#the-runs) says.

| Date | Mac | macOS | hayfind | Models | Mode | nDCG@10 | Recall@10 | Index time | First search (loads the model) | Later searches (median) | From |
|---|---|---|---|---|---|---|---|---|---|---|---|
| [2026-11-25](benchmarks/scifact/2026-11-25-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 0.0.0 | `nemotron3-8b` and `nemotron35-rerank-8b` | full | 0.835 | 0.944 | 29.5 min | 22.93 s | 7.92 s | ours |
| [2026-11-25](benchmarks/scifact/2026-11-25-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 0.0.0 | `nemotron3-8b` | fast | 0.826 | 0.940 | 29.5 min | 7.42 s | 0.22 s | ours |
| [2026-11-25](benchmarks/scifact/2026-11-25-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 0.0.0 | `f2llm-v2-0.6b` | fast | 0.699 | 0.833 | 5.0 min | 2.69 s | 0.11 s | ours |
| [2026-11-26](benchmarks/scifact/2026-11-26-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 26.6 | 0.0.0 | `f2llm-v2-0.6b` | fast | 0.699 | 0.833 | 50.5 min | 7.44 s | 0.22 s | ours |

### Belebele

What the languages cost each model: the bar is its mean drop in MRR from English over English across the other 15 pairs, and the line its largest drop.

```mermaid
%%{init: {"xyChart": {"plotReservedSpacePercent": 40}}}%%
xychart-beta horizontal
    x-axis ["f2llm-v2-0.6b (tier 1)", "voyage-4-nano (tier 1)", "f2llm-v2-4b (tier 2)", "nemotron3-8b (tier 3)", "nemotron3-8b reranked (tier 3)"]
    y-axis "Drop in MRR" 0 --> 0.15
    bar [0.053, 0.029, 0.028, 0.013, 0.006]
    line [0.118, 0.059, 0.051, 0.039, 0.020]
```

#### Version 2

Each row is one model, or a model and its reranker, on one pair of languages: the questions in the first, the passages in the second. The fused columns are measured, not shipped (Fused with exact search).

| Date | Mac | hayfind | Models | Questions, passages | MRR | Recall@1 | Recall@5 | Fused MRR | Fused Recall@1 | Fused Recall@5 | From |
|---|---|---|---|---|---|---|---|---|---|---|---|
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | English, English | 0.943 | 0.916 | 0.978 | 0.934 | 0.907 | 0.966 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | Spanish, Spanish | 0.907 | 0.871 | 0.954 | 0.900 | 0.866 | 0.936 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | Thai, Thai | 0.882 | 0.831 | 0.947 | 0.817 | 0.757 | 0.878 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | Hungarian, Hungarian | 0.860 | 0.811 | 0.922 | 0.807 | 0.758 | 0.854 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | German, German | 0.895 | 0.854 | 0.937 | 0.870 | 0.829 | 0.909 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | Norwegian Bokmal, Norwegian Bokmal | 0.876 | 0.831 | 0.931 | 0.828 | 0.782 | 0.868 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | English, Spanish | 0.914 | 0.876 | 0.954 | 0.833 | 0.746 | 0.948 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | Spanish, English | 0.912 | 0.876 | 0.958 | 0.693 | 0.580 | 0.827 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | English, Thai | 0.914 | 0.873 | 0.962 | 0.765 | 0.631 | 0.946 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | Thai, English | 0.865 | 0.816 | 0.922 | 0.869 | 0.821 | 0.926 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | English, Hungarian | 0.886 | 0.840 | 0.944 | 0.600 | 0.467 | 0.779 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | Hungarian, English | 0.825 | 0.769 | 0.886 | 0.814 | 0.756 | 0.881 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | English, German | 0.914 | 0.873 | 0.963 | 0.643 | 0.503 | 0.829 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | German, English | 0.910 | 0.873 | 0.954 | 0.709 | 0.621 | 0.819 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | English, Norwegian Bokmal | 0.903 | 0.861 | 0.954 | 0.583 | 0.446 | 0.768 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `f2llm-v2-0.6b` | Norwegian Bokmal, English | 0.882 | 0.840 | 0.932 | 0.721 | 0.629 | 0.841 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | English, English | 0.956 | 0.932 | 0.986 | 0.939 | 0.913 | 0.969 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | Spanish, Spanish | 0.940 | 0.912 | 0.974 | 0.905 | 0.872 | 0.939 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | Thai, Thai | 0.918 | 0.880 | 0.968 | 0.828 | 0.774 | 0.880 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | Hungarian, Hungarian | 0.914 | 0.877 | 0.959 | 0.818 | 0.774 | 0.850 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | German, German | 0.945 | 0.917 | 0.977 | 0.880 | 0.847 | 0.908 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | Norwegian Bokmal, Norwegian Bokmal | 0.922 | 0.889 | 0.967 | 0.836 | 0.792 | 0.872 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | English, Spanish | 0.945 | 0.917 | 0.982 | 0.851 | 0.762 | 0.968 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | Spanish, English | 0.928 | 0.894 | 0.969 | 0.669 | 0.529 | 0.836 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | English, Thai | 0.935 | 0.900 | 0.979 | 0.721 | 0.547 | 0.966 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | Thai, English | 0.903 | 0.859 | 0.961 | 0.904 | 0.861 | 0.961 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | English, Hungarian | 0.930 | 0.892 | 0.971 | 0.622 | 0.488 | 0.788 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | Hungarian, English | 0.897 | 0.853 | 0.952 | 0.879 | 0.829 | 0.944 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | English, German | 0.948 | 0.918 | 0.987 | 0.673 | 0.533 | 0.859 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | German, English | 0.927 | 0.893 | 0.970 | 0.724 | 0.642 | 0.833 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | English, Norwegian Bokmal | 0.936 | 0.901 | 0.979 | 0.575 | 0.430 | 0.768 | ours |
| [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | `voyage-4-nano` | Norwegian Bokmal, English | 0.910 | 0.872 | 0.957 | 0.742 | 0.646 | 0.853 | ours |

Test conditions of the run of [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-1.json) on Apple M5 Pro, 64 GB, Mac17,8 with `f2llm-v2-0.6b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 182 s |
| Chip temperature | 53.1 °C on average, 68.9 at most |
| Fans | 1509 rpm on average, 1829 at most |
| System power | 51.3 W on average, 62 at most |
| hayfind's peak memory | 1.2 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-18](benchmarks/belebele/2026-12-18-mac17-8-2.json) on Apple M5 Pro, 64 GB, Mac17,8 with `voyage-4-nano`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 728 s |
| Chip temperature | 46.9 °C on average, 58.7 at most |
| Fans | 1461 rpm on average, 1463 at most |
| System power | 44.9 W on average, 58.6 at most |
| hayfind's peak memory | 1.39 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

#### Version 1

Each row is one model, or a model and its reranker, on one pair of languages: the questions in the first, the passages in the second.

| Date | Mac | hayfind | Models | Questions, passages | MRR | Recall@1 | Recall@5 | From |
|---|---|---|---|---|---|---|---|---|
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | English, English | 0.978 | 0.966 | 0.992 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | English, English | 0.986 | 0.979 | 0.993 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | Spanish, Spanish | 0.968 | 0.949 | 0.991 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | Spanish, Spanish | 0.982 | 0.972 | 0.993 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | Thai, Thai | 0.954 | 0.931 | 0.984 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | Thai, Thai | 0.967 | 0.950 | 0.989 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | Hungarian, Hungarian | 0.965 | 0.947 | 0.988 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | Hungarian, Hungarian | 0.982 | 0.972 | 0.994 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | German, German | 0.974 | 0.959 | 0.991 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | German, German | 0.986 | 0.979 | 0.994 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | Norwegian Bokmal, Norwegian Bokmal | 0.972 | 0.958 | 0.991 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | Norwegian Bokmal, Norwegian Bokmal | 0.984 | 0.977 | 0.991 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | English, Spanish | 0.970 | 0.952 | 0.991 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | English, Spanish | 0.984 | 0.977 | 0.992 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | Spanish, English | 0.971 | 0.957 | 0.990 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | Spanish, English | 0.981 | 0.971 | 0.993 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | English, Thai | 0.965 | 0.944 | 0.989 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | English, Thai | 0.980 | 0.969 | 0.993 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | Thai, English | 0.939 | 0.911 | 0.978 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | Thai, English | 0.966 | 0.951 | 0.987 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | English, Hungarian | 0.967 | 0.947 | 0.990 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | English, Hungarian | 0.982 | 0.972 | 0.994 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | Hungarian, English | 0.957 | 0.930 | 0.988 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | Hungarian, English | 0.978 | 0.964 | 0.993 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | English, German | 0.974 | 0.961 | 0.990 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | English, German | 0.984 | 0.977 | 0.993 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | German, English | 0.967 | 0.947 | 0.992 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | German, English | 0.984 | 0.974 | 0.994 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | English, Norwegian Bokmal | 0.972 | 0.954 | 0.993 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | English, Norwegian Bokmal | 0.985 | 0.976 | 0.996 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` | Norwegian Bokmal, English | 0.963 | 0.946 | 0.982 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `nemotron3-8b` and `nemotron35-rerank-8b` | Norwegian Bokmal, English | 0.974 | 0.961 | 0.991 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | English, English | 0.954 | 0.929 | 0.983 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | Spanish, Spanish | 0.927 | 0.896 | 0.963 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | Thai, Thai | 0.912 | 0.870 | 0.968 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | Hungarian, Hungarian | 0.908 | 0.863 | 0.959 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | German, German | 0.918 | 0.884 | 0.959 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | Norwegian Bokmal, Norwegian Bokmal | 0.914 | 0.878 | 0.967 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | English, Spanish | 0.941 | 0.910 | 0.976 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | Spanish, English | 0.937 | 0.908 | 0.976 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | English, Thai | 0.939 | 0.903 | 0.980 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | Thai, English | 0.903 | 0.861 | 0.950 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | English, Hungarian | 0.940 | 0.909 | 0.976 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | Hungarian, English | 0.918 | 0.878 | 0.966 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | English, German | 0.933 | 0.902 | 0.968 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | German, English | 0.941 | 0.916 | 0.972 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | English, Norwegian Bokmal | 0.934 | 0.897 | 0.979 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-4b` | Norwegian Bokmal, English | 0.921 | 0.886 | 0.971 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | English, English | 0.943 | 0.916 | 0.978 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | Spanish, Spanish | 0.907 | 0.871 | 0.954 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | Thai, Thai | 0.882 | 0.831 | 0.947 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | Hungarian, Hungarian | 0.860 | 0.811 | 0.922 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | German, German | 0.895 | 0.854 | 0.937 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | Norwegian Bokmal, Norwegian Bokmal | 0.876 | 0.831 | 0.931 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | English, Spanish | 0.914 | 0.876 | 0.954 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | Spanish, English | 0.912 | 0.876 | 0.958 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | English, Thai | 0.914 | 0.873 | 0.962 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | Thai, English | 0.865 | 0.816 | 0.922 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | English, Hungarian | 0.886 | 0.840 | 0.944 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | Hungarian, English | 0.825 | 0.769 | 0.886 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | English, German | 0.914 | 0.873 | 0.963 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | German, English | 0.910 | 0.873 | 0.954 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | English, Norwegian Bokmal | 0.903 | 0.861 | 0.954 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-3.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `f2llm-v2-0.6b` | Norwegian Bokmal, English | 0.882 | 0.840 | 0.932 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | English, English | 0.956 | 0.932 | 0.986 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | Spanish, Spanish | 0.940 | 0.912 | 0.974 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | Thai, Thai | 0.918 | 0.880 | 0.968 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | Hungarian, Hungarian | 0.914 | 0.877 | 0.959 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | German, German | 0.945 | 0.917 | 0.977 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | Norwegian Bokmal, Norwegian Bokmal | 0.922 | 0.889 | 0.967 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | English, Spanish | 0.945 | 0.917 | 0.982 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | Spanish, English | 0.928 | 0.894 | 0.969 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | English, Thai | 0.935 | 0.900 | 0.979 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | Thai, English | 0.903 | 0.859 | 0.961 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | English, Hungarian | 0.930 | 0.892 | 0.971 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | Hungarian, English | 0.897 | 0.853 | 0.952 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | English, German | 0.948 | 0.918 | 0.987 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | German, English | 0.927 | 0.893 | 0.970 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | English, Norwegian Bokmal | 0.936 | 0.901 | 0.979 | ours |
| [2026-12-05](benchmarks/belebele/2026-12-05-mac17-8-4.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.3 | `voyage-4-nano` | Norwegian Bokmal, English | 0.910 | 0.872 | 0.957 | ours |

### Files and PDFs

Each row is one search mode of one run, or its fused list: its fast and exact results joined, as
[Files and PDFs](#files-and-pdfs) says.

MRR for each tier's models, from the runs below: the median where the same models ran more than once.

```mermaid
%%{init: {"xyChart": {"plotReservedSpacePercent": 40}}}%%
xychart-beta horizontal
    x-axis ["f2llm-v2-0.6b (tier 1)", "voyage-4-nano (tier 1)"]
    y-axis "MRR" 0 --> 1
    bar [0.765, 0.859]
```

| Date | Mac | hayfind | pdftotext | Models | Mode | MRR | MRR@10 | Recall@1 | Recall@5 | Recall@10 | From |
|---|---|---|---|---|---|---|---|---|---|---|---|
| [2026-12-17](benchmarks/files/2026-12-17-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 0.1.6rc0 | 26.10.0 | `f2llm-v2-0.6b` | fast | 0.765 | 0.763 | 0.640 | 0.930 | 0.977 | ours |
| [2026-12-17](benchmarks/files/2026-12-17-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 0.1.6rc0 | 26.10.0 | `f2llm-v2-0.6b` | exact | 0.518 | 0.512 | 0.453 | 0.603 | 0.643 | ours |
| [2026-12-17](benchmarks/files/2026-12-17-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 0.1.6rc0 | 26.10.0 | `f2llm-v2-0.6b` | fused | 0.655 | 0.644 | 0.560 | 0.747 | 0.837 | ours |
| [2026-12-18](benchmarks/files/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | 26.12.0 | `f2llm-v2-0.6b` | fast | 0.765 | 0.763 | 0.640 | 0.930 | 0.977 | ours |
| [2026-12-18](benchmarks/files/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | 26.12.0 | `f2llm-v2-0.6b` | exact | 0.518 | 0.512 | 0.453 | 0.603 | 0.643 | ours |
| [2026-12-18](benchmarks/files/2026-12-18-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | 26.12.0 | `f2llm-v2-0.6b` | fused | 0.655 | 0.644 | 0.560 | 0.747 | 0.837 | ours |
| [2026-12-18](benchmarks/files/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | 26.12.0 | `voyage-4-nano` | fast | 0.859 | 0.857 | 0.793 | 0.940 | 0.957 | ours |
| [2026-12-18](benchmarks/files/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | 26.12.0 | `voyage-4-nano` | exact | 0.518 | 0.512 | 0.453 | 0.603 | 0.643 | ours |
| [2026-12-18](benchmarks/files/2026-12-18-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 0.1.6rc0 | 26.12.0 | `voyage-4-nano` | fused | 0.653 | 0.642 | 0.567 | 0.727 | 0.830 | ours |

Test conditions of the run of [2026-12-17](benchmarks/files/2026-12-17-macbookair10-1-1.json) on Apple M1, 16 GB, MacBookAir10,1 with `f2llm-v2-0.6b`:

| Condition | |
|---|---|
| The Mac | MacBook Air, Apple M1, 8 CPU cores (4 Efficiency, 4 Performance), 7 GPU cores, 16 GB, macOS 27.3 (26C62) |
| Setup | on mains power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 8044 s |
| Chip temperature | 75.4 °C on average, 85 at most |
| Fans | not recorded |
| System power | 12.7 W on average, 19.4 at most; 9.23 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 1.68 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-18](benchmarks/files/2026-12-18-mac17-8-1.json) on Apple M5 Pro, 64 GB, Mac17,8 with `f2llm-v2-0.6b`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 726 s |
| Chip temperature | 54.2 °C on average, 67 at most |
| Fans | 1618 rpm on average, 1958 at most |
| System power | 38 W on average, 66.3 at most; 5.42 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 1.21 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

Test conditions of the run of [2026-12-18](benchmarks/files/2026-12-18-mac17-8-2.json) on Apple M5 Pro, 64 GB, Mac17,8 with `voyage-4-nano`:

| Condition | |
|---|---|
| The Mac | MacBook Pro, Apple M5 Pro, 18 CPU cores (12 Performance, 6 Super), 20 GPU cores, 64 GB, macOS 27.3 (26C62) |
| Setup | on mains power, Energy Mode high power, lid open, nice 0, scheduling priority 31 |
| Started cool and idle | yes, after waiting 1272 s |
| Chip temperature | 51 °C on average, 64.3 at most |
| Fans | 1460 rpm on average, 1464 at most |
| System power | 27.4 W on average, 64.7 at most; 2.85 Wh per 1,000 documents indexed and searched |
| hayfind's peak memory | 1.78 GiB resident (RSS, which also counts the files it mapped) |
| Sensors | the Mac's own sensors, read through IOKit and the SMC, without root |

### Runner speed

Each row is one pair. Prefill and Decode are its Overall rows: Osaurus's rate over Ollama's, then the verdict, as
[docs/runner-speed.md](runner-speed.md#reading-the-table) says.

Osaurus's rate over Ollama's for each pair below, from its Overall rows. The line is 1, the same speed: a bar past it means Osaurus was faster. A measure that wasn't comparable has no bar.

```mermaid
%%{init: {"xyChart": {"plotReservedSpacePercent": 40}}}%%
xychart-beta horizontal
    x-axis ["27B DFlash 2 prefill (Osaurus 1.0.17 on M5 Pro 64 GB)", "27B DFlash 2 decode (Osaurus 1.0.17 on M5 Pro 64 GB)", "4B prefill (Osaurus 1.0.17 on M5 Pro 64 GB)", "4B decode (Osaurus 1.0.17 on M5 Pro 64 GB)", "4B prefill (Osaurus 1.0.21 on M5 Pro 64 GB)", "4B decode (Osaurus 1.0.21 on M5 Pro 64 GB)", "4B prefill (Osaurus 1.0.25 on M1 16 GB)", "4B decode (Osaurus 1.0.25 on M1 16 GB)"]
    y-axis "Osaurus over Ollama" 0 --> 1.5
    bar [0.931, 0.872, 0.834, 1.220, 0.789, 1.282, 0.918, 1.185]
    line [1.000, 1.000, 1.000, 1.000, 1.000, 1.000, 1.000, 1.000]
```

| Date | Mac | macOS | Pair | Ollama | Osaurus | Checks held | Prefill | Decode | From |
|---|---|---|---|---|---|---|---|---|---|
| [2026-12-05](benchmarks/runner-speed/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 27B DFlash 2 | 0.40.21 | 1.0.17 | 13 of 13 | 0.93, about as fast | 0.87, slower | ours |
| [2026-12-05](benchmarks/runner-speed/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 4B | 0.40.21 | 1.0.17 | 13 of 13 | 0.83, slower | 1.22, faster | ours |
| [2026-12-13](benchmarks/runner-speed/2026-12-13-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 4B | 0.40.22 | 1.0.21 | 13 of 13 | 0.79, slower | 1.28, faster | ours |
| [2026-12-26](benchmarks/runner-speed/2026-12-26-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 27.3 | 4B | 0.40.19 | 1.0.25 | 13 of 13 | 0.92, about as fast | 1.19, faster | ours |

<!-- End of the part scripts/benchmark_results.py page writes. -->

## How to rerun

You need hayfind's wheel, uv, Betterleaks and a few GB free on the APFS volume that holds your home folder, where the
test home goes too (the tier-3 run reads about 33 GB of model files, which the clones don't copy). The runs on this
page looked for secrets with gitleaks, which works in Betterleaks' place; a new run's `result.json` says which of the
two it used (`tools.scanner`), and `collect`'s time compares only between runs with the same one.

```bash
python3 scripts/bench_scifact.py fetch --data ~/bench/scifact
python3 scripts/bench_scifact.py run --data ~/bench/scifact --test-home ~/bench/th-t1 \
  --tier small --label my-t1 --out ~/bench/out-t1 --wheel ~/bench/hayfind-0.2.0-py3-none-any.whl
python3 scripts/bench_scifact.py combine --data ~/bench/scifact --out ~/bench/my-runs.json ~/bench/out-*/result.json
python3 scripts/bench_scifact.py table ~/bench/my-runs.json
```

Run `hayfind setup --venv` once on the Mac first, so the packages and the models are in its caches (the run copies them
in as clones and downloads nothing). Setup fetches only the models of the tier it picks for the Mac's memory, so a
`--tier small` run on a Mac with 24 GB or more finds its model only if it is already in the cache. If hayfind
already runs on the Mac, let the run share its GPU lock, so the two never hold models at the same time: add
`--gpu-lock-dir ~/.hayfind/run --share-gpu-lock`. `--tier small` measures `f2llm-v2-0.6b` on any Mac, `--tier small --embedder voyage-4-nano` measures `voyage-4-nano`, `--tier medium` tier 2's model, and `--tier large` tier 3's with its reranker (it needs 48 GB). Every run also searches in exact mode and scores the fast and exact lists fused. `--builds 3` builds the index three
times back to back. `score` recomputes the quality from a run's `answers-*.jsonl`. `combine` puts finished runs into
one file, with each run's start and end kept as their dates. It refuses a run with fake models, a failed or dry run,
any path, an email address, this Mac's host or account name (and any name given with `--refuse`), a time of day, and any
query's text (given `--data`, anywhere in a run). `table` reads that file too.
`python3 scripts/bench_scifact.py run --help` lists every option, and the script's docstring says what it measures
and what it refuses.

Each run also records the conditions it ran under, with
[`scripts/bench_conditions.py`](../scripts/bench_conditions.py). After the install it waits, up to 90 minutes
(`--gate` sets it in seconds), until the Mac has been cool and idle for 3 minutes, then samples the Mac every 2
seconds while the run indexes and searches. The result file records the rules the run was held to. On our MacBook
Pro, the start rule read "die <= 45 °C, fans idle (<= 1500 rpm), thermal pressure nominal, CPU <= 8 % in at least
95 % of samples, 1- and 5-minute load under the CPU core count / 4.5 (never under 2.5; 4 here), no Spotlight
indexing, Photos analysis, Apple Intelligence model work, App suggestions learning or Apple analytics reporting (each
under 10 % of a core), for the whole window", and the rule while it ran read "a sample is busy when other processes
together use more than 8 % of the Mac's CPU (1.44 of 18 cores); not clean above 10 % busy samples". If the Mac isn't
cool and idle in time, the run goes ahead and isn't clean. Nor is a run on battery or in Low Power Mode, at a low
scheduling priority, or beside another logged-in account. A run that isn't clean keeps its scores, but its times
aren't published, and its *Test conditions* table says why. To add the chip's temperature, the fans and the power,
install [macmon](https://github.com/vladkens/macmon) and add `--sensors "python3 scripts/bench_conditions.py
macmon"`. `--no-conditions` records nothing, for a trial run.

To add your runs to [All runs](#all-runs), drag the file `combine` wrote into a
[SciFact report](https://github.com/RazorII/hayfind/issues/new?template=5-scifact.yml). If you say yes on the form
and the file passes our check, we add it, with your GitHub username if you ask for it.

Another script, [`scripts/bench_runner_speed.py`](../scripts/bench_runner_speed.py), times how fast Ollama and
Osaurus run the same model: [docs/runner-speed.md](runner-speed.md) says how to run it and report the result.
