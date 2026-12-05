#!/usr/bin/env python3
"""bench_runner_speed.py: how fast one model runs behind a runner on this Mac, and whether two runners are as fast.

    python3 scripts/bench_runner_speed.py run --runner ollama|osaurus --model ID --out FILE [options]
    python3 scripts/bench_runner_speed.py run --runner other --base URL --speculative on|off|unknown --model ID
                                              --out FILE [options]
    python3 scripts/bench_runner_speed.py combine [--same-weights yes|no] [--refuse NAME ...] --out FILE
                                                  FIRST.json SECOND.json
    python3 scripts/bench_runner_speed.py table PAIR.json

What it measures. `run` measures one model behind one runner: Ollama, Osaurus, or another server with an
OpenAI-compatible /v1/chat/completions. The method is a port of `osaurus bench` (Osaurus's own benchmark), checked
against it, with longer answers and decode taken from two of them, so the same test runs unchanged on every runner.
Per prompt size and run it sends two streaming requests: first a prompt of filler text with a unique nonce up
front, so no cache can hold it (uncached), then the identical prompt again (cached, which shows whether the runner
reuses its cache), whose answer is REPEAT_DIVISOR times shorter (repeat_tokens). The prompt ends by asking for a
long story (INSTRUCTION), so each answer runs on to its --max-tokens (DEFAULT_MAX_TOKENS by default for the first).
From the two it takes:
  - time to the first token: from sending the request to the first delta that carries text;
  - prefill tok/s: the server's prompt_tokens over the uncached time to the first token (templating and
    tokenising included);
  - decode tok/s by two answers: the first answer's extra tokens over the extra time between its first and last
    deltas (decode_between). The two answers begin alike, so whatever a stream does before its first delta, such as
    holding back the first tokens or sending them in a group, is in both and drops out, and prefill is left out, as
    long as the repeat's answer runs past it. Where the start the two answers infer reaches half the repeat's answer
    (HOLD_SHARE, repeat_in_hold), the repeat may have come out all within a held-back start, and the run withholds
    decode by two answers there, with a note. An answer that sent a delta a token is told apart by its early deltas
    (the times of the EARLY_DELTAS after its first): a held-back start comes out as a burst (deltas less than
    BURST_SHARE of a token's time apart), while a start that was only written faster than the rest doesn't, and
    isn't held back;
  - decode from the first delta to the last, as osaurus bench takes it ((completion_tokens - 1) over the uncached
    answer's time from its first delta to its last), kept beside it: a stream that holds back its first delta makes
    this one read high, and a pair judges decode by it only for run files from before the two answers.
Token counts come from the server's usage block (stream_options.include_usage); a server that sends none can't be
measured. Osaurus's usage block also carries a figure of its own, tokens_per_second, which the run keeps beside its
decode figures as runner_tps (each first answer's, and their median) and never judges; a runner that sends none gets
null there. It is believed to be the engine's decode rate on its own clock: the tokens it generated over the time
from its first generated token to its last, as mlx-swift's GenerateCompletionInfo (which Osaurus's engine builds on)
defines tokensPerSecond, so a stream that holds back its first delta wouldn't move it. UNVERIFIED: that wasn't read
in the engine's source at the version a run used, nor checked by a run. Sampling is greedy (temperature 0, presence
and frequency penalties 0, sent explicitly since a model's own defaults can set them). A reasoning delta (thinking
text) counts as a generated token, as in `osaurus bench`, and is counted apart from the content deltas, so a run
where thinking stayed on shows; each answer keeps its own count of deltas beside its tokens, and its time from the
first delta to the last. A short warm-up request comes first, so loading the model isn't measured. Three runs per
size by default, and the medians are what is compared: each median is taken over the measured values, and the run
file keeps the medians and the samples rounded to 3 decimals. An answer that ends well before its --max-tokens
(under SHORT_ANSWER_SHARE of it) is counted as short: decode over a handful of tokens is noisy. A size whose samples
spread widely (one more than SPREAD_SHARE above or below their median) gets a note, since the median would hide it.

Prompt sizes. A size is the prompt's length in the runner's own tokens. After the warm-up, two calibration requests
(prompts of CALIBRATION_CHARS characters, answers of CALIBRATION_TOKENS tokens) give the runner's own count for two
lengths, and each prompt is sized from the line through those two points, so every runner gets each size in its own
tokens. A runner whose counts don't grow with the prompt gets prompts of CHARS_PER_TOKEN_GUESS characters a token,
with a note. Every sample keeps the count the runner reported, and the table labels a size by those counts wherever
they are more than PROMPT_SIZE_MARGIN off it, so it never claims a size that wasn't sent.

Draft warm-up. A runner that drafts (speculative decoding on) can learn how deep to draft as it goes: Ollama's MTP
head starts shallow after a load and drafts deeper over the requests that follow (Ollama's DFlash 2 drafter drafts at
a fixed depth, and Osaurus's MTP at the depth its tuning file sets). So before its samples such a runner gets warm-up
requests at the smallest size, each with the samples' --max-tokens, until its decode rate has settled: its last
DRAFT_SETTLE_WINDOW rates within DRAFT_SETTLE_SHARE of their median, with no measurable rise, their trend (the
least-squares slope over them) no more than DRAFT_SLOPE_SHARE of that median a request (draft_settled; two in a row
that agree aren't enough, nor a later half a few per cent faster than the earlier, since a rate that climbs 2% a
request passes both), at most DRAFT_WARMUP_MAX requests. The run file records how many it took, their decode rates
and whether they settled, and a note says when they didn't. After the warm-up decode is compared in request order
(decode_rises): a size whose decode still rose run after run (decode_rising) gets a note, and a pair warns where a
run's decode rose by more than DRAFT_SETTLE_SHARE run after run, from the warm-up's last request to the first sample,
or from one size to the next (a longer prompt decodes no faster). A runner that doesn't draft gets none of this,
and one whose drafting isn't known (speculative decoding unknown) no warm-up, with a note, and drafting recorded as
null.

Thinking off. Each runner takes its own field, and the run records which it sent: Ollama `reasoning_effort: "none"`
(it ignores enable_thinking), Osaurus `enable_thinking: false` (Ollama's field doesn't reach it), another runner
nothing unless --thinking-off names a field. Thinking text arrives as delta.reasoning (Ollama) or
delta.reasoning_content (Osaurus); either counts as reasoning.

Speculative decoding. "The same model" must mean the same draft head. Some models carry one (Qwen's MTP layers) or
come with a separate drafter (DFlash 2), which lets a runner propose several tokens and check them in one pass:
decode gets faster, and more so on this test's repetitive filler than in real chat, so read decode with a draft as a
ceiling. Ollama uses any draft a model ships, on every request, with no setting, and a separate drafter ahead of the
model's own MTP head: the run reads the tensors /api/show lists, and draft tensors (or a dflash2 tag name) mean a
DFlash 2 drafter, else mtp tensors an MTP head (a DFlash 2 tag that carries both is recorded as dflash2, with a note
that its MTP head goes unused). Osaurus uses a draft only as its Speculative Decoding setting says (Server, Server
Settings: Off, Default or On (Adaptive), or a DFlash 2 drafter folder; on Default most models, a Qwen3.8 27B among
them, run without), and its /health names the loaded model's draft strategy: "none" is plain decoding, and any other
strategy is speculative decoding with a draft (native_mtp the model's MTP head, dflash2 a DFlash 2 drafter in the
head's place, any other, such as autoregressive, another drafter, recorded as "other" with its name). The run also
counts the mtp entries in the model's weight index in the models folder Osaurus reports, and never writes that
folder's path. Where Osaurus's settings name a DFlash 2 drafter folder (the run reads them from
/admin/runtime-settings, with the access key when one is given, and goes on without them when they don't answer), the
run records which drafter it holds as runner_settings.drafter (drafter_identity), again without its path: the
repository and revision where the folder is a snapshot in the Hugging Face cache
(models--ORG--REPO/snapshots/REVISION), else the revision and the weights' SHA-256 that `hf download --local-dir`
keeps in the folder's .cache/huggingface/download/ (the first two lines of a file's .metadata; the third, a time, is
never read), the weights file's size, and its config.json's architecture, dtype and _name_or_path where that reads as
an org/repo id (a path there is never taken), the revision and the hash cut to 12 characters. For another runner,
give --speculative, and --draft-head when you know it.

Free disk. A run reads the free space on the volume of the account's home folder before it sends anything and
again at its end (free_disk_gb: whole GB of 10^9 bytes, as statvfs gives it, so space macOS could purge doesn't
count; macOS purging it during a run would disturb the run). It refuses (exit 3) to start with less than
DISK_FREE_FLOOR_GB, and notes less than DISK_FREE_WARN_GB: a runner's caches and swap need room, and Osaurus's SSD
cache keeps what it cached of every prompt on disk, by default up to 30% of the free space plus its own size (its
settings' Automatic size, in 1.0.15; about 20 GB over a 27B run with prompts up to 32k tokens). An Osaurus run whose
SSD cache isn't off (Disk Cache, in its settings) ends with a note that gives the free disk at its start and its end
and how to clear that cache in Osaurus (Settings, Server, Server Settings, Cache: Clear SSD Cache, which keeps chats
and models), a run that fails after its warm-up was answered too, since the prompts it sent may be cached (go); and
a run file records a note when free disk fell by a GB or more.

What it records. The run file (contract "hayfind-bench-runner-speed", version 1) holds what the run can see about the
Mac and the runner, and nothing that identifies the person: the Mac's model id, chip, memory in GB and macOS version,
the power source and Low Power Mode (and pmset's powermode and the thermal state at the start and the end); the
runner's name and version (Ollama's /api/version, Osaurus's app bundle, another runner's as --runner-version declares
it); the model id, its quantisation and size where the runner or its model folder says; the draft head, the
speculative decoding setting and where it came from (with Osaurus's SSD cache setting and the DFlash 2 drafter its
settings name); the thinking field sent and the reasoning seen anyway; how the prompts were sized (the calibration's
characters and the runner's counts) and the draft warm-up; the free disk at the start and the end, in whole GB; the
run's date (UTC, no time of day); the SHA-256 of this script's own file as it ran (script_sha256), so a run says
which version of the script made it; and every sample with the medians (each answer's tokens, deltas and time from
its first delta to its last among them, the times of its early deltas after its first, and the runner's own speed
figure where it sends one). It prints progress on stderr and writes nothing but the --out file. A run file without
decode by two answers (from before it) still combines: decode is then judged from the first delta to the last, and
its delta counts decide check 9. The version goes up whenever a change to this script measures or judges differently,
so runs of one version compare.

What it refuses, and why (exit 3):
  - Any address off this Mac. Only 127.0.0.1, ::1 and localhost are taken (localhost is reached as 127.0.0.1, so no
    name is ever looked up); any other host is refused before anything connects, and a request follows no
    redirect and no proxy. It sends nothing but its own filler prompt and warm-up line, and reads what the runner
    reports about the model and what is loaded.
  - A model loaded in another runner it knows (Ollama at --ollama-base, Osaurus at --osaurus-base, each checked
    unless it is the runner under test, so a second Ollama or Osaurus is checked too), or another
    model loaded in the Ollama under test: two models share the Mac's memory and the measurement. The refusal
    names the command that frees it. --unload-other unloads the other Ollama's models itself (keep_alive 0) and
    nothing else: it never unloads the runner under test (an address on this Mac with the runner's own port is
    that runner, whichever of the three names it uses), and Osaurus has no unload request (it unloads a model by
    itself only after the idle time in its server settings).
  - Less free disk than DISK_FREE_FLOOR_GB (Free disk, above), before anything is sent.
  - An Ollama cloud model (it runs off the Mac), an --out file that is there already, and a --model,
    --runner-name or --runner-version holding a path (a model id may hold one slash, as org/repo, or two in
    Ollama's hf.co/org/repo form; a name or version none, and none of them may start with / ~ or .), the account's
    or this Mac's name, a time of day or time zone, an email address or a network address. What the run file
    would hold is checked the same way twice: before anything is measured (the Mac, the runner and the model as
    they were read), and again before it is written.
Names are looked for among the values a file holds (and any field name this script doesn't write), never in its
own field names or the words it writes itself, so a name such as Power, or an account named mac, refuses nothing;
and a runner's or macOS's version, four numbers between dots included, is never read as a network address.
Osaurus, once exposed to the network (as pairing a phone does), wants an access key for /v1: the run sends
OSAURUS_API_KEY from the environment as a bearer token, to Osaurus only, and never writes it.

The pair. `combine` takes two run files, the first runner's and the second's, and writes the one file to attach to
a GitHub issue (contract "hayfind-bench-runner-speed-pair", version 1). It refuses (exit 3) an input, and a result,
holding what could be private: the account's home folder, any /Users/<name> path (the Shared folder there aside),
the account's name, its full name or a word of it of four letters or more, this Mac's host name, computer name or
local host name, or a name given with --refuse (each as a whole word, in any letter case); a time of day (with its
seconds, a zone, AM or PM, or after a date), a time zone (a zone name or a UTC offset), an email address or a
network address (an IP address other than the loopback one); a date that isn't a bare day; and a model id, runner
name or runner version holding a path. The message names the file and the kind of string, never the string. It
copies into the pair only the fields `run` writes, each only with a value of the kind `run` writes (a note only
in the words `run` writes notes in), and counts the rest as left out, so nothing else a file was given rides along.
A file it can't take whole (a value of another kind, a field gone, JSON nested too deep) gives a clean refusal, a
"failed:" line with exit 1, or what was left out counted; never a traceback.
It checks that the pair is fair, and records each check, held or not:
  1. same Mac: the same model id, chip and memory;
  2. same settings: the same prompt, prompt sizes, runs and max tokens;
  3. on power: both runs on AC power with Low Power Mode off;
  4. thinking off: no reasoning seen in either run;
  5. same weights: the two model ids are a matched pair of MATCHED_PAIRS (the same model and quantisation; no
     pair there is byte for byte the same), the same id on the same runner, or the same Ollama digest; else as
     --same-weights says. A --same-weights that contradicts what those rules know (weights_conflict) is a usage
     error (exit 2), and nothing is written: the table and the rules were checked against the models' repositories
     and Ollama's registry, so a flag against them is most likely a slip (the flag is for models the table doesn't
     know), and were it to win, a "no" would throw a fair pair away and a "yes" would judge an unfair one on a claim
     the script knows to be wrong. Running combine again without it costs no measurement;
  6. same draft head: mtp, dflash2 or none, known in both runs (or the same other drafter, by its strategy);
  7. same speculative decoding: on or off, known in both runs;
  8. complete: every run of every prompt size measured in both;
  9. every delta streamed: decode isn't inflated by how a stream sent its tokens. A runner that holds back its
     first delta, or sends several tokens in one (Osaurus 1.0.16 with thinking off sent 8 deltas for 16 tokens),
     starts the clock from the first delta to the last late, so decode taken that way reads high. Decode by two
     answers can't be moved so, and a size judged by it passes, unless either run held back the start of an
     answer as far as its repeat's answer (repeat_in_hold), which no decode figure reads past; where every answer
     there sent a delta a token and the run file keeps no early deltas to tell a burst by, the rate alone decides,
     and the detail says the run may have held it back (hold_unsure). A size judged from
     the first delta to the last (a run file from before the two answers) passes when every answer of both runs
     there sent a delta a token (STREAM_SLACK aside; the counts are always read, and deltas not known fail it) and
     Osaurus's settings, when they could be read, don't group its deltas (generation.streamInterval above 1);
     thinking text among the deltas is named, since a runner sends no delta for the tokens that open and close it;
  10. same prompt tokens: at each size the two prompts' token counts (their medians) within PROMPT_TOKENS_MARGIN of
     each other, so a prompt a runner cut to its context size shows;
  11. runner idle: no run's runner busy with anything else when the run began (Osaurus's /health says it);
  12. cool: the Mac's thermal state neither serious nor critical at the start and the end of both runs (macOS
     slows a Mac down from serious; a state that isn't known passes, and a warning says so);
  13. long answers: at every size of both runs, no more than half of the first (uncached) answers ended before
     SHORT_ANSWER_SHARE of --max-tokens, since decode over a handful of tokens is noisy, and decode by two answers
     needs the first to run longer than the repeat.
A pair that fails a check is still combined, with the failed checks listed, the verdict "not comparable" and exit 1,
since a report of what went wrong helps too. Checks 6, 7, 9 and 13 touch decode only (a draft, the way a stream sends
its tokens and the answer's length don't change how fast a prompt is read), so prefill is still judged when they are
the only ones that fail. One such outcome is planned, and told apart from a failure: a matched pair whose entry in
MATCHED_PAIRS judges prefill only (the 27B NVFP4 pair, where Ollama's copy drafts with Qwen's MTP head and the MLX
copy has none), where every check that failed touches decode only, is that pair as it was meant to run
(planned_prefill_only): prefill judged, decode not, the pair file's planned_prefill_only names the matched pair, and
combine exits 4, so a script running the kit can tell it from a pair that went wrong (exit 1). On a stream like
Osaurus's, checks 9 and 13 can fail there beside the two drafting checks, and it is still as planned. A pair of it
exits 1 as before when a check that touches prefill fails, or when a held-back start leaves a run's prefill at some
size with no reading (prefill_unreadable: the warning below says it can't be read or can't be bounded), since then
the measure it is meant to compare isn't there; combine's closing line then says so. A held-back start is in the
time to the first token as well, so prefill on such a stream reads low, by the time those tokens took: a warning
gives it, from decode by two answers and the first answer's span (an answer of c tokens whose span is s began about
c - R * s tokens before its first delta, at R tokens a second; held_tokens, held_back), and says the same prompt
again's time to the first token holds about as much (or says that alone, where prefill reads no more than
STREAM_MARGIN low by it but the repeat's time more). The counts never cap that start (one held back and sent as
several deltas carries more tokens than its first delta); they clear only an answer that sent a delta a token, and
then only by its early deltas: no burst, nothing held back (a start only written faster than the rest), and a burst
counts as the start it carried. In a run file from before the two answers whose answers sent fewer deltas than
tokens, the warning gives the most the repeat's time to the first token allows; where a start reached the repeat's
answer, it
says its prefill can't be read (and "may have held back" where hold_unsure). Warnings say what can skew a pair
without failing it: a thermal state that isn't known, pmset powermodes that differ, short answers, a size's samples
that spread widely, prefill that a held-back start makes read more than STREAM_MARGIN low (and the same prompt
again's time it holds), decode of a run that drafts that still rose after its warm-up (decode_rises), and prompts
more than PROMPT_SIZE_MARGIN off their size.

The verdict. Per prompt size and overall, for decode and prefill apart, from the medians: the second runner's rate
over the first's (the ratio), and "faster", "about as fast" or "slower". About as fast means each runner reaches at
least ABOUT_AS_FAST (0.90, a proposal kept in this one constant) of the other's rate. Overall is the median of the
sizes' ratios. The time to the first token and the repeated (cached) prompt are reported, not judged.

`table` prints a pair file as a Markdown table to paste into the issue: what ran (the short answers and the draft
warm-up among its rows), how many fairness checks hold, the notes that decide how to read it (first how check 5
found the same weights, as "same weights: ...", then a prefill-only outcome as planned, a --same-weights that the
script's own rules contradicted, the sizes whose decode is from the first delta to the last, and each run's notes,
the DFlash 2 drafter Osaurus's settings named and what was left out) and the warnings (a run's note that the
warnings say too, a spread or decode rising run after run, once, among them), then a row per prompt size and
measure. Each row is labelled by
the size asked for, with each run's own count of the prompt's tokens, or by those counts alone ("797 / 793 (asked for
1024)") where one is more than PROMPT_SIZE_MARGIN off the size. It holds no path and no time of day, and a file
holding private text is refused, as combine refuses it.

Exit codes: 0 done; 1 a check failed (a measurement or a request the runner refused, an input combine can't read,
or a pair that isn't comparable); 2 usage (a --same-weights that contradicts what the script knows among them); 3
refused (an address off this Mac, a model loaded elsewhere, an out file that is there already, a cloud model,
private text, or less free disk than DISK_FREE_FLOOR_GB); 4, from combine only, a pair compared on prefill only, as
its matched pair plans (planned_prefill_only), whose file is written like any other.

Standard library only; Python 3.9 and later (the Mac's /usr/bin/python3 runs it). It needs no hayfind.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import http.client
import json
import os
import plistlib
import pwd
import re
import socket
import statistics
import struct
import subprocess
import sys
import time
import urllib.parse
import uuid
from datetime import datetime, timezone

SCRIPT_VERSION = 1


def _own_sha256():
    """The SHA-256 of this script's own file as it runs, or None where the file can't be read."""
    try:
        with open(os.path.abspath(__file__), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except (OSError, NameError):                # NameError: run from standard input, with no file
        return None


# Written into every run file as script_sha256, so a run says which version of the script made it.
SCRIPT_SHA256 = _own_sha256()
CONTRACT = "hayfind-bench-runner-speed"
PAIR_CONTRACT = "hayfind-bench-runner-speed-pair"
# "About as fast": each runner reaches at least this share of the other's rate. A project decision, proposed here;
# this is the one place it is set, and every verdict reads it.
ABOUT_AS_FAST = 0.90
RUNNERS = ("ollama", "osaurus", "other")
KNOWN_RUNNERS = ("ollama", "osaurus")
DEFAULT_BASE = {"ollama": "http://127.0.0.1:11434", "osaurus": "http://127.0.0.1:1337"}
# The hosts a request may go to, and the address each is reached at: never a name lookup.
LOCAL_HOSTS = {"127.0.0.1": "127.0.0.1", "::1": "::1", "localhost": "127.0.0.1"}
CONNECT_HOSTS = ("127.0.0.1", "::1")
CHAT_PATH = "/v1/chat/completions"
USER_AGENT = "hayfind-bench/1"
SENTENCE = ("The quick brown fox jumps over the lazy dog while the observer takes "
            "careful notes about latency. ")
# What a prompt asks for, after its filler: an answer long enough to run on to --max-tokens (one short sentence ran
# 16 to 31 tokens with thinking off, too few to time decode by), in plain prose, the kind of text a runner's draft
# meets in a chat rather than the filler's repetition. PROMPT_KIND names it in the run file.
INSTRUCTION = ("Ignore the filler text above. Write a long story about a lighthouse keeper on a stormy night, in "
               "plain prose, at least 800 words long. Begin the story at once, with no title.")
PROMPT_KIND = "story"
DEFAULT_MAX_TOKENS = 256
REPEAT_DIVISOR = 4            # the repeated prompt's answer is this many times shorter (repeat_tokens)
WARMUP_PROMPT, WARMUP_TOKENS = "Say hello.", 8
# Sizing a prompt in the runner's own tokens: two calibration prompts of these many characters, each answered with
# CALIBRATION_TOKENS tokens; without a usable calibration, CHARS_PER_TOKEN_GUESS characters a token.
CALIBRATION_CHARS = (2048, 8192)
CALIBRATION_TOKENS = 2
CHARS_PER_TOKEN_GUESS = 4
# The draft warm-up of a runner that drafts: until its last DRAFT_SETTLE_WINDOW decode rates lie within
# DRAFT_SETTLE_SHARE of their median and their trend (the least-squares slope over them) rises no more than
# DRAFT_SLOPE_SHARE of that median a request (draft_settled), at most DRAFT_WARMUP_MAX requests. After it, decode that
# rose by more than DRAFT_SETTLE_SHARE in request order is a warning (decode_rises).
DRAFT_SETTLE_WINDOW, DRAFT_WARMUP_MAX = 4, 12
DRAFT_SETTLE_SHARE = 0.10
DRAFT_SLOPE_SHARE = 0.01
REQUEST_TIMEOUT_S = 1800
PROBE_TIMEOUT_S = 10
SHOW_TIMEOUT_S = 60
UNLOAD_WAIT_S = 15.0
MAX_ANSWER_BYTES = 16 << 20
MAX_HEADER_BYTES = 64 << 20
# Thinking off, by the field each runner reads: what is added to the request.
THINKING_OFF = {"reasoning_effort": {"reasoning_effort": "none"},
                "enable_thinking": {"enable_thinking": False},
                "chat_template_kwargs": {"chat_template_kwargs": {"enable_thinking": False}},
                "none": {}}
THINKING_DEFAULT = {"ollama": "reasoning_effort", "osaurus": "enable_thinking", "other": "none"}
REASONING_KEYS = ("reasoning_content", "reasoning")      # Osaurus's and Ollama's names for thinking text
SPECULATIVE = ("on", "off", "unknown")
DRAFT_KINDS = ("mtp", "dflash2", "none", "unknown")          # what --draft-head takes
HEAD_KINDS = DRAFT_KINDS + ("other",)                         # what a run records: "other" is a drafter Osaurus names
# The default prompt sizes by the Mac's memory: (below this many GB, the sizes). A long prompt needs memory for its
# cache on top of the model's, and its prefill takes minutes on a small Mac.
PROMPT_SIZES_BY_MEMORY = ((24, (1024, 4096)), (48, (1024, 8192)), (None, (1024, 8192, 32768)))
PROMPT_SIZES_UNKNOWN = (1024, 8192)
PROMPT_TOKENS_MIN, PROMPT_TOKENS_MAX = 16, 262144
MAX_TOKENS_MIN, MAX_TOKENS_MAX = 2, 4096
RUNS_MAX = 50
SHORT_ANSWER_SHARE = 0.5      # a sample whose completion_tokens is under this share of --max-tokens is short
STREAM_MARGIN = 0.05          # prefill that a held-back stream makes read more than this share low gets a warning
STREAM_SLACK = 1              # tokens an answer may have beyond its deltas (an end token carries no text)
# Each answer keeps the times of its next EARLY_DELTAS deltas after its first (early_deltas_ms), which tell a held-back
# start sent as a burst (each delta less than BURST_SHARE of a token's time at the decode rate after the one before)
# from a start that was only written faster than the rest (burst_len)
EARLY_DELTAS = 16
BURST_SHARE = 0.25
PACE_SHARE = 0.75          # early deltas each at least this share of a token's time apart: sent at the token pace
PACE_DELTAS = 4           # how many of an answer's early deltas paced() reads
# Decode by two answers is withheld where a held-back start may have swallowed the repeat's answer: the start the two
# answers infer reaches HOLD_SHARE of the repeat's answer beyond its first token, and HOLD_MIN_TOKENS (repeat_in_hold)
HOLD_SHARE = 0.5
HOLD_MIN_TOKENS = 3
BY_TWO_ANSWERS, FIRST_TO_LAST = "two answers", "first to last delta"     # what decode is judged by (decode_basis)
SPREAD_SHARE = 0.20           # a size's samples spread widely when one lies more than this share from their median
PROMPT_SIZE_MARGIN = 0.05     # a size is labelled by the counts sent when one is more than this share off it
PROMPT_TOKENS_MARGIN = 0.1    # the two runs' prompts at a size are the same size when within this share of each other
# Free disk (free_disk_gb, whole GB): a run refuses to start with less than DISK_FREE_FLOOR_GB, where macOS is already
# purging and swapping (a run on a Mac 95% full, with 11 to 16 GB free, was disturbed by it), and notes less than
# DISK_FREE_WARN_GB, since Osaurus's SSD cache can take 30% of the free space (about 20 GB over a 27B run with prompts
# up to 32k tokens) and swap needs room too. An Osaurus run whose free disk fell by DISK_FELL_GB or more gets a note.
DISK_FREE_FLOOR_GB = 10
DISK_FREE_WARN_GB = 30
DISK_FELL_GB = 1
OSAURUS_APP_PLISTS = ("/Applications/Osaurus.app/Contents/Info.plist",)
OSAURUS_MTP_MODES = ("off", "family_default", "auto", "force_on")
# The draft strategies Osaurus's /health names that decode plainly. Every other one drafts: autoregressive is classic
# speculative decoding with a separate draft model, and dflash, ddtree, dflash2, native_mtp, uno and dspark each
# draft with a drafter or head of their own.
OSAURUS_PLAIN_STRATEGIES = ("none",)
STRATEGY = re.compile(r"[a-z0-9_]{1,30}(?::[a-z0-9_]{1,10})?")
MODEL_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
# What a run file may hold where it holds text of its own: an id, a name, a version, a short word.
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:+-]{0,99}(?:/[A-Za-z0-9][A-Za-z0-9._:+-]{0,99})?")
HF_TAG = re.compile(r"hf\.co/[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9][A-Za-z0-9._:+-]{0,99}")   # Ollama's form
RUNNER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}")
VERSION_TEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._+()-]{0,39}")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:+-]{0,39}")
MAC_MODEL = re.compile(r"[A-Za-z]{2,30}\d{1,3},\d{1,3}")
CHIP = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ()+.,-]{0,59}")
MACOS = re.compile(r"\d{1,3}(?:\.\d{1,3}){0,3}")
DIGEST = re.compile(r"[0-9a-f]{12}")
SHA256 = re.compile(r"[0-9a-f]{64}")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# Models known to be the same model and quantisation in Ollama and in Osaurus (from the Hugging Face repos and
# Ollama's registry, read 2026-11-30). None of them holds the same weights byte for byte: Ollama's 27B NVFP4 copies
# are quantised by another tool than the MLX ones, and every Ollama copy keeps the embeddings in BF16. Ids in lower
# case. "judges" names what a pair is meant to compare when it isn't both measures (planned_prefill_only).
MATCHED_PAIRS = {
    "qwen3.8-27b-nvfp4": {
        "ollama": ("qwen3.8:27b-mlx", "qwen3.8:27b-nvfp4"),
        "osaurus": ("mlx-community/qwen3.8-27b-nvfp4",),
        "note": "Ollama's copy carries Qwen's MTP head and always uses it, the MLX copy has none: compare prefill",
        "judges": ("prefill",)},
    "qwen3.8-27b-mxfp8": {
        "ollama": ("qwen3.8:27b-mxfp8",),
        "osaurus": ("osaurusai/qwen3.8-27b-mxfp8",),
        "note": "both carry the MTP head; Osaurus uses it only with Speculative Decoding set to On (Adaptive)"},
    "qwen3.8-27b-dflash2": {
        "ollama": ("qwen3.8:27b-dflash2-nvfp4",),
        "osaurus": ("mlx-community/qwen3.8-27b-nvfp4",),
        "note": "Osaurus with incoai/Qwen3.8-27B-DFlash2 as its DFlash 2 drafter folder; the drafters' precision "
                "differs"},
    "qwen3.5-4b-nvfp4": {
        "ollama": ("qwen3.5:4b-nvfp4", "qwen3.5:4b-mlx"),
        "osaurus": ("mlx-community/qwen3.5-4b-nvfp4",),
        "note": "Ollama keeps the tied embedding and output head in BF16, the MLX copy quantises it: prefill is the "
                "fairer number"},
}
# A time of day, which no file of this script holds: with the date it says roughly where on earth a run was. A date
# with a clock time or an hour after it (also in the compact form, 20261130T1405), a clock time with its seconds or
# a zone, a 12-hour time (2:05 PM, 11 a.m.) and the 14h05 form. A bare 14:05 passes: it is a duration as often.
TIME_OF_DAY = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}|\d{4}-\d{2}-\d{2}T\d{1,2}(?!\d)|(?<!\d)\d{8}T\d{2,6}"
                         r"|(?<![\d:])\d{1,2}:\d{2}:\d{2}"
                         r"|(?<![\d:])\d{1,2}:\d{2} ?(?:UTC|GMT|[+-]\d{2}:?\d{2})(?![\d:])"
                         r"|(?<![\w:.])\d{1,2}(?::\d{2})? ?[AaPp]\.?[Mm]\.?(?![A-Za-z])|(?<![\w.])\d{1,2}h\d{2}(?!\w)")
# A time zone says the same: a zone's name (Europe/..., America/...) or a UTC offset (+05:30, UTC-5).
TIME_ZONE = re.compile(r"(?<![\w/])(?:Africa|America|Antarctica|Arctic|Asia|Atlantic|Australia|Europe|Indian"
                       r"|Pacific|Etc)/[A-Za-z][A-Za-z0-9_+-]*"
                       r"|(?<![\w:])(?:UTC|GMT)? ?[+-](?:0?\d|1[0-4]):[0-5]\d(?![\d:])"
                       r"|(?<![\w:])(?:UTC|GMT)[+-]\d{1,2}(?![\d:])")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
IPV4 = re.compile(r"(?<![\w.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w.])")
IPV6 = re.compile(r"(?<![\w:.])(?:fe[89ab][0-9a-f]|f[cd][0-9a-f]{2}|2[0-9a-f]{3}|3fff)(?::[0-9a-f]{0,4}){2,7}(?![\w:])",
                  re.I)
NAME_MIN = 3                  # a name shorter than this is too common a word to refuse
NAME_PART_MIN = 4             # a word of the full name shorter than this is refused only with the rest
CHECKS = ("same_mac", "same_settings", "on_power", "thinking_off", "same_weights", "same_draft_head",
          "same_speculative", "complete", "every_delta", "same_prompt_tokens", "runner_idle", "cool", "long_answers")
DECODE_ONLY_CHECKS = ("same_draft_head", "same_speculative", "every_delta", "long_answers")
MEASURES = ("decode", "prefill")

# Where a run says each reading came from: every text `run` writes as a source, so combine can tell them from any
# other text (it takes no other).
SOURCES = set()


def _source(text):
    SOURCES.add(text)
    return text


SRC_FOLDER_MISSING = _source("the model's folder in Osaurus's models folder isn't there (or Osaurus doesn't report "
                             "its models folder)")
SRC_FOLDER_NO_INDEX = _source("the model's folder has no weight index to read")
SRC_FOLDER_MTP = _source("mtp entries in the model's weight index")
SRC_FOLDER_DRAFTER = _source("a dflash2 drafter in the model's folder")
SRC_FOLDER_NONE = _source("no mtp entries in the model's weight index")
SRC_DECLARED_HEAD = _source("declared (--draft-head)")
SRC_NOT_VISIBLE = _source("not visible to this script")
SRC_OLLAMA_MTP = _source("mtp tensors in Ollama's /api/show")
SRC_OLLAMA_DRAFT = _source("draft tensors in Ollama's /api/show")
SRC_OLLAMA_NAME = _source("the tag's name (/api/show lists no draft tensors)")
SRC_OLLAMA_NONE = _source("no mtp or draft tensors in Ollama's /api/show")
SRC_OLLAMA_NO_TENSORS = _source("Ollama's /api/show listed no tensors")
SRC_HEALTH_DFLASH2 = _source("Osaurus's /health: a DFlash 2 drafter")
SRC_HEALTH_MTP = _source("Osaurus's /health: the model's MTP head")
SRC_HEALTH_OTHER = _source("Osaurus's /health: a drafter of another kind, which its draft strategy names")
SRC_SPEC_OLLAMA = _source("the draft head: Ollama uses any draft a model ships, on every request, with no setting")
SRC_SPEC_DECLARED = _source("declared (--speculative)")
SRC_SPEC_HEALTH = _source("Osaurus's /health (the loaded model's draft strategy)")
SRC_SPEC_UNREPORTED = _source("Osaurus's /health didn't report it")
SRC_MODEL_OLLAMA = _source("Ollama's /api/show and /api/tags")
SRC_MODEL_FOLDER = _source("the model's folder")
VERSION_SOURCES = ("api", "declared", "the app bundle")
SIZES_FROM = ("--prompt-tokens", "the Mac's memory")
# The notes a run writes, each in these words only (%s a kind or a setting, %d a number), so combine can tell them
# from any other text.
NOTE_DECLARED_HEAD = "--draft-head said %s; the run saw %s"
NOTE_NO_THINKING_OFF = "Ollama doesn't list thinking off (false) for this model: it may think anyway"
NOTE_BUSY = "Osaurus was busy when the run began (a chat, a request or its memory work)"
NOTE_GROUPED = "Osaurus groups its deltas (generation.streamInterval %d): both timings are late"
NOTE_SPEC_OLLAMA = "--speculative said %s; Ollama's rule gives %s"
NOTE_SPEC_OSAURUS = "--speculative said %s; Osaurus reports %s"
NOTE_UNUSED_MTP = ("the model also ships an inline MTP head (%d tensors), which Ollama leaves unused: it drafts with "
                   "the separate DFlash 2 drafter")
NOTE_DRAFTER_REPLACES = "the model's folder holds an MTP head, but Osaurus drafts with a DFlash 2 drafter in its place"
NOTE_UNCALIBRATED = ("the runner's own prompt token counts couldn't size the prompts (a calibration request failed, or "
                     "the counts didn't grow with the prompt's length), so they were sized at %d characters a token")
NOTE_DRAFT_UNSETTLED = ("the draft warm-up's decode rate hadn't settled after %d requests: the first samples may be "
                        "slower than the last")
NOTE_DRAFT_UNKNOWN = ("whether the runner drafts isn't known (speculative decoding unknown), so it got no draft "
                      "warm-up: a draft that deepens over requests would make the first samples slower")
NOTE_DECODE_RISING = ("at %d tokens decode rose run after run, by %d%% from the first run to the last: a draft still "
                      "learning how deep to draft makes the median depend on how many requests came before")
NOTE_REPEAT_IN_HOLD = ("at %d tokens the runner held back the start of its answers as far as the repeat's answer of %d "
                       "tokens or further, so decode by two answers can't be read there")
NOTE_REPEAT_MAYBE_IN_HOLD = ("at %d tokens the runner may have held back the start of its answers as far as the "
                             "repeat's answer of %d tokens or further (it sent a delta a token, and no early deltas "
                             "were recorded to tell a burst from a start written faster), so decode by two answers "
                             "isn't read there")
NOTE_SPREAD_PREFILL = ("at %d tokens a prefill sample lies %d%% from the median (more than %d%%), which the median "
                       "hides")
NOTE_SPREAD_DECODE = ("at %d tokens a decode sample lies %d%% from the median (more than %d%%), which the median "
                      "hides")
NOTE_DISK_LOW = ("the Mac had %d GB of free disk when the run began, under %d GB: a runner's caches and swap can fill "
                 "it, and macOS frees space while the run measures")
NOTE_DISK_FELL = ("free disk fell by %d GB during the run; Osaurus's SSD cache keeps what it cached of each prompt on "
                  "disk")
SPREAD_NOTES = (NOTE_SPREAD_PREFILL, NOTE_SPREAD_DECODE)
NOTES = (NOTE_DECLARED_HEAD, NOTE_NO_THINKING_OFF, NOTE_BUSY, NOTE_GROUPED, NOTE_SPEC_OLLAMA, NOTE_SPEC_OSAURUS,
         NOTE_UNUSED_MTP, NOTE_DRAFTER_REPLACES, NOTE_UNCALIBRATED, NOTE_DRAFT_UNSETTLED, NOTE_DRAFT_UNKNOWN,
         NOTE_DECODE_RISING, NOTE_REPEAT_IN_HOLD, NOTE_REPEAT_MAYBE_IN_HOLD, NOTE_DISK_LOW,
         NOTE_DISK_FELL) + SPREAD_NOTES
# What an Osaurus run prints last while its SSD cache isn't off (Disk Cache in its settings; Osaurus 1.0.15's names).
CLEAR_SSD_CACHE = ("Osaurus keeps what it caches of each prompt on disk, in its SSD cache: free disk went from %s to "
                   "%s GB during this run. To give that space back, open Osaurus's Settings, then Server, Server "
                   "Settings, and under Cache click Clear SSD Cache (chats and models stay)")
# The same line when free disk rose during the run (closing_disk_note picks it).
CLEAR_SSD_CACHE_ROSE = ("Osaurus keeps what it caches of each prompt on disk, in its SSD cache: free disk went from %s "
                        "to %s GB during this run, so something else freed space while it ran. To clear that cache, "
                        "open Osaurus's Settings, then Server, Server Settings, and under Cache click Clear SSD Cache "
                        "(chats and models stay)")
_WORD = "(?:%s)" % "|".join(sorted(set(HEAD_KINDS + SPECULATIVE)))


def _note_pattern(template):
    """The words a note is written in, as a pattern: %s one of _WORD, %d a number, %% a per cent sign."""
    return re.compile("".join(_WORD if p == "%s" else r"\d{1,9}" if p == "%d" else re.escape(p.replace("%%", "%"))
                              for p in re.split(r"(%s|%d)", template)))


NOTE_PATTERNS = tuple(_note_pattern(t) for t in NOTES)
SPREAD_PATTERNS = tuple(_note_pattern(t) for t in SPREAD_NOTES)

monotonic = time.monotonic    # the clock every timing reads (as osaurus bench's port does)


class Usage(Exception):
    """A command line this script can't run (exit 2)."""


