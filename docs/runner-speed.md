# Runner speed: Ollama and Osaurus on the same model

Osaurus can run a local model in its own engine, or use one that Ollama runs. [docs/other-apps.md](other-apps.md) starts with the first way, which is shorter: no second app to install and keep up to date, no provider to add in Osaurus, and no Privacy Filter to switch off for it, since Osaurus's own models skip the filter. The second way is there because it can be faster. If tests on the same Mac show Osaurus running the same model about as fast as Ollama, or faster, the guide drops the second way ([Only if a test shows it](../README.md#only-if-a-test-shows-it)).

This page is that test: the same model, run in each app on your Mac, timed the same way, and the result reported in an issue. Every Mac is different, so a report from any Mac helps, whatever it says. The test needs none of your files: it sends the two apps only filler text of its own.

The test is one script, [`scripts/bench_runner_speed.py`](../scripts/bench_runner_speed.py). It needs no hayfind. macOS's own `python3` runs it, and it uses Python's standard library only. It talks only to Ollama and Osaurus on your Mac and writes only the files you name. It was written for Ollama 0.40.19 and Osaurus 1.0.15; a report from other versions helps too. Both apps change often, so a menu named here can have moved: where they differ, the apps' own docs win.

## What it measures

For each prompt size it runs three times by default. Each run sends a streaming request twice: first a filler prompt with a new tag at its start, so no cache holds it, then the same prompt again, asking for an answer a quarter as long. The prompt ends by asking for a long story, so that both answers run on to their limit. A short warm-up comes first, so loading the model isn't timed, and then two short requests show how the app counts tokens, so each prompt is the size asked for in that app's own tokens. From the two answers it takes:

- **prefill**: the prompt's tokens, as the app counts them, over the time to the first token of the answer, in tokens a second. That is how fast the app reads a long prompt, such as a search's results.
- **decode**: how many more tokens the first answer wrote than the shorter one, over how much longer it took from its first token to its last, in tokens a second. That is how fast it writes. Taking it from two answers leaves out whatever an app does before it sends its first token: Osaurus 1.0.16 holds back the start of an answer, which made decode from one answer read faster than it was. If an app holds back half the shorter answer or more, that answer may come out all at once, and then decode isn't judged.
- the time to the first token, and the same for the repeated prompt, which shows whether the app reuses its cache. These two are reported, not judged.

Sampling is greedy (temperature 0, no penalties), and thinking is off, with the switch each app reads. The method is the one `osaurus bench`, Osaurus's own benchmark, uses, with longer answers and decode taken from two of them, so the same test runs unchanged on both.

