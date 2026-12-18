# Benchmarks

How fast hayfind installs, indexes and answers on two Macs, and how well it finds the right documents, measured
on one public retrieval benchmark, SciFact. Every number in the SciFact tables comes from
[`scripts/bench_scifact.py`](../scripts/bench_scifact.py) (the MacBook Air's cold install was measured just before
its run and handed to the script), and our runs' raw results are in [`benchmarks/scifact/`](benchmarks/scifact/),
a file per run. The script reruns on any Mac hayfind runs on (*How to rerun*, below). [All runs](#all-runs) lists
and charts every run of each benchmark, ours and those sent in reports. [Languages](#languages) measures the models
in six languages on a second benchmark, Belebele. [Files and PDFs](#files-and-pdfs) measures them on a third: files
and PDFs in Norwegian and English that a script of ours makes, the set tier 1's default models were chosen on.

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
`pro-t1` and 100 ms in `pro-full` (7.80 s with the reranker); the rest is the command line's own process.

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
the texts go shortest first, so its last slices are slower on any Mac.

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
python3 scripts/bench_belebele.py fetch --data ~/bench/belebele            # about 8 MB, checked by hash
python3 scripts/bench_belebele.py run --data ~/bench/belebele --test-home ~/bench/th-belebele \
  --tier small --label my-small --out ~/bench/out-belebele \
  --hayfind-src ~/.hayfind/code --venv-python ~/.hayfind/venv/bin/python \
  --gpu-lock-dir ~/.hayfind/run --share-gpu-lock
python3 scripts/bench_belebele.py table ~/bench/out-belebele/result.json
python3 scripts/bench_belebele.py combine --out ~/bench/my-belebele.json ~/bench/out-*/result.json
```

`--tier small` measures `f2llm-v2-0.6b` on any Mac, `--tier small --embedder voyage-4-nano` measures `voyage-4-nano`, `--tier medium` tier 2's model, and `--tier large` tier 3's with its reranker (it needs 48 GB). Every run also ranks each question with hayfind's exact search and fuses the two lists (Fused with exact search).
On our Mac a run took 1 to 8 minutes on tiers 1 and 2 and 11 h 20 min on
tier 3, 98% of it reranking. Each run needs its own `--test-home` and `--out`. `--pairs 'es>es,en>es'` (in quotes,
since a shell reads `>` as a redirect) measures only those pairs; English over English is always added, since every
drop is measured from it. The two GPU lock options let the run take turns with the hayfind on the Mac, so the two
never hold models at the same time. `combine` puts finished runs of one Mac into one file. It refuses a run with fake
models, a failed run, a run on other data than Belebele's published files, a home folder's path, this Mac's host or
account name (and any name given with `--refuse`) and a time of day. `table` reads that file too. `python3
scripts/bench_belebele.py run --help` lists every option, and the script's docstring says what it measures and what
it refuses.

To add your runs to [All runs](#all-runs), drag the file `combine` wrote into a
[Belebele report](https://github.com/RazorII/hayfind/issues/new?template=6-belebele.yml). If you say yes on the form
and the file passes our check, we add it, with your GitHub username if you ask for it.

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

Each row is one search mode of one run. Index time is the first build's collect and embed.

nDCG@10 for each tier's models, from the runs below: the median where the same models ran more than once.

```mermaid
%%{init: {"xyChart": {"plotReservedSpacePercent": 40}}}%%
xychart-beta horizontal
    x-axis ["f2llm-v2-0.6b (tier 1)", "nemotron3-8b (tier 3)", "nemotron3-8b reranked (tier 3)"]
    y-axis "nDCG@10" 0 --> 1
    bar [0.699, 0.826, 0.835]
```

hayfind 0.0.0 is the pre-release of 0.1.0 that our runs of November installed, as [The runs](#the-runs) says.

| Date | Mac | macOS | hayfind | Models | Mode | nDCG@10 | Recall@10 | Index time | First search (loads the model) | Later searches (median) | From |
|---|---|---|---|---|---|---|---|---|---|---|---|
| [2026-11-25](benchmarks/scifact/2026-11-25-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 0.0.0 | `nemotron3-8b` and `nemotron35-rerank-8b` | full | 0.835 | 0.944 | 29.5 min | 22.93 s | 7.92 s | ours |
| [2026-11-25](benchmarks/scifact/2026-11-25-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 0.0.0 | `nemotron3-8b` | fast | 0.826 | 0.940 | 29.5 min | 7.42 s | 0.22 s | ours |
| [2026-11-25](benchmarks/scifact/2026-11-25-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 0.0.0 | `f2llm-v2-0.6b` | fast | 0.699 | 0.833 | 5.0 min | 2.69 s | 0.11 s | ours |
| [2026-11-26](benchmarks/scifact/2026-11-26-macbookair10-1-1.json) | Apple M1, 16 GB, MacBookAir10,1 | 26.6 | 0.0.0 | `f2llm-v2-0.6b` | fast | 0.699 | 0.833 | 50.5 min | 7.44 s | 0.22 s | ours |

### Belebele

Each row is one model, or a model and its reranker, on one pair of languages: the questions in the first, the passages in the second.

What the languages cost each model: the bar is its mean drop in MRR from English over English across the other 15 pairs, and the line its largest drop.

```mermaid
%%{init: {"xyChart": {"plotReservedSpacePercent": 40}}}%%
xychart-beta horizontal
    x-axis ["f2llm-v2-0.6b (tier 1)", "voyage-4-nano (tier 1)", "f2llm-v2-4b (tier 2)", "nemotron3-8b (tier 3)", "nemotron3-8b reranked (tier 3)"]
    y-axis "Drop in MRR" 0 --> 0.15
    bar [0.053, 0.029, 0.028, 0.013, 0.006]
    line [0.118, 0.059, 0.051, 0.039, 0.020]
```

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
    x-axis ["27B DFlash 2 prefill (Osaurus 1.0.17 on M5 Pro 64 GB)", "27B DFlash 2 decode (Osaurus 1.0.17 on M5 Pro 64 GB)", "4B prefill (Osaurus 1.0.17 on M5 Pro 64 GB)", "4B decode (Osaurus 1.0.17 on M5 Pro 64 GB)"]
    y-axis "Osaurus over Ollama" 0 --> 1.5
    bar [0.931, 0.872, 0.834, 1.220]
    line [1.000, 1.000, 1.000, 1.000]
```

| Date | Mac | macOS | Pair | Ollama | Osaurus | Checks held | Prefill | Decode | From |
|---|---|---|---|---|---|---|---|---|---|
| [2026-12-05](benchmarks/runner-speed/2026-12-05-mac17-8-1.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 27B DFlash 2 | 0.40.21 | 1.0.17 | 13 of 13 | 0.93, about as fast | 0.87, slower | ours |
| [2026-12-05](benchmarks/runner-speed/2026-12-05-mac17-8-2.json) | Apple M5 Pro, 64 GB, Mac17,8 | 27.2.1 | 4B | 0.40.21 | 1.0.17 | 13 of 13 | 0.83, slower | 1.22, faster | ours |

<!-- End of the part scripts/benchmark_results.py page writes. -->

## How to rerun

You need hayfind's wheel, uv, gitleaks and a few GB free on the APFS volume that holds your home folder, where the
test home goes too (the tier-3 run reads about 33 GB of model files, which the clones don't copy).

```bash
python3 scripts/bench_scifact.py fetch --data ~/bench/scifact            # about 8 MB, checked by hash
python3 scripts/bench_scifact.py run --data ~/bench/scifact --test-home ~/bench/th-t1 \
  --tier small --label my-t1 --out ~/bench/out-t1 --wheel ~/bench/hayfind-0.1.6-py3-none-any.whl
python3 scripts/bench_scifact.py table ~/bench/out-t1/result.json
python3 scripts/bench_scifact.py combine --data ~/bench/scifact --out ~/bench/my-runs.json ~/bench/out-*/result.json
```

Run `hayfind setup` once on the Mac first, so the packages and the models are in its caches (the run copies them in
as clones and downloads nothing). Setup fetches only the models of the tier it picks for the Mac's memory, so a
`--tier small` run on a Mac with 24 GB or more finds its model only if it is already in the cache. If hayfind
already runs on the Mac, let the run share its GPU lock, so the two never hold models at the same time: add
`--gpu-lock-dir ~/.hayfind/run --share-gpu-lock`. `--tier small` measures `f2llm-v2-0.6b` on any Mac, `--tier small --embedder voyage-4-nano` measures `voyage-4-nano`, `--tier medium` tier 2's model, and `--tier large` tier 3's with its reranker (it needs 48 GB). Every run also searches in exact mode and scores the fast and exact lists fused. `--builds 3` builds the index three
times back to back. `score` recomputes the quality from a run's `answers-*.jsonl`. `combine` puts finished runs into
one file, with each run's start and end kept as their dates. It refuses a run with fake models, a failed or dry run,
a home folder's path, this Mac's host or account name (and any name given with `--refuse`), a time of day, and any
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