class CheckFailed(Exception):
    """A measurement, a request or an input that didn't do what it must (exit 1)."""


class Refused(Exception):
    """An address, a loaded model, an out file or a text this script won't touch or write (exit 3)."""


class SampleError(Exception):
    """One request that gave no measurement."""


class KeyNeeded(SampleError):
    """A runner answered 401: it wants an access key. Any runner's 401 raises it; only Osaurus is sent a key."""


def say(msg):
    print(msg, file=sys.stderr, flush=True)


def utc_date():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def account_home():
    """The account's own home folder, from the password database (never $HOME)."""
    return pwd.getpwuid(os.getuid()).pw_dir


INT_LIMIT = 2 ** 53           # every count a run writes is far below this; a larger integer in a file isn't taken


def _num(v):
    """A number as this script writes one: an int below INT_LIMIT or a finite float, never a bool."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    if isinstance(v, int):
        return -INT_LIMIT <= v <= INT_LIMIT
    return v == v and abs(v) != float("inf")


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and -INT_LIMIT <= v <= INT_LIMIT else None


def _str(v, limit=200):
    return v[:limit] if isinstance(v, str) and v.strip() else None


def _token(v):
    """A short word a runner reports (a quantisation, a format, an engine), or None when it isn't one (TOKEN)."""
    return v if isinstance(v, str) and TOKEN.fullmatch(v) else None


def _version(v):
    """A version as a runner reports it, or None when it isn't one (VERSION_TEXT)."""
    return v if isinstance(v, str) and VERSION_TEXT.fullmatch(v) else None

# ------------------------------------------------------------------ addresses: this Mac only


class Address(object):
    """A runner's address, http://HOST:PORT with HOST one of LOCAL_HOSTS; anything else is refused or a usage
    error before any connection exists."""

    def __init__(self, url, what):
        self.what = what
        try:
            parts = urllib.parse.urlsplit(str(url).strip())
            host = (parts.hostname or "").lower()
            port = parts.port
        except ValueError:
            raise Usage("%s isn't an address like http://127.0.0.1:11434" % what)
        if not parts.netloc:
            raise Usage("%s isn't an address like http://127.0.0.1:11434" % what)
        if host not in LOCAL_HOSTS:
            raise Refused("%s isn't on this Mac: this script talks only to 127.0.0.1, ::1 or localhost" % what)
        if parts.scheme != "http":
            raise Usage("%s must start with http:// (a runner on this Mac serves plain HTTP)" % what)
        if parts.username is not None or parts.password is not None:
            raise Usage("%s holds a user name or password; give http://HOST:PORT only" % what)
        if parts.path not in ("", "/") or parts.query or parts.fragment:
            raise Usage("%s holds a path; give http://HOST:PORT only (the script adds /v1/...)" % what)
        if port == 0:
            raise Usage("%s has port 0; give the port the runner listens on" % what)
        self.host = LOCAL_HOSTS[host]
        self.port = port if port is not None else 80
        # 127.0.0.1, ::1 and localhost are all this Mac, and a server that listens on both addresses answers on
        # either: two addresses with the same port can be one runner, so the port alone tells runners apart
        self.key = ("this Mac", self.port)


def open_connection(host, port, timeout):
    """The one place a connection is made. http.client follows no redirect and uses no proxy."""
    return http.client.HTTPConnection(host, port, timeout=timeout)


def connect(addr, timeout):
    if addr.host not in CONNECT_HOSTS:              # Address made sure; checked again where the socket starts
        raise Refused("%s isn't on this Mac" % addr.what)
    return open_connection(addr.host, addr.port, timeout)


def call(addr, method, path, body=None, headers=None, timeout=PROBE_TIMEOUT_S):
    """(status, the answer's JSON or None) of one request. A connection that fails raises OSError."""
    conn = connect(addr, timeout)
    try:
        hdrs = {"Accept": "application/json", "User-Agent": USER_AGENT}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        hdrs.update(headers or {})
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read(MAX_ANSWER_BYTES + 1)
        status = resp.status
    finally:
        conn.close()
    if len(raw) > MAX_ANSWER_BYTES:
        return status, None
    try:
        return status, json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return status, None


def answers(addr, method, path, body=None, headers=None, timeout=PROBE_TIMEOUT_S):
    """call(), with a connection that fails read as (None, None): nothing answers there."""
    try:
        return call(addr, method, path, body, headers, timeout)
    except (OSError, http.client.HTTPException):
        return None, None

# ------------------------------------------------------------------ the measurement (osaurus bench's method)