An app that drafts (below) can learn how far ahead to draft as it goes (Ollama's MTP head does), so before its samples it gets warm-up answers until its last four write within 10% of their median speed, with the line that best fits them rising no more than 1% of that median an answer, or until twelve have gone by. The table's Draft warm-up row says how many it took and whether the speed settled, and a warning says when decode still rose by more than 10% after it: from run to run, from the last warm-up answer to the first sample, or from one prompt size to the next. If the script can't tell whether an app drafts, it gives that app no warm-up, and the row says unknown.

## Pick a pair

The two apps must run the same model at the same quantisation. Each pair here is the same model and quantisation in both apps, and the script knows each one. None of them is the same file byte for byte: Ollama's 27B NVFP4 copies are quantised by another tool than the MLX ones, and every Ollama copy keeps the embeddings in BF16.

| Pair | Ollama | Osaurus | Download, Ollama + Osaurus | Mac memory | What it compares |
|---|---|---|---|---|---|
| 4B | `qwen3.5:4b-nvfp4` | `mlx-community/Qwen3.5-4B-nvfp4` | 4.0 + 3.1 GB | 16 GB or more | prefill and decode, neither drafting. In the 4B the embeddings are also the output layer, so Ollama reads more for every token it writes, and prefill is the fairer number |
| 27B NVFP4 | `qwen3.8:27b-nvfp4` | `mlx-community/Qwen3.8-27B-nvfp4` | 18.2 + 16.1 GB | 32 GB or more | prefill only: Ollama's copy drafts with Qwen's MTP head, and the MLX copy has none |
| 27B DFlash 2 | `qwen3.8:27b-dflash2-nvfp4` | `mlx-community/Qwen3.8-27B-nvfp4`, with `incoai/Qwen3.8-27B-DFlash2` as its drafter | 19.4 + 16.1 + 3.8 GB | 32 GB or more | prefill and decode, both drafting with a DFlash 2 drafter. The two drafters' precision differs |
| 27B MXFP8 | `qwen3.8:27b-mxfp8` | `OsaurusAI/Qwen3.8-27B-MXFP8` | 30.4 + 28.8 GB | 48 GB or more | prefill and decode, both drafting with Qwen's MTP head. Osaurus drafts at the depth its tuning file sets, Ollama picks its own |

Name the Ollama model by its full tag, as here: a plain `qwen3.5:4b` can be another build. Name the Osaurus model by its full Hugging Face id, `org/repo`, so Osaurus runs that copy and not another one of the same name.

Drafting (speculative decoding) means something small, the model's own MTP head or a separate drafter, guesses a few tokens ahead, and the model checks them in one step. It makes decode faster, and more so on this test's repetitive filler than in a real chat, so a decode number with drafting is a ceiling. Ollama drafts whenever a model ships a draft, and has no setting for it. Osaurus drafts only as its Speculative Decoding setting says. So decode compares fairly only when both apps draft the same way, and the script checks that. Drafting doesn't change prefill.

## What you need

- A Mac with Apple silicon, plugged in.
- Ollama and Osaurus, installed as steps 5 and 10 of [docs/other-apps.md](other-apps.md) say. The model step 11 fetches isn't needed here; the one step 6 fetches is Osaurus's copy for the 4B pair.
- The free disk space for both copies of your pair, from the table, and more besides: the script won't start with less than 10 GB free, and notes less than 30 GB. Osaurus keeps a cache of every prompt it reads on disk, up to 30% of the free space by default, which came to about 20 GB over a 27B run.
- macOS's own `python3`. The first time you run it, macOS may offer to install the command line developer tools, which bring it.
- [uv](https://docs.astral.sh/uv/), to download Osaurus's copy, unless Osaurus's Local Models list has it.
- Time when the Mac can be left alone for both runs. A 27B with long prompts takes longest.

## The rules for a fair run

A result counts when these hold. Each says how to check it, and `combine` checks most of them itself.

1. **One pair from the table, by its exact names.** Check: the table's Notes start with "same weights: a matched pair". After Osaurus's warm-up the script also checks that Osaurus loaded the model itself, since a model id with a provider's prefix, such as `ollama/`, is passed on to that provider.
2. **Osaurus's Speculative Decoding set for the pair.** In Osaurus's Settings (Command-comma), open Server, then Server Settings, Speculative Decoding. Set Mode to Off (AR) for the 4B and the 27B NVFP4 pairs, and to On (Adaptive) for the DFlash 2 and MXFP8 pairs. Set DFlash 2 Drafter to your copy of `incoai/Qwen3.8-27B-DFlash2` for the DFlash 2 pair, and to no folder (Remove) for every other pair: a drafter that fits the model takes the place of its MTP head. Check: right after Osaurus's run ends, while the model is still loaded, Resolved Per Loaded Model in the same place says what Osaurus chose. In the table, the Draft head and Speculative decoding rows read none and off on both sides for the 4B pair, mtp and on against none and off for the 27B NVFP4 pair, dflash2 and on on both for the DFlash 2 pair, and mtp and on on both for the MXFP8 pair.
3. **Thinking off.** The script turns it off in every request, with the field each app reads. Check: the table's Reasoning deltas seen row is 0 on both sides. A run where the model thought anyway prints a note, and `combine` fails the pair's `thinking_off` check.
4. **One model loaded at a time.** Only the app under test may hold a model. Before Ollama's run, close Osaurus's chat windows: Osaurus unloads an idle model by itself only after the idle time in its server settings, which can be an hour, so quit Osaurus if it still holds one. Before Osaurus's run, unload Ollama's model with `ollama stop`. Check: `ollama ps` lists nothing before Osaurus's run, and again right after it. Osaurus's background jobs, such as chat titles, run on its Core Model. With an agent on a model in Ollama, hayfind sets that to the same model, so one of them can load it during the run: if `ollama ps` lists a model after Osaurus's run, say so in the report. The script checks both apps before it starts, and stops if the other one has a model loaded, naming what to do.
5. **On power, with Low Power Mode off.** Keep the Mac plugged in for both runs, and set Low Power Mode to Never (System Settings, Battery on a laptop, Energy on a desktop that has it). If your Mac shows an Energy Mode there, keep it the same for both runs. Check: the table's Power row says "ac, Low Power Mode off" on both sides. A power mode that changed between the runs (pmset's powermode) shows as a warning.
6. **Nothing else heavy.** Quit the apps you can, above all those that use the GPU or much memory: games, video and photo editors, virtual machines, other model apps. Nothing else may ask Ollama or Osaurus anything during the runs: no chat, no agent, no phone, no other app. If hayfind runs on this Mac, stop its jobs for the test with `hayfind setup --unload`, and load them again afterwards with `hayfind setup --load all`. Check: before you start, Activity Monitor shows memory pressure in green and the CPU mostly idle. The script notes when Osaurus was busy at the start, and `combine` fails the pair's `runner_idle` check.
7. **Cool and awake.** Start with the Mac cool, not right after a build, a game or a long export, and leave it alone while the runs go. The run commands below start with `caffeinate -i`, which keeps the Mac from sleeping until the command ends. Check: the table's Thermal state row, at the start and the end of each run. `combine`'s `cool` check fails where macOS reported serious or critical, since macOS slows a hot Mac down.
8. **The default sizes and runs.** Leave out `--prompt-tokens`, `--runs` and `--max-tokens`, so reports from Macs with the same memory compare. The prompt sizes follow the Mac's memory: 1,024 and 4,096 tokens under 24 GB, 1,024 and 8,192 under 48 GB, and 32,768 as well from 48 GB. Each size runs three times, with answers of up to 256 tokens (64 for the repeated prompt). Check: `combine`'s `same_settings` check, and the sizes in the table's first column.
9. **One Mac, Ollama first.** Run both on the same Mac, one after the other: Ollama first, then Osaurus, and give `combine` Ollama's file first, so the result reads as Osaurus against Ollama. Check: `combine`'s `same_mac` check, and the table's first line, which names Osaurus against Ollama, in that order.
10. **The other settings as they are.** Leave the apps' other settings alone. In Osaurus that includes Streaming, Tokens Per Chunk (empty, or 1) and Sampling Defaults, under Server Settings. If you changed one, such as Ollama's context length or a prefill tuning in Osaurus, say so in the report. Check: where the script can read Osaurus's settings, the table's Notes name a Tokens Per Chunk above 1 by its setting's name, `generation.streamInterval`, and its Warnings name any size where an app's first token came late enough that its prefill reads more than 5% low.

## Run it

1. Make a folder for the test and get the script:

   ```bash
   mkdir -p ~/runner-speed/scripts
   cd ~/runner-speed
   curl -fsSL -o scripts/bench_runner_speed.py https://raw.githubusercontent.com/RazorII/hayfind/main/scripts/bench_runner_speed.py
   python3 scripts/bench_runner_speed.py run --help
   ```

   It's one file, so you can read it before you run it. In a checkout of this repository it's in `scripts/` already.

2. Fetch Ollama's copy, here for the 4B pair: `ollama pull qwen3.5:4b-nvfp4`.
3. Put Osaurus's copy in Osaurus's models folder, as `<org>/<repo>`. If Osaurus's Local Models list has it, download it there. Otherwise download it with Hugging Face's `hf` command. Osaurus's models folder is `~/MLXModels` on a new install, `~/Documents/MLXModels` on an older install that keeps its models there, or the folder you picked in Osaurus. If yours isn't `~/MLXModels`, put your folder in its place below: a model in a second folder can make Osaurus switch to that folder, and your other models then look missing.

   ```bash
   uvx --from huggingface_hub hf download mlx-community/Qwen3.5-4B-nvfp4 --local-dir ~/MLXModels/mlx-community/Qwen3.5-4B-nvfp4
   ```

   The script reads that folder's weight index, or the weights file's header, never the weights themselves, to see whether the model carries a draft head. For the DFlash 2 pair, download the drafter the same way into the test folder, `incoai/Qwen3.8-27B-DFlash2` into `~/runner-speed/Qwen3.8-27B-DFlash2`, and choose that folder as the DFlash 2 Drafter (rule 2).
4. Set Osaurus's Speculative Decoding for your pair (rule 2), close Osaurus's chat windows, and go through the other rules.
5. Run Ollama's copy, unload it, run Osaurus's copy, then combine the two runs and print the table:

   ```bash
   caffeinate -i python3 scripts/bench_runner_speed.py run --runner ollama --model qwen3.5:4b-nvfp4 --out ollama.json
   ollama stop qwen3.5:4b-nvfp4
   caffeinate -i python3 scripts/bench_runner_speed.py run --runner osaurus --model mlx-community/Qwen3.5-4B-nvfp4 --out osaurus.json
   python3 scripts/bench_runner_speed.py combine --out pair.json ollama.json osaurus.json
   python3 scripts/bench_runner_speed.py table pair.json
   ```

   Each run prints every sample as it ends, and a note when something can skew it. `--unload-other` on Osaurus's run unloads Ollama's model for you, in place of the `ollama stop` line. An `--out` file must not be there yet, so to run again, give new names or delete the old files first. `run --help` lists every option.

   If your Osaurus is exposed to the network, as pairing a phone does, its run stops and asks for an access key. Make one under Access Keys on Osaurus's Settings, Server page, then give it to that run this way (in zsh, the Mac's own shell), so it stays out of your shell's history:

   ```zsh
   read -rs 'OSAURUS_API_KEY?Osaurus access key: ' && export OSAURUS_API_KEY
   caffeinate -i python3 scripts/bench_runner_speed.py run --runner osaurus --model mlx-community/Qwen3.5-4B-nvfp4 --out osaurus.json
   unset OSAURUS_API_KEY
   ```

   The script sends the key to Osaurus only and never writes it. Delete the key in Osaurus when you're done.
