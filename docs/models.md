# Models and tiers

Setup picks a tier from the Mac's memory, and says so when the first index needs most of that memory free. `hayfind models check` shows the same at any time, for your model or another one. The tier decides which model reads your text for search by meaning, and on tier 1 the memory also decides which of its two models; you can change either later with `hayfind profile set-tier`, which writes at once (`--dry-run` shows what it would do), and hayfind then builds the new index beside the old one and switches only when it is complete.

| Tier | Mac memory | Search by meaning | Peak memory while indexing | Disk for the model |
|---|---|---|---|---|
| 0, exact | any | none: exact search only, no model, no extra environment | none | none |
| 1, small | under 12 GB | F2LLM-v2-0.6B (voyage-4-nano as an option for text mostly not in English) | about 3 GB | about 2.3 GB |
| 1, small | 12 to 23 GB | voyage-4-nano (F2LLM-v2-0.6B as an option) | about 4 GB | about 1.8 GB |
| 2, medium | 24 to 47 GB | F2LLM-v2-4B | about 12 GB | about 9 GB |
| 3, large | 48 GB and up | Nemotron-3-Embed-8B, with the Nemotron-3.5-Rerank-8B reranker | about 24 GB; a full search needs about 25 GB more for the reranker | about 34 GB |

The disk column is the model's Python environment, about 1.1 GB on every tier that runs a model, plus the pinned weights: 1.2 GB for F2LLM-v2-0.6B and 0.7 GB for voyage-4-nano on tier 1, 8.1 GB on tier 2 and 32.7 GB on tier 3. `hayfind setup --plan` shows the download for your profile before anything is fetched.

Every model is pinned to an exact revision, and the model libraries to exact versions, so an update can't quietly change your index. `hayfind models show` prints what your profile runs.

## Full and fast searches

A search by meaning is a full search unless you ask for `--fast`. On tier 3 a full search has the reranker reorder its top 20 results; tiers 1 and 2 have no reranker, so there both are the same search. The reranker costs about 25 GB more memory, and a warm full search takes about 6 to 12 seconds where a fast one takes about 0.2 seconds ([What each tier scores](#what-each-tier-scores)), for a small gain in ranking: 0.008 nDCG@10 on SciFact, and a small gain on the maintainer's own searches so far. `hayfind profile set-reranker off` turns it off at once, so a full search answers as a fast one does; `hayfind profile set-reranker on` turns it back on.

## What each tier scores

On SciFact, a public retrieval benchmark of 5,183 scientific abstracts and 300 test claims, with hayfind 0.1.7 on a fanless MacBook Air and a MacBook Pro:

| Run | Mac | Tier | nDCG@10 | Recall@10 | Index time (collect and embed) | First search (loads the model) | Later searches (median) |
|---|---|---|---|---|---|---|---|
| `air-t1-voyage` | MacBook Air, M1, 16 GB | 1, voyage-4-nano | 0.661 | 0.769 | 17.8 min | 6.56 s | 0.22 s |
| `air-t1` | the same | 1, F2LLM-v2-0.6B | 0.699 | 0.833 | 41.5 min | 6.27 s | 0.22 s |
| `pro-t1-voyage` | MacBook Pro, M5 Pro, 64 GB | 1, voyage-4-nano | 0.661 | 0.769 | 2.5 min | 2.64 s | 0.11 s |
| `pro-t1` | the same | 1, F2LLM-v2-0.6B | 0.699 | 0.833 | 4.9 min | 2.75 s | 0.11 s |
| `pro-t2` | the same | 2, F2LLM-v2-4B | 0.779 | 0.923 | 17.7 min | 4.29 s | 0.22 s |
| `pro-t3` | the same | 3, with the reranker | 0.835 | 0.944 | 26.6 min | 16.70 s | 6.36 s |
| `pro-t3` | the same | 3, fast (no reranker) | 0.826 | 0.940 | the same index | 7.33 s | 0.22 s |

Each figure comes from one run. All search times here are rounded up to steps of about 0.11 seconds. The first search varies from run to run: `air-t1` took 4.70 s with 0.1.6 and 6.27 s with 0.1.7, `pro-t2` 5.48 s and 4.29 s. The scores are the same as with 0.1.6 (tier 3: as with the pre-release of 0.1.0, the last time it was run before).

[benchmarks.md](benchmarks.md) says how the runs went and how to rerun them, with the install, memory, disk and heat figures and what the numbers don't show, and the raw results are in [benchmarks/scifact/](benchmarks/scifact/), a file per run.