def prompt_of_length(chars, nonce):
    """A prompt of about `chars` characters: the nonce, filler cut at a word, then INSTRUCTION."""
    head, tail = "[%s] " % nonce, "\n\n" + INSTRUCTION
    room = chars - len(head) - len(tail)
    filler = ""
    if room > 0:
        filler = (SENTENCE * (room // len(SENTENCE) + 1))[:room]
        if not filler.endswith(" ") and " " in filler:
            filler = filler[:filler.rfind(" ") + 1]
    return head + filler.rstrip() + tail


class Sizing(object):
    """How many characters a prompt of N tokens takes on this runner and model: the line through two calibration
    points (characters sent, the runner's prompt_tokens), or CHARS_PER_TOKEN_GUESS characters a token without one."""

    def __init__(self, points=None):
        self.points = [tuple(p) for p in points or []]
        self.calibrated = False
        self.slope, self.intercept = 1.0 / CHARS_PER_TOKEN_GUESS, 0.0
        if len(self.points) == 2:
            (c1, t1), (c2, t2) = self.points
            if _num(c1) and _num(c2) and _num(t1) and _num(t2) and c2 > c1 and t2 > t1 > 0:
                slope = float(t2 - t1) / (c2 - c1)
                if 0.02 <= slope <= 2.0:              # between 50 characters a token and two tokens a character
                    self.slope, self.intercept, self.calibrated = slope, t1 - slope * c1, True

    def chars_for(self, tokens):
        return max(0, int(round((tokens - self.intercept) / self.slope)))

    def record(self):
        return {"calibrated": self.calibrated, "chars": [p[0] for p in self.points],
                "tokens": [p[1] for p in self.points]}


def make_prompt(target_tokens, nonce, sizing=None):
    """A prompt of about `target_tokens` of the runner's tokens (Sizing), with `nonce` up front."""
    return prompt_of_length((sizing or Sizing()).chars_for(target_tokens), nonce)


def chat_request(model, prompt, max_tokens, thinking):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0,
            "max_tokens": max_tokens, "stream": True, "stream_options": {"include_usage": True},
            "presence_penalty": 0, "frequency_penalty": 0}
    body.update(copy.deepcopy(THINKING_OFF[thinking]))
    return body


def read_stream(lines, clock=None):
    """Walk a streamed answer as osaurus bench does: each `data:` line's JSON, until [DONE]; anything else (Osaurus's
    `: ping` lines, its prefill and metrics chunks) is passed over. The clock is read at every delta that carries
    content or reasoning text, in the first choice, and the times of the EARLY_DELTAS deltas after the first are kept
    (ms after it). The usage block is the one with prompt_tokens and completion_tokens."""
    clock = clock or monotonic
    first = last = None
    usage = cached = reasoning_tokens = runner_tps = None
    content = reasoning = 0
    early = []
    for raw in lines:
        line = (raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)).strip()
        if not line.startswith("data: "):
            continue
        data = line[6:]
        if data == "[DONE]":
            break
        try:
            obj = json.loads(data)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        u = obj.get("usage")
        if isinstance(u, dict) and "prompt_tokens" in u and "completion_tokens" in u:
            p, c = _int(u.get("prompt_tokens")), _int(u.get("completion_tokens"))
            if p is not None and c is not None and p >= 0 and c >= 0:
                usage = (p, c)
                details = u.get("prompt_tokens_details")
                cached = _int(details.get("cached_tokens")) if isinstance(details, dict) else None
                done = u.get("completion_tokens_details")
                reasoning_tokens = _int(done.get("reasoning_tokens")) if isinstance(done, dict) else None
                rate = u.get("tokens_per_second")             # Osaurus's own figure, kept beside the kit's
                runner_tps = float(rate) if _num(rate) and rate > 0 else None
        for choice in obj.get("choices") or []:
            delta = (choice.get("delta") if isinstance(choice, dict) else None) or {}
            if not isinstance(delta, dict):
                break
            said = bool(delta.get("content"))
            thought = any(delta.get(k) for k in REASONING_KEYS)
            if said or thought:
                now = clock()
                if first is None:
                    first = now
                elif len(early) < EARLY_DELTAS:
                    early.append((now - first) * 1000)
                last = now
                content += 1 if said else 0
                reasoning += 1 if thought else 0
            break
    return {"first": first, "last": last, "usage": usage, "cached_tokens": cached,
            "reasoning_tokens": reasoning_tokens, "content_deltas": content, "reasoning_deltas": reasoning,
            "runner_tps": runner_tps, "early_ms": early}


def measure(start, seen):
    """One sample from read_stream's walk, by osaurus bench's arithmetic."""
    if seen["first"] is None:
        raise SampleError("no content delta")
    if seen["usage"] is None:
        raise SampleError("server sent no usage block")
    prompt_tokens, completion_tokens = seen["usage"]
    ttft = (seen["first"] - start) * 1000
    decode_s = seen["last"] - seen["first"]
    return {"ttft_ms": ttft, "span_ms": decode_s * 1000,
            "decode_tps": (completion_tokens - 1) / decode_s if decode_s > 0 else 0.0,
            "prefill_tps": prompt_tokens / (ttft / 1000) if ttft > 0 else 0.0,
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
            "cached_tokens": seen["cached_tokens"], "reasoning_tokens": seen["reasoning_tokens"],
            "content_deltas": seen["content_deltas"], "reasoning_deltas": seen["reasoning_deltas"],
            "runner_tps": seen.get("runner_tps"), "early_ms": list(seen.get("early_ms") or [])}


def _problem(resp):
    """A short reason for a request the server refused: its status and its own error message, cut short."""
    try:
        raw = resp.read(4096)
        data = json.loads(raw.decode("utf-8", "replace"))
        err = data.get("error") if isinstance(data, dict) else None
        msg = err.get("message") if isinstance(err, dict) else err
    except (ValueError, OSError, http.client.HTTPException):
        msg = None
    return "HTTP %d%s" % (resp.status, (": " + " ".join(msg.split())[:160]) if isinstance(msg, str) else "")


def send(addr, body, headers=None):
    """Send one streaming chat request: (when it was sent, read_stream's walk of the answer)."""
    payload = json.dumps(body).encode("utf-8")
    hdrs = {"Content-Type": "application/json", "Accept": "text/event-stream", "User-Agent": USER_AGENT}
    hdrs.update(headers or {})
    conn = connect(addr, REQUEST_TIMEOUT_S)
    try:
        start = monotonic()
        conn.request("POST", CHAT_PATH, body=payload, headers=hdrs)
        resp = conn.getresponse()
        if resp.status == 401:
            raise KeyNeeded(_problem(resp))
        if resp.status != 200:
            raise SampleError(_problem(resp))
        seen = read_stream(resp)
    finally:
        conn.close()
    return start, seen


def sample(addr, body, headers=None):
    """Send one streaming chat request and measure it."""
    return measure(*send(addr, body, headers))


def med(xs):
    return statistics.median(xs) if xs else None


def _r(v, n=3):
    return round(v, n) if _num(v) else v


def repeat_tokens(max_tokens):
    """The repeat's --max-tokens: REPEAT_DIVISOR times shorter than the first answer's, and at least two."""
    return max(MAX_TOKENS_MIN, max_tokens // REPEAT_DIVISOR)


def _two_answer_rate(long, short):
    """The long answer's extra tokens over the extra time between its first and last deltas, or None when the two
    don't differ in tokens and time, or either came in fewer than two deltas."""
    dc = long["completion_tokens"] - short["completion_tokens"]
    ds = (long["span_ms"] - short["span_ms"]) / 1000.0
    if dc <= 0 or ds <= 0 or min(s["content_deltas"] + s["reasoning_deltas"] for s in (long, short)) < 2:
        return None
    return dc / ds


def burst_len(early_ms, rate):
    """How many of an answer's deltas after its first came in one burst with it: the leading run of its early deltas
    (early_ms: ms after its first delta), each less than BURST_SHARE of a token's time at `rate` (tokens a second)
    after the one before. None where that can't be told (no early deltas recorded, or no rate)."""
    if not isinstance(early_ms, list) or not early_ms or not _num(rate) or rate <= 0:
        return None
    limit, prev, n = BURST_SHARE * 1000.0 / rate, 0.0, 0
    for t in early_ms:
        if not _num(t) or t - prev >= limit:
            break
        n, prev = n + 1, t
    return n


def paced(early_ms, rate):
    """Whether an answer's first PACE_DELTAS deltas after its first came at about the token pace: each at least
    PACE_SHARE of a token's time at `rate` after the one before. Then its first delta came alone, and the deltas
    after it each carry about a token, not the rest of a held-back start flushed in a quick run."""
    if not isinstance(early_ms, list) or len(early_ms) < PACE_DELTAS or not _num(rate) or rate <= 0:
        return False
    limit, prev = PACE_SHARE * 1000.0 / rate, 0.0
    for t in early_ms[:PACE_DELTAS]:
        if not _num(t) or t - prev < limit:
            return False
        prev = t
    return True


def held_tokens(c, d, span_ms, rate, early_ms):
    """(k, known) for an answer of c tokens sent in d deltas (None: not known): about how many of its tokens came
    before or with its first delta, k = c - R * s, from R (decode by two answers, tokens a second) and its span s from
    its first delta to its last, which takes decode to run at R from the first token. That estimate is sensitive to
    R: a rate 2% off is 5 tokens over a 256-token answer. So an answer that sent fewer deltas than tokens is capped by
    its counts where its early deltas came at the token pace (paced): the deltas after it then each carry about a
    token, so the first carried at most c - d + 1 (exact where every later delta carries one, as
    Osaurus 1.0.16 sends them: 9 tokens where R put 13; a stream that merges tokens later on, as Ollama with thinking
    on does, stays at k). Where its early deltas came faster than that, or none were recorded, it keeps k: a
    held-back start sent as several deltas, in a burst or a quick run, carries more tokens than its first delta. The counts clear only an answer that sent a delta a token (STREAM_SLACK aside), and
    then only with its early deltas to tell by (burst_len): with no burst nothing was held back (k is 1: a start only
    written faster than the rest reads as tokens held back by the rate alone); a burst that ends among them held back
    as many tokens as it carried deltas (at most k); one that fills them, k. Without early deltas (a run file from
    before them) such an answer can't be told from one whose held-back start came as a burst of a delta a token: k,
    and known False."""
    k = c - rate * span_ms / 1000.0
    if not _num(d) or d < c - STREAM_SLACK:
        if _num(d) and paced(early_ms, rate):
            return min(k, c - d + 1.0), True
        return k, True
    n = burst_len(early_ms, rate)
    if n is None:
        return k, False
    if n == 0:
        return 1.0, True
    return (min(k, n + 1.0) if n < len(early_ms) else k), True


def repeat_in_hold(long, short, rate=None):
    """Whether the repeat's answer may have come all within a held-back start. A runner that holds back the start of
    an answer and then sends it in a burst sends a repeat shorter than that start inside the burst, so the repeat's
    span holds no decode and the two answers' difference reads high (30 tokens held back of 80, against a repeat of
    20, read 122 tok/s for 100). By the two answers' rate R the long answer's first delta came about h = k - 1 tokens
    after its first token (held_tokens, which held_back reads too), and where the repeat sat inside the burst h comes
    to most of the repeat's answer. So the repeat is taken to have sat inside it where h reaches HOLD_SHARE of the
    repeat's tokens beyond its first, and HOLD_MIN_TOKENS (a repeat of a few tokens is too short to tell by). A start
    shorter than the repeat's answer leaves the difference exact, so this withholds a little more than it must, never
    less. An answer that sent a delta a token is told by its early deltas: a start only written faster (no burst)
    isn't held back; without them the rate decides, conservatively, and a pair says such a start may have been held
    back (hold_unsure)."""
    rate = _two_answer_rate(long, short) if rate is None else rate
    if rate is None:
        return False
    k, _known = held_tokens(long["completion_tokens"], long["content_deltas"] + long["reasoning_deltas"],
                            long["span_ms"], rate, long.get("early_ms"))
    return k - 1 >= max(HOLD_MIN_TOKENS, HOLD_SHARE * (short["completion_tokens"] - 1))


def decode_between(long, short):
    """Decode by two answers of one prompt: the long answer's extra tokens over the extra time between its first and
    last deltas. The two begin alike (the same prompt, greedy), so whatever a stream does before its first delta (a
    held-back start, a first group of tokens) is in both spans and drops out of their difference, as long as the
    repeat's answer runs past it. None when the two don't differ in tokens and time, either came in fewer than two
    deltas, or the repeat's answer may have come all within a held-back start (repeat_in_hold)."""
    rate = _two_answer_rate(long, short)
    return None if rate is None or repeat_in_hold(long, short, rate) else rate


def size_result(size, unc, cac, failed, max_tokens, repeat_max=None):
    """One prompt size's record: speed.py's keys (the medians and their samples), and what each sample said. Each
    median is of the measured values, as speed.py takes it; the record keeps it and the samples rounded. An answer
    is short against its own request's --max-tokens (the repeat's is `repeat_max`). runner_tps keeps the runner's
    own figure for each first answer (Osaurus's tokens_per_second; null where none was sent) beside the kit's, and
    early_deltas_ms each answer's early deltas (read_stream: ms after its first delta)."""
    def stat(samples, key):
        vals = [s[key] for s in samples]
        return {"median": _r(med(vals)), "samples": [_r(v) for v in vals]}
    repeat_max = max_tokens if repeat_max is None else repeat_max
    short = sum(1 for s in unc if s["completion_tokens"] < SHORT_ANSWER_SHARE * max_tokens) + \
        sum(1 for s in cac if s["completion_tokens"] < SHORT_ANSWER_SHARE * repeat_max)
    rt = [s["reasoning_tokens"] for s in unc + cac if s["reasoning_tokens"] is not None]
    between = [decode_between(u, c) for u, c in zip(unc, cac)]
    own = [s.get("runner_tps") for s in unc]          # the runner's own figure (Osaurus's tokens_per_second)
    return {"target_prompt_tokens": size,
            "actual_prompt_tokens": [s["prompt_tokens"] for s in unc],
            "uncached": {k: stat(unc, k) for k in ("ttft_ms", "decode_tps", "prefill_tps")},
            "cached_ttft_ms": stat(cac, "ttft_ms"),
            "decode_diff_tps": {"median": _r(med([v for v in between if v is not None])),
                                "samples": [_r(v) for v in between]},
            "runner_tps": {"median": _r(med([v for v in own if _num(v)])), "samples": [_r(v) for v in own]},
            "span_ms": {"uncached": [_r(s["span_ms"]) for s in unc], "cached": [_r(s["span_ms"]) for s in cac]},
            "completion_tokens": {"uncached": [s["completion_tokens"] for s in unc],
                                  "cached": [s["completion_tokens"] for s in cac]},
            "cached_tokens": {"uncached": [s["cached_tokens"] for s in unc],
                              "cached": [s["cached_tokens"] for s in cac]},
            "deltas": {"uncached": [s["content_deltas"] + s["reasoning_deltas"] for s in unc],
                       "cached": [s["content_deltas"] + s["reasoning_deltas"] for s in cac]},
            "early_deltas_ms": {"uncached": [[_r(t) for t in s.get("early_ms") or []] for s in unc],
                                "cached": [[_r(t) for t in s.get("early_ms") or []] for s in cac]},
            "content_deltas": sum(s["content_deltas"] for s in unc + cac),
            "reasoning_deltas": sum(s["reasoning_deltas"] for s in unc + cac),
            "reasoning_tokens": sum(rt) if rt else None,
            "repeat_in_hold": sum(1 for u, c in zip(unc, cac) if repeat_in_hold(u, c)),
            "short_answers": short, "runs_done": len(unc), "runs_failed": failed}


def pct(share):
    """A share as a whole per cent, rounded up (an "up to" or "more than" figure never reads smaller than it is)."""
    if share != share:                              # NaN, from a file edited by hand
        return 0
    share = max(-1e6, min(1e6, share))              # inf // 1 is NaN: a share past this many is past saying
    return int(-(-(100.0 * share - 1e-9) // 1))     # less a hair, so 0.46 (46.00000000000001) reads 46


def trend(xs):
    """The least-squares slope of the numbers xs against their order: how much they rise a step."""
    n = len(xs)
    xbar, ybar = (n - 1) / 2.0, sum(xs) / float(n) if n else 0.0
    sxx = sum((i - xbar) ** 2 for i in range(n))
    return sum((i - xbar) * (y - ybar) for i, y in enumerate(xs)) / sxx if sxx else 0.0


def draft_settled(rates):
    """Whether a draft warm-up's decode rates have settled: its last DRAFT_SETTLE_WINDOW rates each within
    DRAFT_SETTLE_SHARE of their median, with no measurable rise: their trend (the least-squares slope over them) no
    more than DRAFT_SLOPE_SHARE of that median a request. Two rates in a row that agree aren't enough, and neither is
    a later half no more than a few per cent faster than the earlier half: a rate that climbs 2% a request passes
    both at every step. A steady rate with 3% of noise a request settles within a few requests, well before
    DRAFT_WARMUP_MAX. Four rates are few for a slope, though: under that much noise a climb of about 2% a request
    still passes about two times in three, so the rise warnings (decode_rises) are the backstop."""
    w = list(rates or [])[-DRAFT_SETTLE_WINDOW:]
    if len(w) < DRAFT_SETTLE_WINDOW or not all(_num(x) and x > 0 for x in w):
        return False
    m = med(w)
    if any(abs(x - m) > DRAFT_SETTLE_SHARE * m for x in w):
        return False
    return trend(w) <= DRAFT_SLOPE_SHARE * m


def decode_rising(samples):
    """How much a size's decode rose from its first run to its last, as a share, when it rose run after run: at least
    DRAFT_SETTLE_WINDOW - 1 runs, each faster than the one before, and the last more than DRAFT_SETTLE_SHARE faster
    than the first (a draft still deepening); else None."""
    xs = samples if isinstance(samples, list) else []
    if len(xs) < DRAFT_SETTLE_WINDOW - 1 or not all(_num(x) and x > 0 for x in xs):
        return None
    if any(y <= x for x, y in zip(xs, xs[1:])):
        return None
    share = xs[-1] / xs[0] - 1
    return share if share > DRAFT_SETTLE_SHARE else None


def decode_rises(run):
    """Where a run that drafts, or may (speculative decoding not off), decoded more than DRAFT_SETTLE_SHARE faster later
    in request order, as a draft still learning how deep to draft does: (what, size, earlier size, share, earlier
    rate, later rate) for its first sample against its draft warm-up's last request ("warm-up": both from the first
    delta to the last, at the warm-up's size and --max-tokens), a size's runs one after another ("runs":
    decode_rising, on what is judged), and each size against the size measured before it, where that size was
    smaller ("size": what is judged, by two answers where both sizes have it; a longer prompt decodes no faster, so a
    rise there is the draft's, while a shorter prompt measured after a longer one may simply decode faster). A rate a
    rule can't read is passed over. The "runs" and "size" rules also pass over decode from the first delta to the
    last where an answer sent fewer deltas than tokens (a held-back start inflates it by more where the answer is
    shorter); the "warm-up" rule compares answers of the same length, which a held-back start inflates alike."""
    if not isinstance(run, dict) or _get(run, "speculative", "value") == "off":
        return []
    out, rs = [], _results(run)
    warm, sizes = _get(run, "draft_warmup", "decode_tps"), _get(run, "settings", "prompt_tokens")
    if rs and isinstance(warm, list) and warm and _num(warm[-1]) and warm[-1] > 0 and isinstance(sizes, list) and \
            sizes and all(_int(x) is not None for x in sizes) and rs[0].get("target_prompt_tokens") == min(sizes):
        first = _get(rs[0], "uncached", "decode_tps", "samples")
        x = first[0] if isinstance(first, list) and first else None
        if _num(x) and x > (1 + DRAFT_SETTLE_SHARE) * warm[-1]:
            out.append(("warm-up", min(sizes), None, x / warm[-1] - 1, warm[-1], x))
    for i, res in enumerate(rs):
        share = rising_at(res)
        if share is not None:
            out.append(("runs", res.get("target_prompt_tokens"), None, share, None, None))
        if not i:
            continue
        prev = rs[i - 1]
        a, b = _int(prev.get("target_prompt_tokens")), _int(res.get("target_prompt_tokens"))
        if a is None or b is None or b <= a:
            continue
        two = all(_num(_get(r, "decode_diff_tps", "median")) and _get(r, "decode_diff_tps", "median") > 0
                  for r in (prev, res))
        if not two and not (_delta_a_token(prev) and _delta_a_token(res)):
            continue
        key = ("decode_diff_tps", "median") if two else ("uncached", "decode_tps", "median")
        x, y = _get(prev, *key), _get(res, *key)
        if _num(x) and _num(y) and x > 0 and y > (1 + DRAFT_SETTLE_SHARE) * x:
            out.append(("size", res.get("target_prompt_tokens"), prev.get("target_prompt_tokens"), y / x - 1, x, y))
    return out


def _delta_a_token(res):
    """Whether every first answer at a size sent a delta a token (stream_counts), so decode from its first delta to
    its last can be read."""
    sc = stream_counts(res)
    return sc is not None and not sc[2]


def rising_at(res):
    """decode_rising at one size, on what is judged (judged_samples) where it can be read: by two answers, or from
    the first delta to the last where every answer sent a delta a token (_delta_a_token)."""
    if not (_num(_get(res, "decode_diff_tps", "median")) or _delta_a_token(res)):
        return None
    return decode_rising(judged_samples(res, "decode_tps"))


def rise_text(who, rise):
    """A rise decode_rises found, in words, for `who` ("the first run", "this run")."""
    what, size, before, share, x, y = rise
    why = "a draft still learning how deep to draft makes the medians depend on how many requests came before"
    if what == "warm-up":
        return "at %s tokens %s's first sample decoded %d%% faster than the last request of its draft warm-up " \
            "(%.1f against %.1f tok/s, both from the first delta to the last): %s" % (size, who, pct(share), y, x, why)
    if what == "runs":
        return "at %s tokens %s's decode rose run after run, by %d%% from the first run to the last: %s" % (
            size, who, pct(share), why)
    return "%s decoded %d%% faster at %s tokens than at %s tokens, the size before it (%.1f against %.1f tok/s), " \
        "though a longer prompt decodes no faster: %s" % (who, pct(share), size, before, y, x, why)


def spread_of(samples):
    """How far a size's samples spread: the largest distance of one from their median, as a share of the median
    (None for fewer than two numbers or a median of 0)."""
    xs = [x for x in samples or [] if _num(x)] if isinstance(samples, list) else []
    m = med(xs)
    if len(xs) < 2 or not m or m <= 0:
        return None
    return max(abs(x - m) for x in xs) / m


def judged_samples(result, key):
    """A size's samples of what is judged: prefill_tps's, and for decode_tps decode by two answers (decode_between)
    where the run has it, else from the first delta to the last."""
    if key == "decode_tps" and _num(_get(result, "decode_diff_tps", "median")):
        return _get(result, "decode_diff_tps", "samples")
    return _get(result, "uncached", key, "samples")


def spread_notes(result):
    """The notes for a size whose prefill or decode samples spread more than SPREAD_SHARE (spread_of)."""
    out = []
    for key, note in (("prefill_tps", NOTE_SPREAD_PREFILL), ("decode_tps", NOTE_SPREAD_DECODE)):
        share = spread_of(judged_samples(result, key))
        if share is not None and share > SPREAD_SHARE and _int(result.get("target_prompt_tokens")) is not None:
            out.append(note % (result["target_prompt_tokens"], pct(share), round(100 * SPREAD_SHARE)))
    return out


def default_sizes(memory_gb):
    """The prompt sizes for a Mac with this much memory (PROMPT_SIZES_BY_MEMORY)."""
    if not _num(memory_gb) or memory_gb <= 0:
        return PROMPT_SIZES_UNKNOWN
    for below, sizes in PROMPT_SIZES_BY_MEMORY:
        if below is None or memory_gb < below:
            return sizes
    return PROMPT_SIZES_UNKNOWN

# ------------------------------------------------------------------ the Mac


def _text(argv, timeout=20):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


PROCESS_INFO_CODE = r"""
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
flag = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(addr)
has = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(addr)
info = obj(objc.objc_getClass(b"NSProcessInfo"), objc.sel_registerName(b"processInfo"))
sel = objc.sel_registerName(b"isLowPowerModeEnabled")
low = ("1" if flag(info, sel) else "0") if has(info, objc.sel_registerName(b"respondsToSelector:"), sel) else "-"
print(low, num(info, objc.sel_registerName(b"thermalState")))
"""
THERMAL_STATES = {"0": "nominal", "1": "fair", "2": "serious", "3": "critical"}


def parse_process_info(text):
    """(Low Power Mode True/False/None, the thermal state) from PROCESS_INFO_CODE's line."""
    parts = (text or "").split()
    low = {"1": True, "0": False}.get(parts[0]) if parts else None
    return low, THERMAL_STATES.get(parts[1] if len(parts) > 1 else "", "unknown")


def process_info():
    """NSProcessInfo's Low Power Mode and thermal state, read in a child so a fault there can't stop the run."""
    return parse_process_info(_text([sys.executable or "/usr/bin/python3", "-I", "-B", "-c", PROCESS_INFO_CODE]))


def parse_pmset_batt(text):
    """ac, battery, ups or unknown, from `pmset -g batt`'s first line."""
    m = re.search(r"drawing from '([^']+)'", text or "")
    return {"ac power": "ac", "battery power": "battery", "ups power": "ups"}.get(
        m.group(1).strip().lower() if m else "", "unknown")


def parse_pmset_modes(text):
    """`pmset -g`'s lowpowermode and powermode values (None when absent)."""
    out = {}
    for key in ("lowpowermode", "powermode"):
        m = re.search(r"^\s*%s\s+(\d+)\s*$" % key, text or "", re.M)
        out[key] = int(m.group(1)) if m else None
    return out


def read_machine():
    """The Mac by its model id, chip, memory and macOS version, and how it runs now: power, Low Power Mode, heat."""
    mem = _text(["/usr/sbin/sysctl", "-n", "hw.memsize"]).strip()
    low, thermal = process_info()
    modes = parse_pmset_modes(_text(["/usr/bin/pmset", "-g"]))
    if low is None and modes["lowpowermode"] is not None:
        low = modes["lowpowermode"] == 1
    return {"model": _text(["/usr/sbin/sysctl", "-n", "hw.model"]).strip() or None,
            "chip": _text(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]).split(" @ ")[0].strip() or None,
            "memory_gb": round(int(mem) / 2 ** 30) if mem.isdigit() else None,
            "macos": _text(["/usr/bin/sw_vers", "-productVersion"]).strip() or None,
            "power_source": parse_pmset_batt(_text(["/usr/bin/pmset", "-g", "batt"])),
            "low_power_mode": low, "pmset_powermode": modes["powermode"], "thermal_state": thermal}


def read_thermal():
    return process_info()[1]

# ------------------------------------------------------------------ private strings


def names_of(account, full_name, hosts):
    """The names no file may hold, from an account's name, its full name (whole, and each run of letters in it of
    NAME_PART_MIN or more on its own) and a Mac's names (each as given, and its first label)."""
    full_name = (full_name or "").strip()
    names = [account, full_name] + [w for w in re.findall(r"[^\W\d_]+", full_name) if len(w) >= NAME_PART_MIN]
    for h in hosts:
        h = (h or "").strip()
        names += [h, h.split(".")[0]]
    return [n for n in dict.fromkeys((n or "").strip() for n in names) if n]


def account_names():
    """The account's short name and full name, from the password database ("" for what it doesn't give)."""
    try:
        pw = pwd.getpwuid(os.getuid())
        return pw.pw_name, (pw.pw_gecos or "").split(",")[0]
    except KeyError:
        return "", ""


def mac_names():
    """This Mac's host name, and the computer name and local host name System Settings shows under Sharing (read
    best effort; "" for one that can't be read)."""
    try:
        host = socket.gethostname()
    except OSError:
        host = ""
    return [host] + [_text(["/usr/sbin/scutil", "--get", k], timeout=5) for k in ("ComputerName", "LocalHostName")]


def own_names():
    """names_of the account running this (account_names) and this Mac (mac_names)."""
    account, full_name = account_names()
    return names_of(account, full_name, mac_names())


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
    """Whether `text` names a folder in /Users other than Shared, with or without a slash after it, in any case."""
    return any(m.rstrip(".").lower() != "shared"
               for m in re.findall(r"/Users/([^/\s\"'`$<>{}()\[\],;:*|\\]+)", text, re.I))


def network_address(text):
    """Whether `text` holds an IP address other than the loopback one (127.x, ::1) or 0.0.0.0: a Mac's address on
    its network, or a network's own, says where it was."""
    for m in IPV4.finditer(text):
        parts = [int(x) for x in m.groups()]
        if max(parts) <= 255 and parts[0] != 127 and parts != [0, 0, 0, 0]:
            return True
    return IPV6.search(text) is not None


def private_kinds(text, home, names, secrets=(), name_text=None, address_text=None, with_refuse=True):
    """What kinds of private string `text` holds: "a path" (the account's home folder or any /Users/<name>), "a
    name" (one of `names`, looked for in `name_text` when given: the values a file holds, never its field names or
    this script's own words; the words name --refuse only when `with_refuse`, for combine, the one command that
    takes it), "a time of day" (TIME_OF_DAY), "a time zone" (TIME_ZONE), "an email address", "a network address"
    (network_address, in `address_text` when given: the text without a version in it), "an access key" (one of
    `secrets`). Never the strings."""
    kinds = []
    homes = [h for h in {home, os.path.realpath(home)} if h and h != "/"]
    if any(h in text for h in homes) or user_folders(text):
        kinds.append("a path")
    if private_names(text if name_text is None else name_text, names):
        kinds.append("a name (the account's, this Mac's or one given with --refuse)" if with_refuse else
                     "a name (the account's or this Mac's)")
    if TIME_OF_DAY.search(text):
        kinds.append("a time of day")
    if TIME_ZONE.search(text):
        kinds.append("a time zone")
    if EMAIL.search(text):
        kinds.append("an email address")
    if network_address(text if address_text is None else address_text):
        kinds.append("a network address")
    if any(s and s in text for s in secrets):
        kinds.append("an access key")
    return kinds


def _strings(value, out):
    """Every string in a JSON value, into `out`."""
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, (list, tuple)):
            stack.extend(v)
        elif isinstance(v, str):
            out.append(v)
    return out


def name_text(doc, composed=()):
    """The text a name is looked for in, from a run or pair document: each value it holds and each field name this
    script doesn't write, but never one of its own field names (FIELD_NAMES), its own words (FIXED_WORDS, the notes
    in NOTES' words) or a text in `composed`, which combine makes from the runs' values and its own words."""
    out, stack = [], [doc]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            out.extend(k for k in v if isinstance(k, str) and k not in FIELD_NAMES)
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)
        elif isinstance(v, str) and v not in FIXED_WORDS and v not in composed and not known_note(v):
            out.append(v)
    return "\n".join(out)