6. Read the table (below), then report it.
7. Afterwards, put Osaurus's Speculative Decoding back as it was, load hayfind's jobs again if you stopped them, and delete the copies you don't keep: `ollama rm qwen3.5:4b-nvfp4`, and the model's folder in Osaurus's models folder. Osaurus's run ends with a note on its SSD cache, even a run that failed partway, unless Osaurus's settings show the cache off. The cache keeps what Osaurus cached of each test prompt on disk: to give that space back, open Osaurus's Settings, then Server, Server Settings, and under Cache click Clear SSD Cache. Your chats and models stay.

The exit code says how a step went: 0 done; 1 something failed (a request, a run, or a pair that isn't comparable, whose file is still written); 2 a mistake on the command line; 3 refused; and 4, from `combine` only, a pair compared on prefill only, as its pair in the table plans (below), whose file is written like any other. A refusal says why: a model loaded in the other app, an `--out` file that is already there, an address off this Mac, a cloud model, less than 10 GB of free disk, or private text (below).

## Reading the table

`table` prints the pair as Markdown, to paste into the report:

- A first line with the two apps and their versions, and the Mac's chip, memory, model and macOS version.
- What ran, for each app: its version, the model, its quantisation and size, the draft head and whether it drafted, the field that turned thinking off and any thinking it saw anyway, the power source, the thermal state at the start and the end, the short answers, the draft warm-up, and the date.
- Fairness: how many of the 13 checks held, and which failed and why. Decode isn't judged when, at any size, most answers ended before half of their limit.
- Notes, such as the matched pair's caveat or the DFlash 2 drafter Osaurus's settings named.
- Warnings, which name what can skew a pair without failing it:
  - a thermal state that isn't known, or power modes that differ;
  - answers that ended before half of their limit, since decode over a few tokens is noisy;
  - a sample more than 20% from its size's median, which the median would hide;
  - an app whose first token came late, so that its prefill reads low (the warning says by about how much, or that it can't be read), and its time for the same prompt again holds the same delay;
  - an app that drafts whose decode still rose after its warm-up;
  - prompts more than 5% off their size.
- The results, by prompt size: the size asked for, with each app's own count of the prompt's tokens, or those counts alone, as in "797 / 799 (asked for 1024)", where either is more than 5% off the size; prefill and decode; the time to the first token and to the same prompt again, reported, not judged; and the Overall rows, each the median of the sizes' ratios.

Second / first is Osaurus's rate over Ollama's: 1.00 is the same speed, and 1.25 a quarter faster. For the two times it is Osaurus's time over Ollama's, so above 1 means Osaurus took longer. The verdicts:

- **faster**: Ollama reaches less than 90% of Osaurus's rate, a ratio above 1.111 (1 / 0.9);
- **about as fast**: each reaches at least 90% of the other's rate, a ratio from 0.900 to 1.111;
- **slower**: Osaurus reaches less than 90% of Ollama's rate, a ratio below 0.900;
- **not comparable**: a check that touches that measure failed.

The table rounds a ratio to two decimals, so a 1.11 there can be either of the first two: the Verdict column decides.

The last line says "comparable" when all 13 checks held. On the 27B NVFP4 pair it says "not comparable on decode; prefill judged" by design: the two drafting checks fail, and on Osaurus's stream the checks on how an app sends its tokens and on the answers' length can fail too. All of these touch decode only, so decode is not comparable and prefill is judged. The Notes then also say "prefill only, as planned", and `combine` exits 4 rather than 1, so a script can tell this planned result from a failure. It exits 1 instead, and the last line says "not comparable", if a check that touches prefill fails as well, such as thinking left on, or if a warning says an app's prefill can't be read. That pair is worth sending all the same, and so is a pair that failed other checks, since it shows what went wrong.

## Report it

Open a [runner speed report](https://github.com/RazorII/hayfind/issues/new?template=4-runner-speed.yml), paste the table, and drag `pair.json` into its field. The form also asks what the script can't see: Osaurus's Speculative Decoding as you set it, what else was running, any setting you changed, and whether the Mac got hot.

`pair.json` holds both runs: the Mac's model, chip, memory and macOS version; the power source, Low Power Mode, power mode and thermal state; the free disk at the start and the end of each run, in whole GB; the two apps' versions; the models, their draft heads and how each drafted, with which DFlash 2 drafter Osaurus's settings named (its repository, revision and weights hash, where the script can read them, never its folder) and whether Osaurus's SSD cache was on; the settings, every sample and the medians, with when each answer's first pieces of text arrived and Osaurus's own speed figure; the 13 checks; the SHA-256 of the script that made them; and the date, without the time.

The script keeps out what could say who you are or where. `combine` refuses a file holding your home folder or any other `/Users/<name>` path, a path in a model id or an app's name or version, your account's name or full name, your Mac's names, a time of day or a time zone, an email address or a network address, and any other name you give it with `--refuse`. It copies into the pair only what `run` writes, and the table says how much else it left out. `table` refuses the same.

Everything in an issue is public, as [SUPPORT.md](../SUPPORT.md#what-never-goes-in-an-issue) says, so read the table and the file before you post them. Never post the access key, either app's logs or chats, a screenshot of either app's settings where a folder's name or path shows (the DFlash 2 Drafter row shows the folder's name), or `system_profiler` output, which holds the Mac's serial number. Osaurus keeps the requests it answers in its Activity Log; the script's hold only its filler text.

If you say yes on the form and `pair.json` passes our check, we add it to the repository and its row to [All runs](benchmarks.md#all-runs), with your GitHub username if you ask for it. You can ask in the issue later for us to take it out or to drop your username, but the repository's history keeps what we added.

## How the result is used

About as fast means each app reaches at least 90% of the other's rate, the same bar the verdicts use.

The guide drops the way with Ollama when all three of these hold:

1. Reports from at least three Macs that differ in chip or memory, a 16 GB Mac among them, say "about as fast" or "faster" in the Overall rows, for prefill and for decode. A report whose decode row says "not comparable", as the 27B NVFP4 pair's does, counts for prefill only. The 4B pair's decode counts as well: part of its gap comes from Ollama's copy, not its engine, but it is the only pair a 16 GB Mac can run, and it is the speed such a Mac gets from each app.
2. No report says "slower" in an Overall row, unless a newer report from a Mac with the same chip and memory, on newer versions of both apps, says otherwise.
3. A rerun on our own Mac, with the newest versions of both apps that the reports used, agrees.

Until then the guide keeps both ways. A report that says slower counts as much as one that says faster.