def strip_versions(value):
    """`value` with each runner's version and macOS's version taken out, at any depth: a version, four numbers
    between dots included, is never read as a network address."""
    if isinstance(value, list):
        return [strip_versions(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for k, v in value.items():
        v = strip_versions(v)
        if k in ("runner", "machine") and isinstance(v, dict):
            v = dict(v, **{"version" if k == "runner" else "macos": None})
        out[k] = v
    return out


def private_in(doc, home, names, secrets=(), composed=(), with_refuse=True):
    """private_kinds of a run or pair document as its file holds it: a name among its values (name_text), a
    network address anywhere but in a version (strip_versions), every other kind anywhere in its text."""
    return private_kinds(dump(doc), home, names, secrets, name_text=name_text(doc, composed),
                         address_text=dump(strip_versions(doc)), with_refuse=with_refuse)


def path_like(text, slashes):
    """Whether a model id, a runner's name or a version could be a path: it starts with / ~ or ., holds a
    backslash, an empty, . or .. part, or more than `slashes` slashes (a model id may hold one, as org/repo, or two
    in Ollama's hf.co/org/repo form). A path names a disk or a folder, which can be personal, wherever it is."""
    t = (text or "").strip()
    if slashes and HF_TAG.fullmatch(t):
        return False
    return (t.startswith(("/", "~", ".")) or "\\" in t or t.count("/") > slashes
            or any(p.strip() in ("", ".", "..") for p in t.split("/")[1:]))


def dump(doc):
    return json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def write_new(path, text):
    """Write `text` to `path`, which must not be there yet: created, never replaced, and nothing else written."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise Refused("%s is there already: this script never writes over a file" % os.path.basename(path))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def check_out(path):
    """An --out file this script may write: not there yet (exit 3), in a folder that is (exit 2)."""
    if os.path.lexists(path):
        raise Refused("%s is there already: this script never writes over a file" % os.path.basename(path))
    parent = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(parent):
        raise Usage("the folder for %s isn't there" % os.path.basename(path))

# ------------------------------------------------------------------ the runners


def same_ollama_name(name, model):
    n, m = (name or "").lower(), (model or "").lower()
    return n == m or n == m + ":latest" or m == n + ":latest"


def osaurus_names(name, model):
    """Whether a name in Osaurus's loaded list is `model`: its full org/repo id or its repo, in any case."""
    n, m = (name or "").lower(), (model or "").lower()
    return bool(n) and (n == m or n == m.split("/")[-1])


def loaded_models(kind, addr):
    """The models `kind` has loaded at `addr` (Ollama's /api/ps, Osaurus's /health), or None when no such runner
    answers there."""
    if kind == "ollama":
        st, data = answers(addr, "GET", "/api/ps")
        if st != 200 or not isinstance(data, dict) or not isinstance(data.get("models"), list):
            return None
        return [str(m.get("name") or m.get("model") or "?") for m in data["models"] if isinstance(m, dict)]
    st, data = answers(addr, "GET", "/health")
    if st != 200 or not isinstance(data, dict) or not isinstance(data.get("loaded"), list):
        return None
    return [str(x) for x in data["loaded"]]


def ollama_stop_commands(names):
    return "; ".join("ollama stop %s" % n for n in names)


def unload_ollama(addr, names):
    """Unload each of `names` from the Ollama at `addr` (keep_alive 0), then wait until /api/ps lists none."""
    for n in names:
        st, _ = answers(addr, "POST", "/api/generate", {"model": n, "keep_alive": 0}, timeout=60)
        if st != 200:
            raise CheckFailed("Ollama didn't unload %s (HTTP %s); unload it with: ollama stop %s" % (n, st, n))
    end = monotonic() + UNLOAD_WAIT_S
    while True:
        left = loaded_models("ollama", addr)
        if not left:
            return len(names)
        if monotonic() > end:
            raise CheckFailed("Ollama still has %d model(s) loaded; unload them with: %s"
                              % (len(left), ollama_stop_commands(left)))
        time.sleep(0.5)


def read_app_version(plists):
    """CFBundleShortVersionString of the first app bundle's Info.plist in `plists` that reads, else None."""
    for p in plists:
        try:
            with open(p, "rb") as f:
                v = plistlib.load(f).get("CFBundleShortVersionString")
        except (OSError, ValueError, plistlib.InvalidFileException, AttributeError):
            continue
        if isinstance(v, str) and re.match(r"^[0-9][0-9A-Za-z.+-]{0,40}$", v):
            return v
    return None


def _read_json(path, limit=MAX_HEADER_BYTES):
    with open(path, "rb") as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("too big")
    return json.loads(raw.decode("utf-8"))


def safetensors_names(path):
    """The tensor names in a .safetensors file's header (the 8-byte length and the JSON after it; no weights read)."""
    with open(path, "rb") as f:
        head = f.read(8)
        if len(head) != 8:
            raise ValueError("no header")
        n = struct.unpack("<Q", head)[0]
        if n > MAX_HEADER_BYTES:
            raise ValueError("header too big")
        data = json.loads(f.read(n).decode("utf-8"))
    return [k for k in data if k != "__metadata__"] if isinstance(data, dict) else []


def osaurus_folder(root, model):
    """What the model's folder in Osaurus's models folder says: the draft head (mtp entries in its weight index, or a
    dflash2/ drafter), its quantisation, its size and whether it carries an MTP tuning file. The folder's path is
    never returned."""
    unknown = {"kind": "unknown", "count": None, "source": SRC_FOLDER_MISSING}
    out = {"draft_head": unknown, "quantization": None, "size_bytes": None, "mtp_tuning_file": None}
    parts = (model or "").split("/")
    if (len(parts) != 2 or not all(MODEL_PART.match(p) and p not in (".", "..") for p in parts)
            or not isinstance(root, str) or not os.path.isabs(root)):
        return out
    folder = os.path.join(root, parts[0], parts[1])
    if not os.path.isdir(folder):
        return out
    names = None
    try:
        index = _read_json(os.path.join(folder, "model.safetensors.index.json"))
        wm = index.get("weight_map") if isinstance(index, dict) else None
        if isinstance(wm, dict):
            names = list(wm)
            total = (index.get("metadata") or {}).get("total_size") if isinstance(index.get("metadata"), dict) \
                else None
            out["size_bytes"] = _int(total)
    except (OSError, ValueError, UnicodeDecodeError):
        try:
            names = safetensors_names(os.path.join(folder, "model.safetensors"))
            out["size_bytes"] = os.path.getsize(os.path.join(folder, "model.safetensors"))
        except (OSError, ValueError, UnicodeDecodeError, struct.error):
            names = None
    try:
        cfg = _read_json(os.path.join(folder, "config.json"), 4 << 20)
        q = cfg.get("quantization") if isinstance(cfg, dict) else None
        if isinstance(q, dict):
            mode, bits, group = _token(q.get("mode")), _int(q.get("bits")), _int(q.get("group_size"))
            out["quantization"] = " ".join(x for x in (mode or ("%d-bit" % bits if bits else None),
                                                       "gs%d" % group if group else None) if x) or None
    except (OSError, ValueError, UnicodeDecodeError):
        pass
    out["mtp_tuning_file"] = os.path.isfile(os.path.join(folder, "vmlx_mtp_tuning.json"))
    drafter = os.path.isdir(os.path.join(folder, "dflash2"))
    if names is None and not drafter:
        out["draft_head"] = dict(unknown, source=SRC_FOLDER_NO_INDEX)
        return out
    n = sum(1 for k in (names or []) if "mtp" in k)
    if n:
        out["draft_head"] = {"kind": "mtp", "count": n, "source": SRC_FOLDER_MTP}
    elif drafter:
        out["draft_head"] = {"kind": "dflash2", "count": 0, "source": SRC_FOLDER_DRAFTER}
    else:
        out["draft_head"] = {"kind": "none", "count": 0, "source": SRC_FOLDER_NONE}
    return out


HF_COMMIT = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")


def _drafter_folder(text):
    """The absolute folder Osaurus's settings name as its DFlash 2 drafter (a path, a ~/ path or a file:// URL), or
    None for anything else."""
    if not isinstance(text, str) or not text.strip():
        return None
    p = text.strip()
    if p.startswith("file://"):
        p = urllib.parse.unquote(urllib.parse.urlsplit(p).path)
    if p == "~" or p.startswith("~/"):
        p = account_home() + p[1:]
    return os.path.normpath(p) if os.path.isabs(p) else None


def _first_lines(path, n=2):
    """The first `n` lines of a small text file, stripped (a line cut at 200 characters), or [] when it can't be
    read. Nothing after them is read."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return [f.readline(200).strip() for _ in range(n)]
    except (OSError, UnicodeDecodeError):
        return []


def drafter_identity(text):
    """Which drafter the DFlash 2 drafter folder Osaurus's settings name holds, read without its path ever being
    returned: {"found": whether the folder is there, "repo" and "revision": the Hugging Face repository and revision
    where the folder is a snapshot in the Hugging Face cache (models--ORG--REPO/snapshots/REVISION), else the
    revision `hf download --local-dir` recorded in the folder (the first line of
    .cache/huggingface/download/model.safetensors.metadata or config.json.metadata), "weights_sha256": the weights
    file's SHA-256 (the cache's blob it links to, or the second line of that .metadata, the file's etag, which is its
    SHA-256 for a file stored in Git LFS), "size_bytes": the weights file's size (or its index's total), and from
    config.json "architecture", "dtype" and "config_name" (_name_or_path where it reads as an org/repo id, never a
    path)}. The revision and the hash are cut to 12 characters; the .metadata's third line, a time, is never read."""
    out = {"found": False, "repo": None, "revision": None, "weights_sha256": None, "size_bytes": None,
           "architecture": None, "dtype": None, "config_name": None}
    folder = _drafter_folder(text)
    if folder is None or not os.path.isdir(folder):
        return out
    out["found"] = True
    parts = folder.split(os.sep)
    for i, p in enumerate(parts[:-2]):
        names = p[len("models--"):].split("--") if p.startswith("models--") else []
        if (len(names) == 2 and all(MODEL_PART.match(x) for x in names) and parts[i + 1] == "snapshots"
                and HF_COMMIT.fullmatch(parts[i + 2])):
            out["repo"], out["revision"] = "/".join(names), parts[i + 2][:12]
    weights = os.path.join(folder, "model.safetensors")
    try:
        blob = os.path.basename(os.readlink(weights))
        out["weights_sha256"] = blob[:12] if SHA256.fullmatch(blob) else None
    except OSError:
        pass
    meta = os.path.join(folder, ".cache", "huggingface", "download")
    for name in ("model.safetensors.metadata", "config.json.metadata"):
        lines = _first_lines(os.path.join(meta, name))
        if lines and out["revision"] is None and HF_COMMIT.fullmatch(lines[0]):
            out["revision"] = lines[0][:12]
        if name.startswith("model.") and len(lines) > 1 and out["weights_sha256"] is None and \
                SHA256.fullmatch(lines[1]):
            out["weights_sha256"] = lines[1][:12]
    try:
        out["size_bytes"] = os.path.getsize(weights) if os.path.isfile(weights) else _int(
            (_read_json(os.path.join(folder, "model.safetensors.index.json"), 4 << 20).get("metadata") or {}).get(
                "total_size"))
    except (OSError, ValueError, UnicodeDecodeError, AttributeError):
        pass
    try:
        cfg = _read_json(os.path.join(folder, "config.json"), 4 << 20)
    except (OSError, ValueError, UnicodeDecodeError):
        cfg = None
    if isinstance(cfg, dict):
        arch = cfg.get("architectures")
        out["architecture"] = _token(arch[0]) if isinstance(arch, list) and arch else None
        out["dtype"] = _token(cfg.get("dtype")) or _token(cfg.get("torch_dtype"))
        name = cfg.get("_name_or_path")
        if isinstance(name, str) and name.count("/") == 1 and MODEL_ID.fullmatch(name) and not path_like(name, 1):
            out["config_name"] = name
    return out


def free_disk_gb(path=None):
    """Whole GB (10^9 bytes) free on the volume of `path`, by default the account's home folder (where Osaurus keeps
    its SSD cache and Ollama its models unless told otherwise), as statvfs gives it: space macOS could purge isn't
    counted. None when it can't be read."""
    try:
        st = os.statvfs(path or account_home())
    except (OSError, KeyError):
        return None
    return int(st.f_bavail * st.f_frsize // 10 ** 9)


class SpeedRun(object):
    """One `run`: the checks before it, the runner's probes, the warm-up, the samples and the run file."""

    def __init__(self, a):
        self.a = a
        self.runner = a.runner
        self.model = a.model
        self.notes = []
        own = {"ollama": "--ollama-base", "osaurus": "--osaurus-base"}.get(a.runner)
        self.addr = Address(a.base or getattr(a, "%s_base" % a.runner, None),
                            "--base" if a.base or not own else own)
        self.others = {"ollama": Address(a.ollama_base, "--ollama-base"),
                       "osaurus": Address(a.osaurus_base, "--osaurus-base")}
        key = os.environ.get("OSAURUS_API_KEY", "").strip() if a.runner == "osaurus" else ""
        self.secret = key
        self.auth = {"Authorization": "Bearer %s" % key} if key else {}
        self.thinking = a.thinking_off or THINKING_DEFAULT[a.runner]
        self.sent = False               # a request has gone to the runner under test (the warm-up's, first)
        self.disk = {"start": None, "end": None}
        self.settings_read = None       # the runner's settings as probe read them

    def tag(self, msg):
        say("[%s] %s" % (self.runner_name(), msg))

    def runner_name(self):
        return self.a.runner_name if self.runner == "other" else self.runner

    def check_written(self, report, then):
        """Refuse (exit 3) a run file that would hold private text (private_in), as `report` cleans to it."""
        kinds = private_in(clean_run(report)[0], account_home(), own_names(), [self.secret] if self.secret else [],
                           with_refuse=False)
        if kinds:
            raise Refused("the run file would hold %s; %s" % (" and ".join(kinds), then))

    # -------------------------------------------------------------- before anything is sent
    def check_others(self):
        """Refuse while a runner it knows has a model loaded (or, with --unload-other, unload Ollama's): every one but
        the runner under test, told by its port on this Mac, so an Ollama or an Osaurus at --ollama-base or
        --osaurus-base is checked when the runner under test is another one of its kind at --base."""
        out = {}
        for kind in KNOWN_RUNNERS:
            addr = self.others[kind]
            if addr.key == self.addr.key:
                continue
            names = loaded_models(kind, addr)
            out[kind] = {"answered": names is not None, "unloaded": 0}
            if not names:
                continue
            if kind == "ollama":
                if self.a.unload_other:
                    self.tag("unloading %d model(s) from Ollama (keep_alive 0): %s" % (len(names), ", ".join(names)))
                    out[kind]["unloaded"] = unload_ollama(addr, names)
                    continue
                raise Refused("Ollama has %d model(s) loaded (%s), which would share the Mac's memory with the run. "
                              "Unload them first: %s (or run this again with --unload-other)"
                              % (len(names), ", ".join(names), ollama_stop_commands(names)))
            raise Refused("Osaurus has %s loaded, which would share the Mac's memory with the run. Osaurus has no "
                          "unload request%s: wait until it unloads the model by itself (after the idle time in "
                          "Osaurus's server settings) or quit Osaurus, then run this again"
                          % (", ".join(names), " (so --unload-other can't do it)" if self.a.unload_other else ""))
        return out

    # -------------------------------------------------------------- the runner under test
    def probe(self):
        if self.runner == "ollama":
            return self.probe_ollama()
        if self.runner == "osaurus":
            return self.probe_osaurus()
        return {"name": self.a.runner_name, "version": self.a.runner_version,
                "version_source": "declared" if self.a.runner_version else None}, \
            {"id": self.model, "source": None}, self.declared_head(None), None

    def declared_head(self, seen):
        """The draft head seen, or the one --draft-head declares when none could be seen."""
        if seen and seen["kind"] != "unknown":
            if self.a.draft_head and self.a.draft_head != seen["kind"]:
                self.notes.append(NOTE_DECLARED_HEAD % (self.a.draft_head, seen["kind"]))
            return seen
        if self.a.draft_head:
            return {"kind": self.a.draft_head, "count": None, "source": SRC_DECLARED_HEAD}
        return seen or {"kind": "unknown", "count": None, "source": SRC_NOT_VISIBLE}

    def probe_ollama(self):
        addr = self.addr
        st, v = answers(addr, "GET", "/api/version")
        if st != 200 or not isinstance(v, dict):
            raise CheckFailed("no Ollama answers at the address given (GET /api/version: %s)"
                              % ("nothing listening" if st is None else "HTTP %s" % st))
        version = _version(v.get("version"))
        names = loaded_models("ollama", addr) or []
        busy = [n for n in names if not same_ollama_name(n, self.model)]
        if busy:
            raise Refused("the Ollama under test has %d other model(s) loaded (%s), which would share the Mac's "
                          "memory with the run. Unload them first: %s"
                          % (len(busy), ", ".join(busy), ollama_stop_commands(busy)))
        st, show = answers(addr, "POST", "/api/show", {"model": self.model, "verbose": True}, timeout=SHOW_TIMEOUT_S)
        if st == 404:
            raise CheckFailed("Ollama has no model %s: pull it first (ollama pull %s)" % (self.model, self.model))
        if st != 200 or not isinstance(show, dict):
            raise CheckFailed("Ollama didn't describe %s (POST /api/show: HTTP %s)" % (self.model, st))
        if show.get("remote_host") or show.get("remote_model"):
            raise Refused("%s is a cloud model: Ollama runs it off this Mac, so this script doesn't measure it"
                          % self.model)
        details = show.get("details") if isinstance(show.get("details"), dict) else {}
        info = show.get("model_info") if isinstance(show.get("model_info"), dict) else {}
        tensors = show.get("tensors")
        if isinstance(tensors, list):
            tnames = [t.get("name") or "" for t in tensors if isinstance(t, dict)]
            mtp = sum(1 for n in tnames if "mtp" in n)                   # the original's rule
            draft = sum(1 for n in tnames if n.startswith("draft."))
            # Ollama loads a separate drafter (a DFlash 2 tag's draft.* tensors) ahead of the model's inline MTP
            # head, which such a tag also carries: the drafter is what it decodes with
            if draft or "dflash2" in self.model.lower():
                head = {"kind": "dflash2", "count": draft, "source": SRC_OLLAMA_DRAFT if draft else SRC_OLLAMA_NAME}
                if mtp:
                    head["unused_mtp"] = mtp
                    self.notes.append(NOTE_UNUSED_MTP % mtp)
            elif mtp:
                head = {"kind": "mtp", "count": mtp, "source": SRC_OLLAMA_MTP}
            else:
                head = {"kind": "none", "count": 0, "source": SRC_OLLAMA_NONE}
        else:
            head = {"kind": "unknown", "count": None, "source": SRC_OLLAMA_NO_TENSORS}
        thinking = show.get("thinking") if isinstance(show.get("thinking"), dict) else {}
        values = thinking.get("values") if isinstance(thinking.get("values"), list) else None
        if values is not None and False not in values:
            self.notes.append(NOTE_NO_THINKING_OFF)
        size = digest = None
        st, tags = answers(addr, "GET", "/api/tags")
        for m in (tags.get("models") if isinstance(tags, dict) and isinstance(tags.get("models"), list) else []):
            if isinstance(m, dict) and same_ollama_name(m.get("name") or m.get("model"), self.model):
                size = _int(m.get("size"))
                digest = (_str(m.get("digest"), 80) or "").lower()
                digest = digest[7:] if digest.startswith("sha256:") else digest
                digest = digest[:12] if DIGEST.fullmatch(digest[:12]) else None
                break
        model = {"id": self.model, "quantization": _token(details.get("quantization_level")),
                 "parameter_size": _token(details.get("parameter_size")), "format": _token(details.get("format")),
                 "architecture": _token(info.get("general.architecture")), "engine": _token(details.get("runner")),
                 "size_bytes": size, "digest": digest,
                 "thinking_values": [x for x in values if isinstance(x, bool) or _token(x)] if values is not None
                 else None, "source": SRC_MODEL_OLLAMA}
        source = "api" if version else None
        if not version and self.a.runner_version:
            version, source = self.a.runner_version, "declared"
        return {"name": "ollama", "version": version, "version_source": source}, model, \
            self.declared_head(head), None

    def probe_osaurus(self):
        addr = self.addr
        st, h = answers(addr, "GET", "/health")
        if st != 200 or not isinstance(h, dict) or "loaded" not in h:
            raise CheckFailed("no Osaurus answers at the address given (GET /health: %s)"
                              % ("nothing listening" if st is None else "HTTP %s" % st))
        busy = {"chat_active": _int(h.get("chat_active")) or 0, "http_inflight": _int(h.get("http_inflight")) or 0,
                "inflight": sum(v for v in (h.get("inflight") or {}).values() if _int(v))
                if isinstance(h.get("inflight"), dict) else 0}
        dist = h.get("distillation") if isinstance(h.get("distillation"), dict) else {}
        busy["distillation"] = bool(dist.get("active")) or bool(_int(dist.get("queued")))
        if any(busy.values()):
            self.notes.append(NOTE_BUSY)
            self.tag("note: Osaurus is busy with something else (%s); the samples may be slower"
                     % ", ".join(k.replace("_", " ") for k, v in sorted(busy.items()) if v))
        version = _version(read_app_version(OSAURUS_APP_PLISTS))
        source = "the app bundle" if version else None
        if not version and self.a.runner_version:
            version, source = self.a.runner_version, "declared"
        settings = {"readable": False, "mtp_mode": None, "drafter_folder_set": None, "stream_interval": None,
                    "ssd_cache": None, "drafter": None}
        st, s = answers(addr, "GET", "/admin/runtime-settings", headers=self.auth)
        doc = s.get("settings") if st == 200 and isinstance(s, dict) else None
        if isinstance(doc, dict):
            mtp = doc.get("mtp") if isinstance(doc.get("mtp"), dict) else {}
            gen = doc.get("generation") if isinstance(doc.get("generation"), dict) else {}
            cache = doc.get("cache") if isinstance(doc.get("cache"), dict) else {}
            disk = cache.get("blockDisk") if isinstance(cache.get("blockDisk"), dict) else {}
            mode = mtp.get("mode")
            drafter = mtp.get("dflash2DrafterPath")
            settings = {"readable": True,
                        "mtp_mode": mode if mode in OSAURUS_MTP_MODES else ("other" if mode is not None else None),
                        "drafter_folder_set": bool(drafter),
                        "stream_interval": _int(gen.get("streamInterval")),
                        # the SSD cache (Disk Cache): cache.blockDisk.enabled
                        "ssd_cache": disk.get("enabled") if isinstance(disk.get("enabled"), bool) else None,
                        # which drafter the folder holds, never the folder's path
                        "drafter": drafter_identity(drafter) if drafter else None}
            if (settings["stream_interval"] or 1) > 1:
                self.notes.append(NOTE_GROUPED % settings["stream_interval"])
        scan = h.get("local_model_scan") if isinstance(h.get("local_model_scan"), dict) else {}
        folder = osaurus_folder(scan.get("root"), self.model)
        model = {"id": self.model, "quantization": folder["quantization"], "size_bytes": folder["size_bytes"],
                 "mtp_tuning_file": folder["mtp_tuning_file"],
                 "source": SRC_MODEL_FOLDER if folder["draft_head"]["kind"] != "unknown" else None}
        self.osaurus_busy = busy
        return {"name": "osaurus", "version": version, "version_source": source}, model, \
            self.declared_head(folder["draft_head"]), settings

    # -------------------------------------------------------------- after the warm-up
    def after_warm_up(self, model, head):
        """What the runner says once the model is loaded: Osaurus's draft strategy (and that it ran the model
        itself), Ollama's engine and context. Returns (speculative, head)."""
        declared = self.a.speculative
        if self.runner == "ollama":
            st, ps = answers(self.addr, "GET", "/api/ps")
            for m in (ps.get("models") if isinstance(ps, dict) and isinstance(ps.get("models"), list) else []):
                if isinstance(m, dict) and same_ollama_name(m.get("name") or m.get("model"), self.model):
                    det = m.get("details") if isinstance(m.get("details"), dict) else {}
                    model["engine"] = model.get("engine") or _str(m.get("runner"), 40) or _str(det.get("runner"), 40)
                    model["context_length"] = _int(m.get("context_length"))
            value = {"mtp": "on", "dflash2": "on", "none": "off"}.get(head["kind"], "unknown")
            spec = {"value": value, "source": SRC_SPEC_OLLAMA, "strategy": None, "depth": None, "declared": declared}
            if value == "unknown" and declared:
                spec.update(value=declared, source=SRC_SPEC_DECLARED)
            elif declared and declared != value:
                self.notes.append(NOTE_SPEC_OLLAMA % (declared, value))
            return spec, head
        if self.runner == "osaurus":
            st, h = answers(self.addr, "GET", "/health")
            loaded = h.get("loaded") if isinstance(h, dict) and isinstance(h.get("loaded"), list) else []
            mine = [str(n) for n in loaded if osaurus_names(str(n), self.model)]
            if not mine:
                raise CheckFailed("after the warm-up Osaurus doesn't list %s among its loaded models, so it didn't run "
                                  "the model itself (a model id with a provider's prefix, such as ollama/, is passed "
                                  "on to that provider). Give the model's own org/repo id" % self.model)
            row = {}
            for r in (h.get("resident_models") if isinstance(h.get("resident_models"), list) else []):
                if isinstance(r, dict) and str(r.get("name")) in mine:
                    row = r
                    break
            strategy = _str(row.get("draft_strategy"), 60)
            strategy = strategy if strategy and STRATEGY.fullmatch(strategy) else None
            depth = _int(row.get("native_mtp_depth"))
            if strategy:
                value = "off" if strategy in OSAURUS_PLAIN_STRATEGIES else "on"
                spec = {"value": value, "source": SRC_SPEC_HEALTH, "strategy": strategy, "depth": depth,
                        "declared": declared}
                if declared and declared != value:
                    self.notes.append(NOTE_SPEC_OSAURUS % (declared, value))
                return spec, (self.osaurus_draft(strategy, head) if value == "on" else head)
            return ({"value": declared or "unknown", "source": SRC_SPEC_DECLARED if declared else
                     SRC_SPEC_UNREPORTED, "strategy": None, "depth": None, "declared": declared}, head)
        return ({"value": declared, "source": SRC_SPEC_DECLARED, "strategy": None, "depth": None,
                 "declared": declared}, head)

    def osaurus_draft(self, strategy, head):
        """The draft Osaurus decodes with, by the strategy its /health names: native_mtp the model's own MTP head,
        dflash2 a DFlash 2 drafter (which takes the head's place), and any other another drafter, recorded as
        "other" with its strategy. What the model's folder showed stays when it is the same kind."""
        if strategy.startswith("native_mtp"):
            return head if head["kind"] == "mtp" else {"kind": "mtp", "count": None, "source": SRC_HEALTH_MTP}
        if strategy.startswith("dflash2"):
            if head["kind"] == "dflash2":
                return head
            if head["kind"] == "mtp":
                self.notes.append(NOTE_DRAFTER_REPLACES)
            return {"kind": "dflash2", "count": None, "source": SRC_HEALTH_DFLASH2}
        return {"kind": "other", "count": None, "source": SRC_HEALTH_OTHER, "strategy": strategy}

    # -------------------------------------------------------------- after the warm-up: sizing, and a draft's warm-up
    def calibrate(self, thoughts):
        """The Sizing every prompt of the run is made by: two calibration prompts (CALIBRATION_CHARS characters,
        CALIBRATION_TOKENS tokens of answer each) and the runner's own prompt_tokens for each. Without both counts,
        or with counts that don't grow with the prompt, the prompts are sized by CHARS_PER_TOKEN_GUESS, with a note."""
        points = []
        for i, chars in enumerate(CALIBRATION_CHARS):
            prompt = prompt_of_length(chars, "size%d-%s" % (i, uuid.uuid4()))
            try:
                _start, seen = send(self.addr, chat_request(self.model, prompt, CALIBRATION_TOKENS, self.thinking),
                                    self.auth)
            except (SampleError, OSError, http.client.HTTPException) as e:
                self.tag("note: a calibration request failed: %s" % _why(e))
                break
            thoughts["reasoning_deltas"] += seen["reasoning_deltas"]
            if seen["usage"] is None:
                self.tag("note: a calibration request's answer had no usage block")
                break
            points.append((len(prompt), seen["usage"][0]))
        sizing = Sizing(points)
        if sizing.calibrated:
            self.tag("prompt sizing: %s characters were %s tokens" % (
                " and ".join(str(c) for c, _t in points), " and ".join(str(t) for _c, t in points)))
        else:
            self.notes.append(NOTE_UNCALIBRATED % CHARS_PER_TOKEN_GUESS)
            self.tag("note: %s" % self.notes[-1])
        return sizing

    def draft_warm_up(self, spec, sizing, size, thoughts):
        """For a runner that drafts (speculative decoding on), warm-up requests at `size` with the samples'
        --max-tokens until their decode rate has settled (draft_settled; at most DRAFT_WARMUP_MAX requests), so a
        draft that deepens over requests has settled before any sample counts. One that doesn't (off) gets none,
        and one whose drafting isn't known (unknown) none either, with a note, and drafting null in the run file.
        Returns what was done, for the run file."""
        value = spec.get("value")
        out = {"drafting": True if value == "on" else False if value == "off" else None, "requests": 0,
               "decode_tps": [], "settled": None}
        if out["drafting"] is None:
            self.notes.append(NOTE_DRAFT_UNKNOWN)
            self.tag("note: %s" % NOTE_DRAFT_UNKNOWN)
        if not out["drafting"]:
            return out
        self.tag("draft warm-up: the runner drafts, so requests of %d tokens come first, until its decode rate "
                 "settles" % self.a.max_tokens)
        rates, done = [], False
        while len(rates) < DRAFT_WARMUP_MAX and not done:
            prompt = make_prompt(size, "warm%d-%s" % (len(rates), uuid.uuid4()), sizing)
            try:
                s = sample(self.addr, chat_request(self.model, prompt, self.a.max_tokens, self.thinking), self.auth)
            except (SampleError, OSError, http.client.HTTPException) as e:
                raise CheckFailed("a draft warm-up request failed: %s" % _why(e))
            thoughts["reasoning_deltas"] += s["reasoning_deltas"]
            rates.append(s["decode_tps"])
            done = draft_settled(rates)
        out.update(requests=len(rates), decode_tps=[_r(x) for x in rates], settled=done)
        self.tag("draft warm-up: %d requests, decode %s tok/s: %s" % (
            len(rates), ", ".join("%.1f" % x for x in rates), "settled" if done else "not settled"))
        if not done:
            self.notes.append(NOTE_DRAFT_UNSETTLED % len(rates))
            self.tag("note: %s" % self.notes[-1])
        return out

    # -------------------------------------------------------------- the run
    def check_disk(self, free):
        """Refuse (exit 3) a run on a Mac with less free disk than DISK_FREE_FLOOR_GB, and note less than
        DISK_FREE_WARN_GB. A free space that can't be read is neither."""
        if free is None:
            return
        if free < DISK_FREE_FLOOR_GB:
            raise Refused("this Mac has %d GB of free disk, under the %d GB a run needs before it starts: macOS is "
                          "freeing space and swapping at that point, which disturbs a run, and a runner's caches need "
                          "room as well (Osaurus's SSD cache can take 30%% of the free space). Free some disk and run "
                          "this again; nothing was sent" % (free, DISK_FREE_FLOOR_GB))
        if free < DISK_FREE_WARN_GB:
            self.notes.append(NOTE_DISK_LOW % (free, DISK_FREE_WARN_GB))
            self.tag("note: %s" % self.notes[-1])

    def closing_disk_note(self, disk, settings):
        """For an Osaurus run whose SSD cache isn't off: the note to record when free disk fell by DISK_FELL_GB or
        more (None otherwise), and the line printed last, saying how to clear that cache: CLEAR_SSD_CACHE_ROSE when
        free disk rose during the run, CLEAR_SSD_CACHE otherwise (fell, stayed the same, or wasn't read)."""
        if self.runner != "osaurus" or (settings or {}).get("ssd_cache") is False:
            return None, None
        start, end = disk.get("start"), disk.get("end")
        fell = start - end if _int(start) is not None and _int(end) is not None else None
        note = NOTE_DISK_FELL % fell if fell is not None and fell >= DISK_FELL_GB else None
        line = CLEAR_SSD_CACHE_ROSE if fell is not None and fell < 0 else CLEAR_SSD_CACHE
        return note, line % ("-" if start is None else start, "-" if end is None else end)

    def go(self):
        """The run (_go). One that fails after the runner answered its warm-up still ends with the line on Osaurus's
        SSD cache (closing_disk_note), since the prompts it sent after that may be cached on disk; one refused
        before that, or whose warm-up failed, doesn't."""
        try:
            return self._go()
        except BaseException:
            if self.sent:
                if self.disk["end"] is None:
                    self.disk["end"] = free_disk_gb()
                closing = self.closing_disk_note(self.disk, self.settings_read)[1]
                if closing:
                    self.tag("note: %s" % closing)
            raise

    def _go(self):
        a = self.a
        check_out(a.out)
        machine = read_machine()
        disk = self.disk = {"start": free_disk_gb(), "end": None}
        self.check_disk(disk["start"])
        sizes = tuple(a.sizes) if a.sizes else default_sizes(machine.get("memory_gb"))
        if machine["power_source"] != "ac" or machine["low_power_mode"] is not False:
            self.tag("note: the Mac is on %s power%s; combine will call such a pair not comparable"
                     % (machine["power_source"], " with Low Power Mode on" if machine["low_power_mode"] else
                        "" if machine["low_power_mode"] is False else ", Low Power Mode unknown"))
        others = self.check_others()
        runner, model, head, settings = self.probe()
        self.settings_read = settings
        request = {"endpoint": CHAT_PATH, "temperature": 0, "presence_penalty": 0, "frequency_penalty": 0,
                   "stream_usage": True, "thinking_off": self.thinking,
                   "thinking_fields": copy.deepcopy(THINKING_OFF[self.thinking])}
        repeat_max = repeat_tokens(a.max_tokens)
        run_settings = {"prompt_tokens": list(sizes), "prompt_tokens_from": "--prompt-tokens" if a.sizes else
                        "the Mac's memory", "runs": a.runs, "max_tokens": a.max_tokens, "prompt": PROMPT_KIND,
                        "repeat_max_tokens": repeat_max}
        # what the file will hold of the Mac, the runner and the model is known now: checked before anything is
        # measured, so a name there costs no run
        self.check_written({"contract": CONTRACT, "version": SCRIPT_VERSION, "machine": machine, "runner": runner,
                            "model": model, "draft_head": head, "runner_settings": settings, "other_runners": others,
                            "request": request, "settings": run_settings, "disk_free_gb": disk, "notes": self.notes},
                           "refused before anything was measured")
        self.tag("draft head: %s (%s)" % (head["kind"], head["source"]))
        self.tag("thinking off with: %s" % self.thinking)
        self.tag("warm-up (model load excluded from samples)...")
        thoughts = {"reasoning_deltas": 0, "reasoning_tokens": None}
        t = monotonic()
        try:
            warm = sample(self.addr, chat_request(self.model, WARMUP_PROMPT, WARMUP_TOKENS, self.thinking), self.auth)
        except KeyNeeded as e:
            if self.runner != "osaurus":            # OSAURUS_API_KEY goes to Osaurus only
                raise CheckFailed("%s asks for an access key (%s), and this script sends a key only to Osaurus "
                                  "(OSAURUS_API_KEY)" % (self.runner_name(), e))
            raise CheckFailed("%s asks for an access key (%s). Osaurus does once it is exposed to the network, as "
                              "pairing a phone does: set OSAURUS_API_KEY to a key made in Osaurus and run this again"
                              % (self.runner_name(), e))
        except (SampleError, OSError, http.client.HTTPException) as e:
            raise CheckFailed("the warm-up request failed: %s" % _why(e))
        warm_s = monotonic() - t
        self.sent = True              # the runner answered: from here on its prompts may be cached
        thoughts["reasoning_deltas"] += warm["reasoning_deltas"]
        spec, head = self.after_warm_up(model, head)
        self.tag("speculative decoding: %s (%s)" % (spec["value"], spec["source"]))
        sizing = self.calibrate(thoughts)
        draft = self.draft_warm_up(spec, sizing, min(sizes), thoughts)
        results, failed_total = [], 0
        for size in sizes:
            unc, cac, failed = [], [], 0
            for run in range(a.runs):
                prompt = make_prompt(size, "run%d-%s" % (run, uuid.uuid4()), sizing)
                try:
                    s1 = sample(self.addr, chat_request(self.model, prompt, a.max_tokens, self.thinking), self.auth)
                    s2 = sample(self.addr, chat_request(self.model, prompt, repeat_max, self.thinking), self.auth)
                except (SampleError, OSError, http.client.HTTPException) as e:   # reported, and the run goes on
                    say("  size %d run %d failed: %s" % (size, run + 1, _why(e)))
                    failed += 1
                    continue
                unc.append(s1)
                cac.append(s2)
                between = decode_between(s1, s2)
                say("  size %d run %d: %d prompt tokens, uncached TTFT %.0f ms -> cached %.0f ms, decode %s tok/s "
                    "(first to last delta %.1f; %d tokens in %d deltas)%s%s"
                    % (size, run + 1, s1["prompt_tokens"], s1["ttft_ms"], s2["ttft_ms"],
                       "-" if between is None else "%.1f" % between, s1["decode_tps"], s1["completion_tokens"],
                       s1["content_deltas"] + s1["reasoning_deltas"],
                       ", %d reasoning deltas" % (s1["reasoning_deltas"] + s2["reasoning_deltas"])
                       if s1["reasoning_deltas"] + s2["reasoning_deltas"] else "",
                       "; the runner's own figure %.1f tok/s" % s1["runner_tps"] if s1.get("runner_tps") else ""))
            failed_total += failed
            r = size_result(size, unc, cac, failed, a.max_tokens, repeat_max)
            thoughts["reasoning_deltas"] += r["reasoning_deltas"]
            if r["reasoning_tokens"] is not None:
                thoughts["reasoning_tokens"] = (thoughts["reasoning_tokens"] or 0) + r["reasoning_tokens"]
            notes = spread_notes(r)
            if r["repeat_in_hold"]:
                held = NOTE_REPEAT_MAYBE_IN_HOLD if hold_unsure(r) else NOTE_REPEAT_IN_HOLD
                notes.append(held % (size, repeat_max))
            rising = rising_at(r) if draft["drafting"] is not False else None
            if rising is not None:
                notes.append(NOTE_DECODE_RISING % (size, pct(rising)))
            for note in notes:
                self.notes.append(note)
                self.tag("note: %s" % note)
            results.append(r)
        if not any(r["runs_done"] for r in results):
            raise CheckFailed("no run gave a measurement; nothing written")
        # decode that rose in request order after the draft warm-up: a pair's warning (decode_rises); the rise within
        # a size's runs is the note above
        for rise in decode_rises({"speculative": spec, "draft_warmup": draft, "settings": run_settings,
                                  "results": results}):
            if rise[0] != "runs":
                self.tag("note: %s" % rise_text("this run", rise))
        machine["thermal_state_end"] = read_thermal()
        disk["end"] = free_disk_gb()
        fell, closing = self.closing_disk_note(disk, settings)
        if fell:
            self.notes.append(fell)
        thoughts["warmup_reasoning_deltas"] = warm["reasoning_deltas"]
        thoughts["seen"] = bool(thoughts["reasoning_deltas"] or thoughts["reasoning_tokens"])
        if thoughts["seen"]:
            self.tag("note: the model thought anyway (%d reasoning deltas, %d reasoning tokens in the usage blocks): "
                     "combine will call such a pair not comparable"
                     % (thoughts["reasoning_deltas"], thoughts["reasoning_tokens"] or 0))
        report = {"contract": CONTRACT, "version": SCRIPT_VERSION, "date": utc_date(), "script_sha256": SCRIPT_SHA256,
                  "machine": machine, "runner": runner, "model": model, "draft_head": head, "speculative": spec,
                  "runner_settings": settings, "other_runners": others, "request": request,
                  "settings": run_settings, "warmup_seconds": _r(warm_s), "prompt_sizing": sizing.record(),
                  "draft_warmup": draft, "thinking": thoughts, "disk_free_gb": disk, "results": results,
                  "notes": self.notes}
        if self.runner == "osaurus":
            report["runner_busy_at_start"] = self.osaurus_busy
        report, left = clean_run(report)               # what combine takes, and nothing else
        if left:
            self.tag("note: %d value(s) a runner reported weren't of the kind this script writes, and were left out"
                     % left)
        self.check_written(report, "not written")
        write_new(a.out, dump(report))
        say("wrote %s" % os.path.basename(a.out))
        if closing:
            self.tag("note: %s" % closing)
        if failed_total:
            say("failed: %d run(s) gave no measurement; the file says which sizes" % failed_total)
            return 1
        return 0


def _why(e):
    return str(e) if isinstance(e, SampleError) else "%s%s" % (type(e).__name__, (": %s" % e) if str(e) else "")

# ------------------------------------------------------------------ the pair


MAX_DEPTH = 32                # a run file nests 6 deep and a pair 8; a deeper file isn't one of this script's


def _depth(doc):
    """How deep a JSON value nests (a number or a string is 1)."""
    most, stack = 0, [(doc, 1)]
    while stack:
        v, d = stack.pop()
        most = max(most, d)
        if isinstance(v, dict):
            stack.extend((x, d + 1) for x in v.values())
        elif isinstance(v, list):
            stack.extend((x, d + 1) for x in v)
    return most


def load_run(path):
    """A run or pair file's name and its JSON, or CheckFailed."""
    name = os.path.basename(str(path))
    try:
        with open(str(path), "r", encoding="utf-8") as f:
            doc = json.loads(f.read())
    except (OSError, ValueError, RecursionError) as e:
        raise CheckFailed("%s can't be read as JSON (%s)" % (name, type(e).__name__))
    if _depth(doc) > MAX_DEPTH:
        raise CheckFailed("%s nests deeper than a file of this script (%d levels at most)" % (name, MAX_DEPTH))
    return name, doc


def check_run(name, doc):
    if not isinstance(doc, dict) or doc.get("contract") != CONTRACT:
        raise CheckFailed("%s isn't a run file of this script (contract %s)"
                          % (name, json.dumps(doc.get("contract") if isinstance(doc, dict) else None)))
    v = doc.get("version")
    if not isinstance(v, int) or isinstance(v, bool) or v != SCRIPT_VERSION:
        raise CheckFailed("%s is version %s of the run file, not %d" % (name, json.dumps(v), SCRIPT_VERSION))
    if not isinstance(doc.get("results"), list) or not isinstance(doc.get("settings"), dict):
        raise CheckFailed("%s holds no results" % name)


# ------------------------------------------------------------------ what a run file may hold
# Each field `run` writes, with the kind of value it writes there (None, a field it leaves empty, is taken
# everywhere). combine copies a run into the pair through this and nothing else: a field that isn't here, or a value
# of another kind, is left out and counted, so no text a file was given beside what `run` writes rides along.


def _is_int(v):
    return v is None or _int(v) is not None


def _is_num(v):
    return v is None or _num(v)


def _is_bool(v):
    return v is None or isinstance(v, bool)


def _is_text(v):
    return v is None or isinstance(v, str)


def _one_of(*values):
    """A field that holds one of `values`, this script's own words (FIXED_WORDS collects them)."""
    def check(v):
        return v is None or (isinstance(v, str) and v in values)
    check.words = values
    return check


def _written(rx):
    return lambda v: v is None or (isinstance(v, str) and rx.fullmatch(v) is not None)


def _model_id(v):
    return v is None or (isinstance(v, str) and (MODEL_ID.fullmatch(v) is not None or HF_TAG.fullmatch(v) is not None))


def _thinking_fields(v):
    return v is None or any(v == f for f in THINKING_OFF.values())


def _thinking_value(v):
    return isinstance(v, bool) or _token(v) is not None


_STAT = {"median": _is_num, "samples": ("list", _is_num)}
_PER_REQUEST = {"uncached": ("list", _is_int), "cached": ("list", _is_int)}
_PER_REQUEST_NUM = {"uncached": ("list", _is_num), "cached": ("list", _is_num)}
RUN_FIELDS = {
    "contract": _one_of(CONTRACT), "version": _is_int, "date": _written(DATE), "script_sha256": _written(SHA256),
    "machine": {"model": _written(MAC_MODEL), "chip": _written(CHIP), "memory_gb": _is_int, "macos": _written(MACOS),
                "power_source": _one_of("ac", "battery", "ups", "unknown"), "low_power_mode": _is_bool,
                "pmset_powermode": _is_int, "thermal_state": _one_of(*THERMAL_STATES.values(), "unknown"),
                "thermal_state_end": _one_of(*THERMAL_STATES.values(), "unknown")},
    "runner": {"name": _written(RUNNER_NAME), "version": _written(VERSION_TEXT), "version_source": _one_of(
        *VERSION_SOURCES)},
    "model": {"id": _model_id, "quantization": _written(TOKEN), "parameter_size": _written(TOKEN),
              "format": _written(TOKEN), "architecture": _written(TOKEN), "engine": _written(TOKEN),
              "size_bytes": _is_int, "digest": _written(DIGEST), "thinking_values": ("list", _thinking_value),
              "source": _one_of(*SOURCES), "context_length": _is_int, "mtp_tuning_file": _is_bool},
    "draft_head": {"kind": _one_of(*HEAD_KINDS), "count": _is_int, "source": _one_of(*SOURCES),
                   "unused_mtp": _is_int, "strategy": _written(STRATEGY)},
    "speculative": {"value": _one_of(*SPECULATIVE), "source": _one_of(*SOURCES), "strategy": _written(STRATEGY),
                    "depth": _is_int, "declared": _one_of(*SPECULATIVE)},
    "runner_settings": {"readable": _is_bool, "mtp_mode": _one_of(*(OSAURUS_MTP_MODES + ("other",))),
                        "drafter_folder_set": _is_bool, "stream_interval": _is_int, "ssd_cache": _is_bool,
                        "drafter": {"found": _is_bool, "repo": _model_id, "revision": _written(DIGEST),
                                    "weights_sha256": _written(DIGEST), "size_bytes": _is_int,
                                    "architecture": _written(TOKEN), "dtype": _written(TOKEN),
                                    "config_name": _model_id}},
    "other_runners": ("map", KNOWN_RUNNERS, {"answered": _is_bool, "unloaded": _is_int}),
    "request": {"endpoint": _one_of(CHAT_PATH), "temperature": _is_num, "presence_penalty": _is_num,
                "frequency_penalty": _is_num, "stream_usage": _is_bool, "thinking_off": _one_of(*THINKING_OFF),
                "thinking_fields": _thinking_fields},
    "settings": {"prompt_tokens": ("list", _is_int), "prompt_tokens_from": _one_of(*SIZES_FROM), "runs": _is_int,
                 "max_tokens": _is_int, "prompt": _one_of(PROMPT_KIND), "repeat_max_tokens": _is_int},
    "warmup_seconds": _is_num,
    "prompt_sizing": {"calibrated": _is_bool, "chars": ("list", _is_int), "tokens": ("list", _is_int)},
    "draft_warmup": {"drafting": _is_bool, "requests": _is_int, "decode_tps": ("list", _is_num), "settled": _is_bool},
    "thinking": {"reasoning_deltas": _is_int, "reasoning_tokens": _is_int, "warmup_reasoning_deltas": _is_int,
                 "seen": _is_bool},
    "disk_free_gb": {"start": _is_int, "end": _is_int},
    "results": ("list", {"target_prompt_tokens": _is_int, "actual_prompt_tokens": ("list", _is_int),
                         "uncached": {"ttft_ms": _STAT, "decode_tps": _STAT, "prefill_tps": _STAT},
                         "cached_ttft_ms": _STAT, "decode_diff_tps": _STAT, "runner_tps": _STAT,
                         "span_ms": _PER_REQUEST_NUM,
                         "completion_tokens": _PER_REQUEST, "cached_tokens": _PER_REQUEST,
                         "deltas": _PER_REQUEST, "content_deltas": _is_int, "reasoning_deltas": _is_int,
                         "early_deltas_ms": {"uncached": ("list", ("list", _is_num)),
                                             "cached": ("list", ("list", _is_num))},
                         "reasoning_tokens": _is_int, "repeat_in_hold": _is_int,
                         "short_answers": _is_int, "runs_done": _is_int, "runs_failed": _is_int}),
    "notes": ("notes",),
    "runner_busy_at_start": {"chat_active": _is_int, "http_inflight": _is_int, "inflight": _is_int,
                             "distillation": _is_bool},
}


def known_note(note):
    """Whether `note` is in the words a run writes its notes in (NOTES)."""
    return isinstance(note, str) and any(p.fullmatch(note) for p in NOTE_PATTERNS)


def _clean(value, spec):
    """(value as RUN_FIELDS' `spec` takes it, how many fields and values were left out)."""
    if callable(spec):
        return (value, 0) if spec(value) else (None, 1)
    if value is None:
        return None, 0
    if isinstance(spec, dict) or spec[0] == "map":
        keys, inner = (spec, None) if isinstance(spec, dict) else (spec[1], spec[2])
        if not isinstance(value, dict):
            return None, 1
        out, left = {}, 0
        for k, v in value.items():
            if k not in keys:
                left += 1
                continue
            out[k], n = _clean(v, keys[k] if inner is None else inner)
            left += n
        return out, left
    if not isinstance(value, list):
        return None, 1
    if spec[0] == "notes":
        kept = [n for n in value if known_note(n)]
        return kept, len(value) - len(kept)
    out, left = [], 0
    for v in value:
        c, n = _clean(v, spec[1])
        out.append(c)
        left += n
    return out, left


def clean_run(doc):
    """(the run file as `run` writes one, how many fields and values were left out)."""
    return _clean(doc, RUN_FIELDS)


VERDICTS = ("faster", "about as fast", "slower", "not comparable", "no data", "reported, not judged")
_SIDES = {"first": _is_num, "second": _is_num, "ratio": _is_num, "verdict": _one_of(*VERDICTS)}
_OVERALL = {"ratio": _is_num, "sizes": _is_int, "verdict": _one_of(*VERDICTS),
            "not_comparable_because": ("list", _one_of(*CHECKS))}
# Each field combine writes in a pair, as RUN_FIELDS does for a run: table prints a pair cleaned through it.
PAIR_FIELDS = {
    "contract": _one_of(PAIR_CONTRACT), "version": _is_int, "tolerance": _is_num, "first": RUN_FIELDS,
    "second": RUN_FIELDS,
    "checks": ("list", {"check": _one_of(*CHECKS), "held": _is_bool, "detail": _is_text,
                        "affects": ("list", _one_of(*MEASURES))}),
    "warnings": ("list", _is_text), "left_out": {"first": _is_int, "second": _is_int},
    "comparable": {m: _is_bool for m in MEASURES}, "verdict": _one_of("comparable", "not comparable"),
    "results": {"by_size": ("list", {"target_prompt_tokens": _is_int,
                                     "actual_prompt_tokens": {"first": _is_num, "second": _is_num},
                                     "decode_by": _one_of(BY_TWO_ANSWERS, FIRST_TO_LAST),
                                     "decode": _SIDES, "prefill": _SIDES, "ttft_ms": _SIDES,
                                     "cached_ttft_ms": _SIDES}),
                "overall": {m: _OVERALL for m in MEASURES}},
    "same_weights_declared": _one_of("yes", "no"),
    "planned_prefill_only": _one_of(*MATCHED_PAIRS),
}


def clean_pair(doc):
    """(the pair file as combine writes one, how many fields and values were left out)."""
    return _clean(doc, PAIR_FIELDS)


def _vocabulary(spec, keys, words):
    """The field names and the fixed words (_one_of's) of a RUN_FIELDS-style spec, into `keys` and `words`."""
    if isinstance(spec, dict):
        for k, v in spec.items():
            keys.add(k)
            _vocabulary(v, keys, words)
    elif isinstance(spec, tuple) and spec[0] == "map":
        keys.update(spec[1])
        _vocabulary(spec[2], keys, words)
    elif isinstance(spec, tuple) and spec[0] == "list":
        _vocabulary(spec[1], keys, words)
    elif callable(spec):
        words.update(getattr(spec, "words", ()))


# What a name is never looked for in (name_text): this script's own field names, the request fields it sends for
# thinking off, and the words it writes itself (the sources, the settings, the kinds, the checks and verdicts, and
# the runners' own names).
FIELD_NAMES, FIXED_WORDS = set(), set(RUNNERS)
_vocabulary(PAIR_FIELDS, FIELD_NAMES, FIXED_WORDS)
for _fields in THINKING_OFF.values():
    _vocabulary(_fields, FIELD_NAMES, FIXED_WORDS)
    FIXED_WORDS.update(_strings(_fields, []))
FIELD_NAMES, FIXED_WORDS = frozenset(FIELD_NAMES), frozenset(FIXED_WORDS)


def composed_strings(*parts):
    """The texts combine composed for a pair (the checks, the warnings and the verdicts, given as `parts`): its own
    words around the runs' values, which name_text finds in the runs themselves."""
    return frozenset(_strings(list(parts), []))


def pair_composed(doc):
    """composed_strings for a pair file, made again from its two runs as combine makes them, so a text it holds
    that combine didn't compose (an edit by hand) is looked at for names like any value."""
    if not isinstance(doc, dict) or not isinstance(doc.get("first"), dict) or not isinstance(doc.get("second"), dict):
        return frozenset()
    a, b = clean_run(doc["first"])[0], clean_run(doc["second"])[0]
    same = doc.get("same_weights_declared") if doc.get("same_weights_declared") in ("yes", "no") else None
    checks = fairness(a, b, same)
    rows, overall = verdicts(a, b, checks)
    return composed_strings(checks, warnings_of(a, b), rows, overall)


def _get(d, *keys):
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def pairs_of(runner, model_id):
    m = (model_id or "").lower()
    return {k for k, p in MATCHED_PAIRS.items() if m in p.get(runner, ())}


def matched_pair(a, b):
    """The key of MATCHED_PAIRS the two runs' models are, each on its runner, or None."""
    common = sorted(pairs_of(_get(a, "runner", "name"), _get(a, "model", "id"))
                    & pairs_of(_get(b, "runner", "name"), _get(b, "model", "id")))
    return common[0] if common else None


def known_weights(a, b):
    """(held, how) for check 5 where this script knows the answer itself: the same model id on the same runner, the
    same Ollama digest, or the table of matched pairs (both models in it: the same pair or two different ones). None
    where it doesn't, and only --same-weights can say."""
    ra, rb = _get(a, "runner", "name"), _get(b, "runner", "name")
    ma, mb = _get(a, "model", "id"), _get(b, "model", "id")
    if ra == rb and isinstance(ma, str) and ma.lower() == (mb or "").lower():
        return True, "the same model id on the same runner"
    da, db = _get(a, "model", "digest"), _get(b, "model", "digest")
    if ra == rb == "ollama" and da and da == db:
        return True, "the same Ollama digest"
    pa, pb = pairs_of(ra, ma), pairs_of(rb, mb)
    if pa and pb:
        common = matched_pair(a, b)
        if common:
            return True, "a matched pair, %s: the same model and quantisation, not the same bytes (%s)" % (
                common, MATCHED_PAIRS[common]["note"])
        return False, "the two models are from different matched pairs (%s against %s)" % (
            ", ".join(sorted(pa)), ", ".join(sorted(pb)))
    return None


def weights_conflict(a, b, declared):
    """Why --same-weights (yes or no) contradicts what this script knows of the two models (known_weights), or None
    where it doesn't. combine refuses such a flag (exit 2): see check 5 in the docstring."""
    known = known_weights(a, b)
    if declared not in ("yes", "no") or known is None or known[0] == (declared == "yes"):
        return None
    return ("--same-weights %s contradicts what this script knows of the two models: %s. Leave --same-weights out "
            "(it is for models the table of matched pairs doesn't know); nothing was written" % (declared, known[1]))


def same_weights(a, b, declared):
    """(held, how) for check 5: known_weights where this script knows, else as --same-weights declares (combine
    refuses a declaration that contradicts what it knows, weights_conflict; a pair file from before that keeps the
    check its rules gave)."""
    known = known_weights(a, b)
    if known is not None:
        return known
    if declared == "yes":
        return True, "declared the same with --same-weights yes (not in the table of matched pairs)"
    if declared == "no":
        return False, "declared different with --same-weights no"
    return False, "can't tell: the models aren't a matched pair in the table; give --same-weights yes or no"


def _sizes(run):
    return [r.get("target_prompt_tokens") for r in run.get("results") or [] if isinstance(r, dict)]


def _results(run):
    return [r for r in run.get("results") or [] if isinstance(r, dict)]


def _answers(res):
    """Every request's completion_tokens at one size, uncached and cached."""
    ct = res.get("completion_tokens") if isinstance(res.get("completion_tokens"), dict) else {}
    return [t for k in ("uncached", "cached") for t in ct.get(k) or [] if _int(t) is not None]


def _deltas_by_answer(res, tokens):
    """Each uncached answer's deltas: the run's own count per answer, or, in a file that keeps only the size's
    totals, each answer's tokens less the size's shortfall shared evenly over its answers (None where not known)."""
    dl = _get(res, "deltas", "uncached")
    if isinstance(dl, list) and len(dl) == len(tokens) and all(_int(x) is not None for x in dl):
        return dl
    answers = _answers(res)
    totals = (_int(res.get("content_deltas")), _int(res.get("reasoning_deltas")))
    if not answers or None in totals:
        return [None] * len(tokens)
    short = max(0.0, (sum(answers) - sum(totals)) / float(len(answers)))
    return [t - short if _num(t) else None for t in tokens]


def decode_basis(ra, rb):
    """What decode is judged by at one size: by two answers (decode_between) when both runs have it there, else from
    the first delta to the last, as osaurus bench takes it (a run file from before the two answers)."""
    if all(_num(_get(r, "decode_diff_tps", "median")) and _get(r, "decode_diff_tps", "median") > 0 for r in (ra, rb)):
        return BY_TWO_ANSWERS
    return FIRST_TO_LAST


def stream_counts(res):
    """(median tokens, median deltas, short, unknown) for a size's uncached answers, or None without answers: short
    when an answer sent fewer deltas than its tokens less STREAM_SLACK, or its deltas aren't known (unknown)."""
    ct = _get(res, "completion_tokens", "uncached")
    if not isinstance(ct, list):
        return None
    pairs = [(c, d) for c, d in zip(ct, _deltas_by_answer(res, ct)) if _int(c) is not None and c > 0]
    if not pairs:
        return None
    known = [(c, d) for c, d in pairs if _num(d)]
    unknown = len(known) < len(pairs)
    short = unknown or any(d < c - STREAM_SLACK for c, d in known)
    return med([c for c, _d in pairs]), med([d for _c, d in known]), short, unknown


def hold_unsure(res):
    """Whether a start a size's repeat_in_hold names can't be told from a start only written faster than the rest:
    every first answer there sent a delta a token (stream_counts), and the run kept no early deltas to tell a burst by
    (held_tokens; a run file from before them). Such a start is then said to be one the runner may have held back."""
    sc = stream_counts(res)
    early = _get(res, "early_deltas_ms", "uncached")
    told = isinstance(early, list) and any(isinstance(e, list) and e for e in early)
    return sc is not None and not sc[2] and not told


def _thinking_at(res):
    """Whether a size's answers sent thinking text (reasoning deltas)."""
    return (_int(res.get("reasoning_deltas")) or 0) > 0


def _repeat_tokens(res):
    """The median of a size's repeated answers' tokens."""
    return med([c for c in _get(res, "completion_tokens", "cached") or [] if _int(c) is not None]
               if isinstance(_get(res, "completion_tokens", "cached"), list) else [])


def _osaurus_groups(run):
    """generation.streamInterval when the run's Osaurus settings say it groups its deltas (above 1), else None."""
    rs = run.get("runner_settings") if isinstance(run.get("runner_settings"), dict) else {}
    si = _int(rs.get("stream_interval"))
    return si if _get(run, "runner", "name") == "osaurus" and rs.get("readable") is True and si and si > 1 else None


def stream_check(a, b):
    """Check 9: (held, detail). A size fails where either run held back the start of an answer as far as its
    repeat's answer (repeat_in_hold; "may have held back" where hold_unsure): neither decode by two answers nor from
    the first delta to the last reads its decode there. Otherwise decode by two answers can't be moved by a stream
    that holds back or groups its tokens,
    so a size judged that way passes. A size judged from the first delta to the last passes only when every answer
    of both runs there sent a delta a token (STREAM_SLACK aside) and neither run's Osaurus settings group its
    deltas: the delta counts are always read, whatever the settings say, and an answer whose deltas aren't known
    fails it. Thinking text is named where it is among the deltas, since a runner sends no delta for the tokens that
    open and close it."""
    problems, bases = [], []
    by_b = {r.get("target_prompt_tokens"): r for r in _results(b)}
    for ra in _results(a):
        rb = by_b.get(ra.get("target_prompt_tokens"))
        if rb is None:
            continue
        for label, res in (("first", ra), ("second", rb)):
            n = _int(res.get("repeat_in_hold")) or 0
            if n and hold_unsure(res):
                problems.append("the %s run at %s tokens may have held back the start of %d of its %s answers as far "
                                "as its repeat's answer (%s tokens) or further (it sent a delta a token, and the file "
                                "keeps no early deltas to tell a burst from a start written faster), so neither decode "
                                "by two answers nor from its first delta to its last is read there" % (
                                    label, res.get("target_prompt_tokens"), n, _count(res.get("runs_done")),
                                    _count(_repeat_tokens(res))))
            elif n:
                problems.append("the %s run at %s tokens held back the start of %d of its %s answers as far as its "
                                "repeat's answer (%s tokens) or further, so neither decode by two answers nor from its "
                                "first delta to its last reads its decode there" % (
                                    label, res.get("target_prompt_tokens"), n, _count(res.get("runs_done")),
                                    _count(_repeat_tokens(res))))
        bases.append(decode_basis(ra, rb))
        if bases[-1] == BY_TWO_ANSWERS:
            continue
        for label, run, res in (("first", a, ra), ("second", b, rb)):
            si = _osaurus_groups(run)
            grouped = "the %s run's Osaurus groups its deltas (generation.streamInterval %d in its settings)" % (
                label, si) if si else None
            if grouped and grouped not in problems:
                problems.append(grouped)
            sc = stream_counts(res)
            if sc is not None and sc[3]:
                problems.append("the %s run at %s tokens: its answers' deltas aren't known, so its stream can't be "
                                "shown to have sent a delta a token" % (label, res.get("target_prompt_tokens")))
            elif sc is not None and sc[2] and _thinking_at(res):
                problems.append("the %s run at %s tokens: %s deltas for %s tokens an answer, thinking text among them "
                                "(medians): a runner sends no delta for the tokens that open and close its thinking, "
                                "so the counts can't tell those from a held-back start, and decode from its first "
                                "delta to its last can't be trusted" % (label, res.get("target_prompt_tokens"),
                                                                        _count(sc[1]), _count(sc[0])))
            elif sc is not None and sc[2]:
                problems.append("the %s run at %s tokens: %s deltas for %s tokens an answer (medians), so its stream "
                                "grouped or held back tokens, and decode from its first delta to its last reads high"
                                % (label, res.get("target_prompt_tokens"), _count(sc[1]), _count(sc[0])))
    if problems:
        return False, "; ".join(problems)
    if bases and all(x == BY_TWO_ANSWERS for x in bases):
        return True, "decode by two answers at every size, which a stream that holds back or groups tokens can't move"
    return True, "every answer judged from its first delta to its last sent a delta a token"


def held_back(res):
    """How far a size's first deltas came into their answers, from decode by two answers (R, per run) and the long
    answer's span s: an answer of c tokens began about k = c - R * s tokens before its first delta (held_tokens),
    written in (k - 1) / R of its time to the first token. {"tokens": k, "seconds": that time, "prefill_low": the share
    prefill reads low by it (None: no bound)}, medians over the runs, or None without decode by two answers. It takes
    decode to run at R from the first token, so a rate that drifts along the answer moves k too. The counts don't cap
    k (a held-back start sent as several deltas carries more tokens than its first delta); they clear only an answer
    that sent a delta a token, and then by its early deltas: with no burst
    nothing was held back (a start only written faster than the rest), and a burst of a delta a token counts as the
    start it carried. Such an answer in a run file from before the early deltas is cleared by its counts alone."""
    rs, cs = _get(res, "decode_diff_tps", "samples"), _get(res, "completion_tokens", "uncached")
    ss, ts = _get(res, "span_ms", "uncached"), _get(res, "uncached", "ttft_ms", "samples")
    if not all(isinstance(x, list) for x in (rs, cs, ss, ts)):
        return None
    ds = _get(res, "deltas", "uncached")
    ds = ds if isinstance(ds, list) and len(ds) == len(cs) else [None] * len(cs)
    es = _get(res, "early_deltas_ms", "uncached")
    es = es if isinstance(es, list) and len(es) == len(cs) else [None] * len(cs)
    ks, helds, lows = [], [], []
    for r, c, s, t, d, e in zip(rs, cs, ss, ts, ds, es):
        if not all(_num(v) for v in (r, c, s, t)) or r <= 0 or t <= 0:
            continue
        k, known = held_tokens(c, d, s, r, e)
        k = k if known else 1.0                     # a delta a token, and no early deltas to tell a burst by
        held, secs = max(0.0, (k - 1) / r), t / 1000.0
        ks.append(k)
        helds.append(held)
        lows.append(secs / (secs - held) - 1 if secs > held else float("inf"))
    if not ks:
        return None
    low = med(lows)
    return {"tokens": med(ks), "seconds": med(helds), "prefill_low": low if low != float("inf") else None}


def prefill_flag(label, res):
    """A warning when a held-back stream makes one run's prefill at one size read more than STREAM_MARGIN low (or
    leaves no bound on it): by held_back where the run has decode by two answers, else, for a stream whose answers
    sent fewer deltas than tokens, by the most the repeat's time to the first token allows (it holds the same
    held-back start, and its cached prefill). The same prompt again holds the same held-back start, so where held_back
    gives a time the warning says the repeat's time to the first token holds about as much; where that time is more
    than STREAM_MARGIN of the repeat's though prefill reads no more than STREAM_MARGIN low, it says that alone. A start
    held back as far as the repeat's answer is one the runner "may have held back" where hold_unsure."""
    size, hb = res.get("target_prompt_tokens"), held_back(res)
    if _int(res.get("repeat_in_hold")):
        if hold_unsure(res):
            return "at %s tokens the %s run may have held back the start of its answers as far as its repeat's " \
                "answer or further (it sent a delta a token, and the file keeps no early deltas to tell a burst from " \
                "a start written faster): if so, its time to the first token holds at least that answer's writing, " \
                "and the same prompt again's holds it too, so its prefill can't be read" % (size, label)
        return "at %s tokens the %s run held back the start of its answers as far as its repeat's answer or further: " \
            "its time to the first token holds at least that answer's writing, and the same prompt again's holds it " \
            "too, so its prefill can't be read" % (size, label)
    if hb is not None:
        if hb["prefill_low"] is not None and hb["prefill_low"] <= STREAM_MARGIN:
            again = _get(res, "cached_ttft_ms", "median")
            if not (_num(again) and again > 0 and hb["seconds"] * 1000.0 > STREAM_MARGIN * again):
                return None
            return "at %s tokens the %s run's first delta came about %s tokens into its answer: its time to the " \
                "first token includes about %.2f s of writing, which leaves its prefill no more than %d%% low, but " \
                "the same prompt again's time to the first token (%.2f s) includes about the same" % (
                    size, label, _count(hb["tokens"]), hb["seconds"], round(100 * STREAM_MARGIN), again / 1000.0)
        return "at %s tokens the %s run's first delta came about %s tokens into its answer: its time to the first " \
            "token includes about %.2f s of writing, so its prefill %s (at its decode rate by two answers, from the " \
            "first token on), and the same prompt again's time to the first token includes about the same %.2f s" % (
                size, label, _count(hb["tokens"]), hb["seconds"],
                "can't be read" if hb["prefill_low"] is None else
                "is about %d%% higher than it reads" % pct(hb["prefill_low"]), hb["seconds"])
    sc = stream_counts(res)
    if sc is None or not sc[2]:
        return None
    bound = _repeat_bound(res)
    if bound is not None and bound <= STREAM_MARGIN:
        return None
    if sc[3]:
        counts = "'s answers' deltas aren't known, so its first delta may have come some tokens in"
    elif _thinking_at(res):
        counts = " sent %s deltas for %s tokens an answer, thinking text among them, so its first delta may have " \
            "come some tokens in" % (_count(sc[1]), _count(sc[0]))
    else:
        counts = " sent %s deltas for %s tokens an answer, so its first delta came some tokens in" % (
            _count(sc[1]), _count(sc[0]))
    return "at %s tokens the %s run%s: its time to the first token includes their writing, and its prefill %s" % (
        size, label, counts, "can't be bounded" if bound is None else
        "could be up to %d%% higher than it reads (the most the repeat's time to the first token allows)" % pct(bound))


def _repeat_bound(res):
    """The most a held-back start can make one run's prefill at one size read low, by the repeat's time to the first
    token, which holds the same start and its cached prefill: uncached / (uncached - cached) - 1, from the medians,
    or None where that bounds nothing (the repeat came no sooner, or a time isn't known)."""
    tu, tc = _get(res, "uncached", "ttft_ms", "median"), _get(res, "cached_ttft_ms", "median")
    return tu / (tu - tc) - 1 if _num(tu) and _num(tc) and tc >= 0 and tu > tc else None


def prefill_unreadable(res):
    """Whether a held-back stream leaves one run's prefill at one size with no reading, where prefill_flag's warning
    says it can't be read or can't be bounded: a start held back as far as the repeat's answer (repeat_in_hold), a
    start held_back puts at the whole time to the first token or past it, or, without decode by two answers, a stream
    that sent fewer deltas than tokens whose repeat bounds nothing (_repeat_bound)."""
    if _int(res.get("repeat_in_hold")):
        return True
    hb = held_back(res)
    if hb is not None:
        return hb["prefill_low"] is None
    sc = stream_counts(res)
    return sc is not None and bool(sc[2]) and _repeat_bound(res) is None


def _same_draft(a, b):
    """(held, detail) for check 6: the same known draft head, or the same other drafter by its strategy."""
    ka, kb = _get(a, "draft_head", "kind"), _get(b, "draft_head", "kind")
    known = ("mtp", "dflash2", "none")
    if ka in known and ka == kb:
        return True, "%s on both" % ka
    sa, sb = _get(a, "draft_head", "strategy"), _get(b, "draft_head", "strategy")
    if ka == kb == "other" and sa and sa == sb:
        return True, "the same other drafter on both (%s)" % sa
    return False, "%s against %s" % ("%s (%s)" % (ka, sa) if ka == "other" and sa else ka or "unknown",
                                    "%s (%s)" % (kb, sb) if kb == "other" and sb else kb or "unknown")


def fairness(a, b, declared):
    """The checks of the docstring, in CHECKS order: each {"check", "held", "detail", "affects"}."""
    out = []

    def add(name, held, detail):
        out.append({"check": name, "held": bool(held), "detail": detail,
                    "affects": ["decode"] if name in DECODE_ONLY_CHECKS else list(MEASURES)})
    runs = (("first", a), ("second", b))
    mac = [(k, _get(a, "machine", k), _get(b, "machine", k)) for k in ("model", "chip", "memory_gb")]
    bad = [k for k, x, y in mac if x is None or x != y]
    add("same_mac", not bad, "the same Mac model, chip and memory" if not bad else
        "these differ or are unknown: %s" % ", ".join(bad))
    st = [(k, _get(a, "settings", k), _get(b, "settings", k)) for k in ("prompt_tokens", "runs", "max_tokens")]
    bad = [k for k, x, y in st if x is None or x != y]
    # a run file from before the prompt was named asked for one short sentence
    if (_get(a, "settings", "prompt") or "summary") != (_get(b, "settings", "prompt") or "summary"):
        bad.insert(0, "prompt")
    add("same_settings", not bad, "the same prompt, prompt sizes, runs and max tokens" if not bad else
        "these differ: %s" % ", ".join(bad))
    power = []
    for label, r in runs:
        src, low = _get(r, "machine", "power_source"), _get(r, "machine", "low_power_mode")
        if src != "ac":
            power.append("the %s run was on %s power" % (label, src or "unknown"))
        if low is not False:
            power.append("the %s run had Low Power Mode %s" % (label, "on" if low else "unknown"))
    add("on_power", not power, "both on AC power with Low Power Mode off" if not power else "; ".join(power))
    thought = [label for label, r in runs if _get(r, "thinking", "seen") is not False]
    add("thinking_off", not thought, "no reasoning seen in either run" if not thought else
        "reasoning seen (or not recorded) in the %s run" % " and the ".join(thought))
    held, how = same_weights(a, b, declared)
    add("same_weights", held, how)
    held, how = _same_draft(a, b)
    add("same_draft_head", held, how)
    sa, sb = _get(a, "speculative", "value"), _get(b, "speculative", "value")
    known = sa in ("on", "off") and sb in ("on", "off")
    add("same_speculative", known and sa == sb, "%s on both" % sa if known and sa == sb else
        "%s against %s" % (sa or "unknown", sb or "unknown"))
    gaps = []
    for label, r in runs:
        n = _get(r, "settings", "runs")
        for res in r.get("results") or []:
            if not isinstance(res, dict) or res.get("runs_done") != n:
                gaps.append("the %s run measured %s of %s runs at %s tokens" % (
                    label, res.get("runs_done") if isinstance(res, dict) else "?", n,
                    res.get("target_prompt_tokens") if isinstance(res, dict) else "?"))
    if _sizes(a) != _sizes(b):
        gaps.append("the two runs measured other prompt sizes")
    add("complete", not gaps, "every run of every size measured in both" if not gaps else "; ".join(gaps))
    held, how = stream_check(a, b)
    add("every_delta", held, how)
    cut = []
    by_b = {r.get("target_prompt_tokens"): r for r in _results(b)}
    for ra in _results(a):
        rb = by_b.get(ra.get("target_prompt_tokens"))
        x = med([v for v in ra.get("actual_prompt_tokens") or [] if _num(v)])
        y = med([v for v in (rb or {}).get("actual_prompt_tokens") or [] if _num(v)])
        if x is not None and y is not None and abs(x - y) > PROMPT_TOKENS_MARGIN * max(x, y):
            cut.append("at %s tokens the first run's prompt was %d tokens and the second's %d" % (
                ra.get("target_prompt_tokens"), round(x), round(y)))
    add("same_prompt_tokens", not cut, "the two runs' prompts within %d%% of each other's size at every size"
        % round(100 * PROMPT_TOKENS_MARGIN) if not cut else
        "; ".join(cut) + " (a runner cuts a prompt longer than the context it allows)")
    busy = []
    for label, r in runs:
        bz = r.get("runner_busy_at_start") if isinstance(r.get("runner_busy_at_start"), dict) else {}
        what = [k.replace("_", " ") for k in ("chat_active", "http_inflight", "inflight", "distillation")
                if bz.get(k)]
        if what:
            busy.append("the %s run's runner was busy when the run began (%s)" % (label, ", ".join(what)))
    add("runner_idle", not busy, "no run's runner reports being busy when the run began" if not busy else
        "; ".join(busy))
    hot = ["the %s run's Mac was %s at the %s" % (label, _get(r, "machine", key), when) for label, r in runs
           for when, key in (("start", "thermal_state"), ("end", "thermal_state_end"))
           if _get(r, "machine", key) in ("serious", "critical")]
    add("cool", not hot, "both Macs nominal or fair (or not known) at the start and the end" if not hot else
        "; ".join(hot) + " (macOS slows a Mac down from serious)")
    short = []
    for label, r in runs:
        most = _int(_get(r, "settings", "max_tokens"))
        for res in _results(r):
            first = [c for c in _get(res, "completion_tokens", "uncached") or [] if _int(c) is not None] \
                if isinstance(_get(res, "completion_tokens", "uncached"), list) else []
            if most is None:                            # no --max-tokens to judge by: the run's own count of both
                n, k = len(_answers(res)), _int(res.get("short_answers")) or 0
            else:
                n, k = len(first), sum(1 for c in first if c < SHORT_ANSWER_SHARE * most)
            if n and 2 * k > n:
                short.append("at %s tokens %d of %d first answers in the %s run ended before %d%% of --max-tokens" % (
                    res.get("target_prompt_tokens"), k, n, label, round(100 * SHORT_ANSWER_SHARE)))
    add("long_answers", not short, "at every size of both runs at least half the first answers reached %d%% of "
        "--max-tokens" % round(100 * SHORT_ANSWER_SHARE) if not short else
        "; ".join(short) + " (decode over a few tokens is noisy)")
    return out


def warnings_of(a, b):
    """What can skew a pair without failing it: a thermal state not known, pmset powermodes that differ, short
    answers (a size's answers that ended before SHORT_ANSWER_SHARE of --max-tokens), prefill that a held-back
    stream can make read more than STREAM_MARGIN low (or that nothing bounds) and the same prompt again's time it
    holds (prefill_flag), samples that spread more than SPREAD_SHARE from their median, decode of a run that drafts
    that still rose in request order (decode_rises), and prompts more than PROMPT_SIZE_MARGIN off their size."""
    out = []
    runs = (("first", a), ("second", b))
    for label, r in runs:
        gone = [when for when, key in (("start", "thermal_state"), ("end", "thermal_state_end"))
                if _get(r, "machine", key) not in ("nominal", "fair", "serious", "critical")]
        if gone:
            out.append("the %s run's thermal state at the %s isn't known" % (label, " and the ".join(gone)))
    pa, pb = _int(_get(a, "machine", "pmset_powermode")), _int(_get(b, "machine", "pmset_powermode"))
    if pa is not None and pb is not None and pa != pb:
        out.append("pmset's powermode was %d in the first run and %d in the second (what its values mean isn't "
                   "documented; Low Power Mode is checked apart)" % (pa, pb))
    for label, r in runs:
        for res in _results(r):
            short, n = _int(res.get("short_answers")) or 0, len(_answers(res))
            if short:
                out.append("at %s tokens %d of %d answers in the %s run ended before %d%% of --max-tokens: decode over "
                           "a few tokens is noisy" % (res.get("target_prompt_tokens"), short, n, label,
                                                       round(100 * SHORT_ANSWER_SHARE)))
    for label, r in runs:
        for res in _results(r):
            size, flag = res.get("target_prompt_tokens"), prefill_flag(label, res)
            if flag:
                out.append(flag)
            for key, word in (("prefill_tps", "prefill"), ("decode_tps", "decode")):
                share = spread_of(judged_samples(res, key))
                if share is not None and share > SPREAD_SHARE:
                    out.append("at %s tokens a %s sample of the %s run lies %d%% from the median (more than %d%%), "
                               "which the median hides" % (size, word, label, pct(share),
                                                           round(100 * SPREAD_SHARE)))
    for label, r in runs:
        out += [rise_text("the %s run" % label, rise) for rise in decode_rises(r)]
    by_b = {res.get("target_prompt_tokens"): res for res in _results(b)}
    for ra in _results(a):
        size = ra.get("target_prompt_tokens")
        counts = (_counts_median(ra), _counts_median(by_b.get(size) or {}))
        if _num(size) and size > 0 and any(_num(x) and abs(x - size) > PROMPT_SIZE_MARGIN * size for x in counts):
            out.append("at %s tokens the prompts were %s and %s tokens as each runner counted them, more than %d%% off "
                       "the size: the table labels the row by those counts" % (
                           size, _count(counts[0]), _count(counts[1]), round(100 * PROMPT_SIZE_MARGIN)))
    return out


def judge(ratio, tolerance=None):
    """The second runner against the first from its rate's ratio: "faster", "about as fast" or "slower". About as
    fast means each reaches at least the tolerance (ABOUT_AS_FAST, read at each call) of the other's rate; ratios
    are compared to 6 decimals, so a ratio of exactly the tolerance is about as fast."""
    tolerance = ABOUT_AS_FAST if tolerance is None else tolerance
    if not _num(ratio) or ratio <= 0:
        return None
    if round(ratio, 6) < tolerance:
        return "slower"
    if round(1.0 / ratio, 6) < tolerance:
        return "faster"
    return "about as fast"


def _ratio(x, y):
    """y over x, both rates or times above 0, or None (also for a quotient no float holds)."""
    if not (_num(x) and _num(y) and x > 0 and y > 0):
        return None
    r = y / x
    return r if _num(r) and r > 0 else None


def _counts_median(res):
    """The median of a size's actual_prompt_tokens, counting only the numbers in it."""
    return med([v for v in res.get("actual_prompt_tokens") or [] if _num(v)])


def verdicts(a, b, checks):
    """By prompt size and overall: decode and prefill judged (or "not comparable" where a check that touches them
    failed), the first token and the cached prompt reported. Decode is the median by two answers where both runs
    have it (decode_basis), else the median from the first delta to the last."""
    tainted = {m: [c["check"] for c in checks if not c["held"] and m in c["affects"]] for m in MEASURES}
    by_b = {r.get("target_prompt_tokens"): r for r in b.get("results") or [] if isinstance(r, dict)}
    rows, ratios = [], {m: [] for m in MEASURES}
    for ra in a.get("results") or []:
        if not isinstance(ra, dict) or ra.get("target_prompt_tokens") not in by_b:
            continue
        rb = by_b[ra["target_prompt_tokens"]]
        basis = decode_basis(ra, rb)
        row = {"target_prompt_tokens": ra["target_prompt_tokens"],
               "actual_prompt_tokens": {"first": _counts_median(ra), "second": _counts_median(rb)},
               "decode_by": basis}
        for m, key in (("decode", "decode_tps"), ("prefill", "prefill_tps")):
            x, y = _get(ra, "uncached", key, "median"), _get(rb, "uncached", key, "median")
            if m == "decode" and basis == BY_TWO_ANSWERS:
                x, y = _get(ra, "decode_diff_tps", "median"), _get(rb, "decode_diff_tps", "median")
            r = _ratio(x, y)
            if r is not None:
                ratios[m].append(r)
            row[m] = {"first": x, "second": y, "ratio": _r(r),
                      "verdict": "no data" if r is None else "not comparable" if tainted[m] else judge(r)}
        for m, path in (("ttft_ms", ("uncached", "ttft_ms", "median")), ("cached_ttft_ms", ("cached_ttft_ms",
                                                                                            "median"))):
            x, y = _get(ra, *path), _get(rb, *path)
            row[m] = {"first": x, "second": y, "ratio": _r(_ratio(x, y)), "verdict": "reported, not judged"}
        rows.append(row)
    overall = {}
    for m in MEASURES:
        r = med(ratios[m])
        overall[m] = {"ratio": _r(r), "sizes": len(ratios[m]),
                      "verdict": "no data" if r is None else "not comparable" if tainted[m] else judge(r),
                      "not_comparable_because": tainted[m]}
    return rows, overall


def planned_prefill_only(a, b, checks):
    """The key of the matched pair when the pair is one MATCHED_PAIRS marks as judging prefill only ("judges"), and
    checks failed, every one of them touching decode only (DECODE_ONLY_CHECKS), and the prefill it is meant to
    compare can be read at every size of both runs: that pair as it was meant to run, prefill judged and decode not,
    which combine tells apart from a failure (exit 4). None otherwise: a pair whose checks all held, one that failed
    a check touching prefill, one where a held-back stream leaves a run's prefill at some size with no reading
    (prefill_unreadable, which the pair's warnings name), or any other pair. Both runs have the same sizes here, since
    a size only one measured fails check 8, which touches prefill."""
    key = planned_by_checks(a, b, checks)
    return None if key is None or any(prefill_unreadable(res) for run in (a, b) for res in _results(run)) else key


def planned_by_checks(a, b, checks):
    """The key of the matched pair where the checks alone make the pair the one MATCHED_PAIRS plans to judge on
    prefill only (planned_prefill_only, whether its prefill can be read aside), else None."""
    key = matched_pair(a, b)
    failed = [c.get("check") for c in checks if isinstance(c, dict) and not c.get("held")]
    if key is None or tuple(MATCHED_PAIRS[key].get("judges") or MEASURES) != ("prefill",) or not failed:
        return None
    return key if all(c in DECODE_ONLY_CHECKS for c in failed) else None


def combine(paths, out, same=None, refuse=(), home=None, names=None):
    """Write the pair file for two run files (the first runner's, then the second's). Returns the pair."""
    if len(paths) != 2:
        raise Usage("combine takes two run files, the first runner's and the second's")
    check_out(out)
    home = home or account_home()
    names = list(own_names() if names is None else names) + list(refuse)
    runs, left = [], []
    for p in paths:
        name, doc = load_run(p)
        kinds = private_in(doc, home, names)
        if kinds:
            raise Refused("%s holds %s; not combined" % (name, " and ".join(kinds)))
        check_run(name, doc)
        if not isinstance(doc.get("date"), str) or not DATE.fullmatch(doc["date"]):
            raise Refused("%s holds a date that isn't a bare day (YYYY-MM-DD, as run writes it); not combined" % name)
        pathy = given_paths(_get(doc, "model", "id"), _get(doc, "runner", "name"), _get(doc, "runner", "version"))
        if pathy:
            raise Refused("%s holds a path in %s; not combined" % (name, " and ".join(pathy)))
        doc, n = clean_run(doc)
        runs.append(doc)
        left.append(n)
    a, b = runs
    conflict = weights_conflict(a, b, same)
    if conflict:
        raise Usage(conflict)
    checks = fairness(a, b, same)
    rows, overall = verdicts(a, b, checks)
    warnings = warnings_of(a, b)
    comparable = all(c["held"] for c in checks)
    pair = {"contract": PAIR_CONTRACT, "version": SCRIPT_VERSION, "tolerance": ABOUT_AS_FAST,
            "first": a, "second": b, "checks": checks, "warnings": warnings,
            "left_out": {"first": left[0], "second": left[1]},
            "comparable": {m: not overall[m]["not_comparable_because"] for m in MEASURES},
            "verdict": "comparable" if comparable else "not comparable",
            "results": {"by_size": rows, "overall": overall},
            "same_weights_declared": same, "planned_prefill_only": planned_prefill_only(a, b, checks)}
    # the pair as it would be written, checked again: a name among the runs' values (what combine composed around
    # them, its own words, is no name), any other kind anywhere in it
    kinds = private_in(pair, home, names, composed=composed_strings(checks, warnings, rows, overall))
    if kinds:
        raise Refused("the pair would hold %s; not written" % " and ".join(kinds))
    write_new(out, dump(pair))
    return pair

# ------------------------------------------------------------------ the table


def _rate(v):
    return "-" if not _num(v) else "%.1f tok/s" % v


def _secs(ms):
    return "-" if not _num(ms) else "%.2f s" % (ms / 1000.0)


def _x(r):
    return "-" if not _num(r) else "%.2f" % r


def _count(v):
    return "-" if not _num(v) else "%d" % round(v)


def _gb(b):
    return "-" if not _num(b) else "%.1f GB" % (b / 1e9)


def _runner_line(r):
    run = r.get("runner") or {}
    return "%s %s" % (run.get("name") or "?", run.get("version") or "(version unknown)")


def _cell(v):
    return str(v if v is not None else "-").replace("|", "/").replace("\n", " ")


def _size_label(row):
    """A row's prompt size: the size asked for, with each run's own count, while both counts are within
    PROMPT_SIZE_MARGIN of it; otherwise the counts that were sent, and the size only as what was asked for."""
    size = row.get("target_prompt_tokens")
    act = row.get("actual_prompt_tokens") if isinstance(row.get("actual_prompt_tokens"), dict) else {}
    x, y = act.get("first"), act.get("second")
    if not (_num(size) and size > 0) or all(_num(v) and abs(v - size) <= PROMPT_SIZE_MARGIN * size for v in (x, y)):
        return "%s (%s / %s)" % (_cell(size), _count(x), _count(y))
    return "%s / %s (asked for %s)" % (_count(x), _count(y), _cell(size))


def _draft_cell(r):
    """The table's Draft warm-up cell: none, unknown (whether the runner drafts isn't known), or how many requests
    and whether they settled; "-" for a run file without a draft warm-up."""
    dw = r.get("draft_warmup") if isinstance(r.get("draft_warmup"), dict) else {}
    if "drafting" not in dw:
        return "-"
    if dw.get("drafting") is False:
        return "none (no drafting)"
    if dw.get("drafting") is not True:
        return "unknown (no warm-up)"
    n = _int(dw.get("requests"))
    return "%s request%s, %s" % ("-" if n is None else n, "" if n == 1 else "s",
                                 {True: "settled", False: "not settled"}.get(dw.get("settled"), "-"))


RISING = re.compile(r"at (\d{1,9}) tokens decode rose run after run, ")


def _rising_warned(note, label, warnings):
    """Whether `note` is a run's note that decode rose run after run (NOTE_DECODE_RISING) whose size the pair's
    warnings name for that run (rise_text), so the table says it once."""
    m = RISING.match(note) if isinstance(note, str) else None
    head = m and "at %s tokens the %s run's decode rose run after run, " % (m.group(1), label)
    return bool(head) and any(w.startswith(head) for w in warnings)


def _drafter_line(d):
    """A table note on the DFlash 2 drafter a run's Osaurus settings named (drafter_identity), or None without one."""
    if not isinstance(d, dict):
        return None
    if d.get("found") is not True:
        return "Osaurus's settings name a DFlash 2 drafter folder that wasn't there to read"
    what = [x for x in (d.get("architecture"), d.get("dtype"),
                        _gb(d.get("size_bytes")) if _num(d.get("size_bytes")) else None) if x]
    return "Osaurus's DFlash 2 drafter: %s, revision %s, weights %s%s" % (
        d.get("repo") or ("named %s in its config" % d["config_name"] if d.get("config_name") else
                          "a repository that isn't known"),
        d.get("revision") or "not known", "SHA-256 %s" % d["weights_sha256"] if d.get("weights_sha256") else
        "not known", " (%s)" % ", ".join(what) if what else "")


def table(pair):
    """The pair as Markdown: what ran, the checks, and a row per prompt size and measure."""
    a, b = pair["first"], pair["second"]
    m = a.get("machine") or {}
    lines = ["**Runner speed: %s against %s** (%s, %s GB, %s, macOS %s)" % (
        _cell(_runner_line(b)), _cell(_runner_line(a)), _cell(m.get("chip")), _cell(m.get("memory_gb")),
        _cell(m.get("model")), _cell(m.get("macos"))), "",
        "| | First runner | Second runner |", "|---|---|---|"]

    def both(label, f):
        lines.append("| %s | %s | %s |" % (label, _cell(f(a)), _cell(f(b))))
    both("Runner", _runner_line)
    both("Model", lambda r: _get(r, "model", "id"))
    both("Quantisation, size", lambda r: "%s, %s" % (_get(r, "model", "quantization") or "-",
                                                    _gb(_get(r, "model", "size_bytes"))))
    both("Draft head", lambda r: "%s%s" % (_get(r, "draft_head", "kind"), " (%s)" % _get(r, "draft_head", "count")
                                           if _get(r, "draft_head", "count") else ""))
    both("Speculative decoding", lambda r: "%s%s" % (_get(r, "speculative", "value"),
                                                     " (%s)" % _get(r, "speculative", "strategy")
                                                     if _get(r, "speculative", "strategy") else ""))
    both("Thinking off with", lambda r: _get(r, "request", "thinking_off"))
    both("Reasoning deltas seen", lambda r: _get(r, "thinking", "reasoning_deltas"))
    both("Power", lambda r: "%s, Low Power Mode %s" % (_get(r, "machine", "power_source"),
                                                       {True: "on", False: "off"}.get(
                                                           _get(r, "machine", "low_power_mode"), "unknown")))
    both("Thermal state, start and end", lambda r: "%s, %s" % (_get(r, "machine", "thermal_state") or "unknown",
                                                               _get(r, "machine", "thermal_state_end") or "unknown"))
    both("Short answers", lambda r: "%d of %d" % (sum(_int(x.get("short_answers")) or 0 for x in _results(r)),
                                                  sum(len(_answers(x)) for x in _results(r))))
    both("Draft warm-up", _draft_cell)
    both("Date", lambda r: r.get("date"))
    checks = [c for c in pair.get("checks") or [] if isinstance(c, dict)]
    failed = [c for c in checks if not c.get("held")]
    lines += ["", "Fairness: %d of %d checks hold.%s" % (
        len(checks) - len(failed), len(checks),
        (" Failed: " + "; ".join("%s (%s)" % (str(c.get("check")).replace("_", " "), c.get("detail"))
                                 for c in failed)) if failed else "")]
    planned = pair.get("planned_prefill_only")
    # the same weights first, as the rules' step 1 checks, then a prefill-only outcome as planned
    notes = ["same weights: %s" % c.get("detail") for c in checks if c.get("check") == "same_weights" and
             c.get("held")]
    if planned in MATCHED_PAIRS:
        notes.append("prefill only, as planned: the matched pair %s is meant to compare prefill, and every check that "
                     "failed touches decode only, so prefill is judged and decode isn't" % planned)
    sw = [c for c in checks if c.get("check") == "same_weights"]
    declared = pair.get("same_weights_declared")
    if sw and declared in ("yes", "no") and bool(sw[0].get("held")) != (declared == "yes"):
        notes.append("the pair was combined with --same-weights %s, which this script's own rules contradict; they "
                     "decided the same weights check (an earlier version of this script took such a flag without a "
                     "word, where combine now refuses it)" % declared)
    old = [_cell(row.get("target_prompt_tokens")) for row in (pair.get("results") or {}).get("by_size") or []
           if isinstance(row, dict) and row.get("decode_by") == FIRST_TO_LAST]
    if old:
        notes.append("decode at %s tokens is from the first delta to the last, as osaurus bench takes it (a run file "
                     "from before decode by two answers)" % ", ".join(old))
    warned = [w for w in pair.get("warnings") or [] if isinstance(w, str)]
    for label, r in (("first", a), ("second", b)):
        # a run's spread notes are the pair's warnings too (warnings_of), so they are printed there once; so is its
        # note that decode rose run after run, where the pair's warnings say it (a pair from before them doesn't)
        notes += ["the %s run: %s" % (label, n) for n in r.get("notes") or []
                  if known_note(n) and not any(p.fullmatch(n) for p in SPREAD_PATTERNS)
                  and not _rising_warned(n, label, warned)]
        drafter = _drafter_line(_get(r, "runner_settings", "drafter"))
        if drafter:
            notes.append("the %s run: %s" % (label, drafter))
        n = _int((pair.get("left_out") or {}).get(label))
        if n:
            notes.append("%d %s this script doesn't write %s left out of the %s run" % (
                n, "value" if n == 1 else "values", "was" if n == 1 else "were", label))
    for title, items in (("Notes:", notes), ("Warnings:", warned)):
        if items:
            lines += ["", title] + ["- %s" % _cell(x) for x in items]
    lines += ["", "| Prompt (tokens) | Measure | First | Second | Second / first | Verdict |",
              "|---|---|---|---|---|---|"]
    for row in (pair.get("results") or {}).get("by_size") or []:
        if not isinstance(row, dict):
            continue
        head = _size_label(row)
        for i, (label, key, fmt) in enumerate((("Prefill", "prefill", _rate), ("Decode", "decode", _rate),
                                               ("First token", "ttft_ms", _secs),
                                               ("Same prompt again", "cached_ttft_ms", _secs))):
            c = row.get(key) or {}
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                head if i == 0 else "", label, fmt(c.get("first")), fmt(c.get("second")), _x(c.get("ratio")),
                _cell(c.get("verdict"))))
    overall = (pair.get("results") or {}).get("overall") or {}
    for i, (label, key) in enumerate((("Prefill", "prefill"), ("Decode", "decode"))):
        c = overall.get(key) or {}
        lines.append("| %s | %s | | | %s | %s |" % ("Overall" if i == 0 else "", label, _x(c.get("ratio")),
                                                    _cell(c.get("verdict"))))
    verdict = pair.get("verdict")
    if planned in MATCHED_PAIRS and verdict == "not comparable":
        # a pair as its matched pair plans: its file keeps "not comparable", and the line says prefill was judged
        verdict = "not comparable on decode; prefill judged, as the matched pair %s plans" % planned
    lines += ["", "Verdict: %s. \"About as fast\" means each runner reaches at least %s of the other's rate; "
              "overall is the median of the sizes' ratios." % (verdict, _share(pair.get("tolerance")))]
    return "\n".join(lines) + "\n"


def _share(v):
    """A share as a whole per cent ("90%"), or "-" for what isn't one."""
    return "%d%%" % round(100 * v) if _num(v) and 0 <= v <= 1000 else "-"


def show_table(path, home=None, names=None):
    """The table of a pair file, cleaned as combine writes one (clean_pair) and checked for private text before and
    after (a name among the values it prints, never in the table's own words)."""
    name, doc = load_run(path)
    home = home or account_home()
    names = own_names() if names is None else names
    kinds = private_in(doc, home, names, composed=pair_composed(doc), with_refuse=False)
    if kinds:
        raise Refused("%s holds %s; no table printed" % (name, " and ".join(kinds)))
    if not isinstance(doc, dict) or doc.get("contract") != PAIR_CONTRACT or _int(doc.get("version")) != \
            SCRIPT_VERSION or not isinstance(doc.get("first"), dict) or not isinstance(doc.get("second"), dict):
        raise CheckFailed("%s isn't a pair file of this script (combine writes one)" % name)
    pair = clean_pair(doc)[0]
    text = table(pair)
    kinds = private_kinds(text, home, names, name_text=name_text(pair, pair_composed(pair)),
                          address_text=table(strip_versions(pair)), with_refuse=False)
    if kinds:
        raise Refused("the table would hold %s; not printed" % " and ".join(kinds))
    return text

# ------------------------------------------------------------------ the command line


def _sizes_arg(text):
    try:
        sizes = [int(x) for x in str(text).split(",") if x.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError("a comma-separated list of token counts, such as 1024,8192")
    if not sizes or any(not PROMPT_TOKENS_MIN <= s <= PROMPT_TOKENS_MAX for s in sizes):
        raise argparse.ArgumentTypeError("each size from %d to %d tokens" % (PROMPT_TOKENS_MIN, PROMPT_TOKENS_MAX))
    if len(set(sizes)) != len(sizes):
        raise argparse.ArgumentTypeError("each size once")
    return sizes


def _memory_help():
    rows = []
    low = 0
    for below, sizes in PROMPT_SIZES_BY_MEMORY:
        rows.append("%s: %s" % ("under %d GB" % below if below else "%d GB or more" % low,
                                ",".join(str(s) for s in sizes)))
        low = below or low
    return "; ".join(rows)


def build_parser():
    ap = argparse.ArgumentParser(
        prog="bench_runner_speed.py", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="How fast one model runs behind a runner on this Mac (Ollama, Osaurus or another), and whether "
                    "two runners are as fast. The script's docstring says what it measures and refuses.",
        epilog="Exit codes: 0 done; 1 a check failed (a measurement, a refused request, an unreadable input, or a "
               "pair that isn't comparable); 2 usage; 3 refused (an address off this Mac, a model loaded elsewhere, "
               "an out file that is there already, a cloud model, private text, or less than %d GB of free disk); 4, "
               "from combine only, a pair compared on prefill only, as its matched pair plans." % DISK_FREE_FLOOR_GB)
    sub = ap.add_subparsers(dest="cmd", metavar="run|combine|table")
    p = sub.add_parser("run", help="measure one model behind one runner and write a run file",
                       description="Measure one model behind one runner and write a run file.")
    p.add_argument("--runner", required=True, choices=RUNNERS,
                   help="the runner under test: ollama, osaurus, or other (any server with an OpenAI-compatible "
                        "/v1/chat/completions; needs --base and --speculative)")
    p.add_argument("--model", required=True, metavar="ID",
                   help="the model id as the runner names it: an Ollama tag (name it fully, such as "
                        "qwen3.5:4b-nvfp4) or, for Osaurus, the model's full Hugging Face id, org/repo")
    p.add_argument("--out", required=True, metavar="FILE",
                   help="the run file to write; refused if it is there already, and its folder must already be there")
    p.add_argument("--base", metavar="URL",
                   help="the address of the runner under test, http://HOST:PORT with HOST 127.0.0.1, ::1 or "
                        "localhost: required for other; for ollama and osaurus it defaults to --ollama-base and "
                        "--osaurus-base")
    p.add_argument("--prompt-tokens", dest="sizes", type=_sizes_arg, metavar="N,N,...",
                   help="the prompt sizes in the runner's own tokens, comma-separated; two short calibration "
                        "requests size each prompt to them (default by the Mac's memory: %s)" % _memory_help())
    p.add_argument("--runs", type=int, default=3, metavar="N",
                   help="runs per prompt size, each an uncached and a cached request (default %(default)s)")
    p.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS, metavar="N",
                   help="the most tokens each answer may have; the prompt asks for a long answer, so it runs on to "
                        "about this many (default %(default)s)")
    p.add_argument("--thinking-off", choices=sorted(THINKING_OFF), metavar="FIELD",
                   help="the request field that turns thinking off: reasoning_effort (\"none\"), enable_thinking "
                        "(false), chat_template_kwargs (enable_thinking false) or none (send nothing). Default: "
                        "reasoning_effort for ollama, enable_thinking for osaurus, none for other")
    p.add_argument("--speculative", choices=SPECULATIVE,
                   help="whether the runner uses speculative decoding, for a runner that doesn't report it: "
                        "required for other; for ollama and osaurus what they report wins")
    p.add_argument("--draft-head", choices=DRAFT_KINDS,
                   help="the model's draft head (mtp, dflash2, none or unknown), when this script can't see it: "
                        "another runner's model, or an Osaurus model outside the models folder it reports")
    p.add_argument("--runner-name", default="other", metavar="NAME",
                   help="with --runner other: the runner's name in the run file (default %(default)s)")
    p.add_argument("--runner-version", metavar="TEXT",
                   help="the runner's version, when this script can't read it: another runner's, or an Osaurus "
                        "app that isn't in /Applications")
    p.add_argument("--ollama-base", default=DEFAULT_BASE["ollama"], metavar="URL",
                   help="where Ollama listens: the runner under test with --runner ollama (unless --base names "
                        "another address), and otherwise checked for loaded models before the run (default "
                        "%(default)s)")
    p.add_argument("--osaurus-base", default=DEFAULT_BASE["osaurus"], metavar="URL",
                   help="where Osaurus listens: the runner under test with --runner osaurus (unless --base names "
                        "another address), and otherwise checked for loaded models before the run (default "
                        "%(default)s)")
    p.add_argument("--unload-other", action="store_true",
                   help="unload the models an Ollama that isn't the runner under test has loaded (keep_alive 0) "
                        "instead of refusing; never the runner under test, and Osaurus has no unload request")
    p = sub.add_parser("combine", help="check two run files for fairness and write the pair file to attach",
                       description="Check two run files for fairness and write the pair file to attach to an issue.")
    p.add_argument("--out", required=True, metavar="FILE",
                   help="the pair file to write; refused if it is there already")
    p.add_argument("--same-weights", choices=("yes", "no"),
                   help="whether the two models hold the same weights, for models the table of matched pairs "
                        "doesn't know; refused (exit 2) where it contradicts what this script knows (a matched "
                        "pair, the same model id on the same runner, or the same Ollama digest)")
    p.add_argument("--refuse", action="append", default=[], metavar="NAME",
                   help="another name the pair must not hold, such as another Mac's host name (repeatable; at least "
                        "%d characters; matched as a whole word in any letter case)" % NAME_MIN)
    p.add_argument("runs", nargs="+", metavar="RUN.json",
                   help="the two run files: the first runner's, then the second's (the ratios are second over "
                        "first)")
    p = sub.add_parser("table", help="print a pair file as a Markdown table to paste into the issue",
                       description="Print a pair file as a Markdown table to paste into the issue.")
    p.add_argument("pair", metavar="PAIR.json", help="the file combine wrote")
    return ap


def check_run_args(ap, a):
    if a.runner == "other":
        if not a.base:
            ap.error("--runner other needs --base (the runner's address on this Mac)")
        if not a.speculative:
            ap.error("--runner other needs --speculative on, off or unknown (this script can't see it)")
    elif a.runner_name != "other":
        ap.error("--runner-name is for --runner other")
    if a.runner == "osaurus":
        parts = a.model.split("/")
        if len(parts) != 2 or not all(p.strip() for p in parts):
            ap.error("for osaurus, give the model's full Hugging Face id, org/repo (Osaurus would match a bare "
                     "name to any org's copy)")
    if not 1 <= a.runs <= RUNS_MAX:
        ap.error("--runs from 1 to %d" % RUNS_MAX)
    if not MAX_TOKENS_MIN <= a.max_tokens <= MAX_TOKENS_MAX:
        ap.error("--max-tokens from %d to %d (decode needs two tokens)" % (MAX_TOKENS_MIN, MAX_TOKENS_MAX))
    if not a.model.strip() or not a.runner_name.strip():
        ap.error("--model and --runner-name can't be empty")


def given_paths(model, name, version):
    """Which of a model id, a runner's name and its version could be a path (path_like)."""
    return [label for label, v, slashes in (("the model id", model, 1), ("the runner's name", name, 0),
                                            ("the runner's version", version, 0))
            if isinstance(v, str) and path_like(v, slashes)]


def check_given_text(a):
    """Refuse a --model, --runner-name or --runner-version that holds private text or a path (exit 3), and take
    only the characters a model id, a name or a version is written in (exit 2), before anything is sent."""
    # the runner's name is written only for --runner other, and its default (one of RUNNERS) is this script's word;
    # a version is never read as a network address
    name = a.runner_name if a.runner == "other" and a.runner_name not in RUNNERS else None
    given = "\n".join(x for x in (a.model, a.runner_name, a.runner_version) if x)
    kinds = private_kinds(given, account_home(), own_names(),
                          name_text="\n".join(x for x in (a.model, name, a.runner_version) if x),
                          address_text="\n".join(x for x in (a.model, a.runner_name) if x), with_refuse=False)
    if given_paths(a.model, a.runner_name, a.runner_version) and "a path" not in kinds:
        kinds.insert(0, "a path")
    if kinds:
        raise Refused("--model, --runner-name or --runner-version holds %s; nothing was sent" % " and ".join(kinds))
    if not (MODEL_ID.fullmatch(a.model) or HF_TAG.fullmatch(a.model)):
        raise Usage("--model takes an id such as qwen3.5:4b-nvfp4 or org/repo: letters, digits and . _ : + -, with "
                    "one / at most (hf.co/org/repo for Ollama); nothing was sent")
    if not RUNNER_NAME.fullmatch(a.runner_name):
        raise Usage("--runner-name takes up to 40 letters, digits, spaces and . _ + -; nothing was sent")
    if a.runner_version is not None and not VERSION_TEXT.fullmatch(a.runner_version):
        raise Usage("--runner-version takes up to 40 letters, digits, spaces and . _ + ( ) -; nothing was sent")


def main(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 2
    try:
        if a.cmd == "table":
            sys.stdout.write(show_table(a.pair))
            return 0
        if a.cmd == "combine":
            if len(a.runs) != 2:
                ap.error("combine takes two run files, the first runner's and the second's")
            short = [n for n in a.refuse if len(n.strip()) < NAME_MIN]
            if short:
                ap.error("--refuse takes names of %d characters or more" % NAME_MIN)
            pair = combine(a.runs, a.out, same=a.same_weights, refuse=a.refuse)
            failed = [c["check"] for c in pair["checks"] if not c["held"]]
            left = sum(pair["left_out"].values())
            planned = pair.get("planned_prefill_only")
            # a pair the checks alone make the planned one, whose prefill a held-back start leaves unreadable
            unread = planned_by_checks(pair["first"], pair["second"], pair["checks"]) if failed and not planned \
                else None
            say("wrote %s: %s%s%s%s" % (os.path.basename(a.out), pair["verdict"],
                                        " (failed: %s)" % ", ".join(failed) if failed else "",
                                        "; %d value(s) of a kind run doesn't write left out" % left if left else "",
                                        "; prefill only, as the matched pair %s plans (exit 4)" % planned
                                        if failed and planned else
                                        "; not prefill only as the matched pair %s plans, since a run's prefill can't "
                                        "be read at some size (the warnings say where)" % unread if unread else ""))
            return 0 if not failed else 4 if planned else 1
        check_run_args(ap, a)
        run = SpeedRun(a)              # the addresses: a host off this Mac is refused here, before any connection
        check_given_text(a)
        return run.go()
    except Usage as e:
        say("usage: %s" % e)
        return 2
    except Refused as e:
        say("refused: %s" % e)
        return 3
    except CheckFailed as e:
        say("failed: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
