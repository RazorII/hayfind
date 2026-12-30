# <img src="https://raw.githubusercontent.com/RazorII/hayfind/main/claude-plugin/.claude-plugin/icon.png" alt="hayfind icon" width="40" height="40" align="top"> hayfind
[![release](https://img.shields.io/github/v/release/RazorII/hayfind?sort=semver)](https://github.com/RazorII/hayfind/releases) [![license](https://img.shields.io/github/license/RazorII/hayfind)](LICENSE) [![test](https://github.com/RazorII/hayfind/actions/workflows/test.yml/badge.svg)](https://github.com/RazorII/hayfind/actions/workflows/test.yml) ![platform](https://img.shields.io/badge/platform-macOS%20(Apple%20silicon)-black?logo=apple) [![Agent Skills](https://img.shields.io/badge/Agent%20Skills-compatible-0A7CFF)](https://github.com/agentskills/agentskills) [![MCP](https://img.shields.io/badge/MCP-server-0A7CFF)](#ways-to-use-it)

Search what is on your Mac by meaning: your files, your Claude conversations and, if you want, Apple Notes and Reminders. hayfind builds an index on your own Mac, keeps it up to date in the background while you aren't using the machine, and answers searches from the command line, from apps on your Mac such as Osaurus with a model that runs on the Mac, and from Claude. The index and every search stay on the Mac. With a local model the answers stay there too; with Claude, what Claude reads from your results goes to Anthropic, like the rest of the conversation.

It finds things the way you remember them, not the way you saved them: "the butter churn that fit the pantry shelf" finds the conversation where you chose it, even if none of those words is in the file name. Exact search (quoted phrases, file names, numbers) works on every Mac; search by meaning uses a small language model that runs on the Mac's own GPU.

## What you need

- A Mac with Apple silicon (the model tiers are measured on it; `hayfind doctor` warns on any other Mac).
- The Command Line Tools (`xcode-select --install`), which bring the system Python, `/usr/bin/python3`. The parts of hayfind that read your files run on it, with the standard library only.
- [uv](https://docs.astral.sh/uv/) 0.12.22 or later, which installs hayfind and, for search by meaning, makes the separate Python environment the model runs in. An older uv can't download the Python 3.14.8 that environment runs on, and `hayfind setup --venv` stops and says so: `uv self update` (or `brew upgrade uv`, when Homebrew installed it) brings it up to date. A uv set not to download Python on its own (`python-downloads`) needs `uv python install 3.14.8` first, and one set to `never` refuses that too: set it to `manual` first.
- [Homebrew](https://brew.sh), with [gitleaks](https://github.com/gitleaks/gitleaks) and poppler installed and linked (`brew install gitleaks poppler` does both). gitleaks scans every document for secrets before it is stored, and `pdftotext` from poppler reads PDFs. hayfind looks for them on your PATH, then in Homebrew's folder.
- Disk space: a few MB for hayfind itself, and about 80 MB more when uv downloads its own Python 3.14. Search by meaning takes about 2 to 34 GB more, by tier (see [Tiers](#tiers)), and runs on uv's own Python 3.14.8, which `--venv` downloads if uv doesn't have it yet, even when Homebrew's Python 3.14 is installed. The index comes on top and grows with what you index.

hayfind is tested with gitleaks 8.30.1, and `hayfind doctor` warns when yours is another version. Redaction cuts each secret out at the position gitleaks reports, so every scan also checks where gitleaks reports markers that hayfind planted in the text. If your gitleaks reports them anywhere else, the index job stores nothing from that scan and alerts you.

## Install

Four lines in Terminal, with [Homebrew](https://brew.sh) installed:

```
brew install uv gitleaks poppler
uv tool install --python 3.14 hayfind
uv tool update-shell
~/.local/bin/hayfind setup
```

uv gets hayfind from PyPI: `pypi.org`, which sends the file from `files.pythonhosted.org`. The same wheel is attached to the GitHub release, which can't be changed once it's published, and the release page lists its SHA-256. To install that file instead, use this as the second line:

```
uv tool install --python 3.14 https://github.com/RazorII/hayfind/releases/download/v0.1.7/hayfind-0.1.7-py3-none-any.whl
```

From 0.1.7 on, you can check that a wheel you downloaded from the release is the one GitHub Actions built from the release's tag: run `gh attestation verify <wheel> --repo RazorII/hayfind`.

uv puts the `hayfind` command in `~/.local/bin`, and `uv tool update-shell` adds that folder to your PATH in the startup file of the shell you use (`~/.zshenv` for zsh, the Mac's default). A new Terminal window then finds `hayfind` by its name. Until you open one, `~/.local/bin/hayfind` runs it, as the last line does.

`hayfind setup` asks what it needs on five screens: this Mac and its search model, the apps, the folders, when to do the work, and the plan. Enter takes what a screen suggests. Your settings are written only after your yes on the last screen. A yes on the first screen downloads the search model at once, so setup can time it on your Mac. If you stop later, setup removes what it can tell it downloaded, and names what it leaves. After an upgrade, it first shows what's new.

While it counts your files, macOS may ask whether Terminal may open a folder. That answer is for Terminal only. If you say no, the folder stays in the list without a count.

To set hayfind up without questions, for example from a script, name the folders yourself (`~/Notes` stands for the folder you want indexed, and it must exist already):

```
hayfind setup --plan --root ~/Notes --venv --load all   # what the next line would do; writes nothing
hayfind setup --root ~/Notes --venv --load all
```

Either way, setup makes the state folder `~/.hayfind` (private to you, and excluded from Time Machine), writes your profile to `~/.config/hayfind/profile.json`, copies hayfind's code from where uv installed it into the state folder, where the background jobs run it, and renders three background jobs: the index job (every 15 minutes), the search server (started when a search asks for it) and a daily freshness check. You can run it again at any time. On a Mac that's set up, the screens start from your settings, and pressing Enter five times changes nothing.

- `--root PATH` names a folder to index. Repeat it for more folders. To add one later, run setup again with `--root`, or `hayfind locations add PATH`. Setup tells you which of them macOS protects (see Full Disk Access below).
- `--venv` makes the model's Python environment with uv and downloads the pinned model weights for your tier (`--models` does the download on its own); on tier 1 that is about 1.3 GB in all, or about 0.8 GB on a Mac with 12 GB or more, where tier 1 runs voyage-4-nano. Leave it out for exact search only.
- `--load all` installs and starts the three jobs. Without it nothing is loaded: you can read the rendered jobs in `~/.hayfind/launchd/` first. `--unload` takes them out again.

Then check it, and search:

```
hayfind doctor                          # checks the setup, changes nothing
hayfind status                          # what is indexed, when the job last ran, which sources it can read
hayfind config                          # your settings: folders, apps, model, schedule
hayfind search "the butter churn that fit the pantry shelf"
hayfind search --exact "QT-2718"
hayfind search --source chat --since 2026-01-01 "grinder settings"
hayfind search --in ~/Projects/plan "grinder settings"
hayfind show <id>                       # one result in full
```

You choose in setup when the first full index runs: when the Mac is idle and on power (the default), at night, or now. The night is 01:00 to 06:00 unless you choose other hours, in setup or later with `hayfind schedule set night=23:00-07:00 --apply`. `hayfind status` shows how far it has got and, when it isn't running, what it waits for. Exact searches (`--exact`) work from the start; search by meaning works once the first embed has run, on whatever is embedded so far. If you chose a later time and want the index now after all, or set hayfind up without `--load`, run `hayfind collect`, then `hayfind embed run --full` for search by meaning, with the Mac on power.

The search server loads the model on the first search it answers, and leaves after 10 minutes without a request. So a search after a pause waits while the model loads: about 7 seconds for tier 1's model on an M1 MacBook Air with 16 GB. Searches less than 10 minutes apart don't wait.

## Upgrade

From 0.1.6 or earlier, once:

```
uv tool install --force --python 3.14 hayfind
hayfind setup --load all
hayfind doctor
```

uv remembers where a tool came from. Versions up to 0.1.6 were installed from a file on GitHub, so this line moves yours to PyPI. For every version after that:

```
uv tool upgrade hayfind
hayfind setup --load all
hayfind doctor
```

When it's done, `hayfind setup --load all` lists what's new: what needs you, what you can set, with what it is now and the command that changes it, and what works by itself. `hayfind whats-new` shows it again at any time, and there you change a setting by typing its number. If you upgrade without that line, `hayfind status` and searches in Terminal remind you until you've seen it.

Your settings stay as they are. The first time you change a folder with one of the new commands or in `hayfind setup`, hayfind puts your folders and what you leave out into one list. It shows you the plan first: everything the new list does differently, and how many documents that brings into the search or takes out of it.

After the upgrade from 0.1.6, hayfind reads your files once more: Markdown, text, HTML and Word files in a normal run of the index job, PDFs and mail when it does the big jobs. If your schedule never allows big jobs (`light` in 0.1.6), PDFs and mail wait. The [release notes](https://github.com/RazorII/hayfind/releases) say why, and how long the PDFs and mail took on a MacBook Air.

An app you switched off isn't found any more, also when 0.1.6 still showed what it had read from it. `hayfind config` says how many entries are hidden.

Searches can now also find files by name that hayfind can't read, such as photos. On a Mac you upgrade, that's off until you turn it on: it's number 1 in `hayfind whats-new`. Files that one of your documents mentions are listed with that document either way.

If you use Osaurus, run `hayfind mcp connect osaurus --apply` once, so its hayfind agent gets the new `link` tool. The agent keeps its model. If you use Claude Desktop with hayfind, quit it once and open it again: until then it doesn't have that tool.

### Going back to 0.1.6

Once your folders are in 0.1.7's new list, 0.1.6 can't read your settings, and says so. Before you go back, copy `~/.hayfind/profile-for-0.1.6.json` over your profile. It holds your folder list as it is today, in the form 0.1.6 reads.

```
cp ~/.hayfind/profile-for-0.1.6.json ~/.config/hayfind/profile.json
uv tool install --force --python 3.14 hayfind==0.1.6
hayfind setup --load all
```

Seven things can't be written in that form:

- Big jobs or new files at night only, and the hours you set for that. 0.1.6 does the big jobs whenever the Mac is idle and on power, and adds new files all day. If you never allow big jobs, that stays so.
- A folder you brought back inside one that's left out, by you or by default, such as iCloud Drive inside ~/Library, or a hidden folder. 0.1.6 leaves it out and takes its documents out of the index. They're read again when you come back to 0.1.7.
- What you left out by name, such as `*.log`. 0.1.6 indexes it again.
- An app you switched off. 0.1.6 stops reading it too, but searches find what was read from it again, unless you deleted that.
- Notes and Reminders, if you index your whole home folder, and your Claude Code conversations, if you keep their folder in ~/Library. 0.1.6 still finds what hayfind has read from them, but doesn't update them: in its settings they're switched off.
- Apps and photo or music libraries inside a folder you index. 0.1.6 reads the text files in them.
- The first folder in your list, if you've narrowed it, such as `Documents` to `Documents/Work`. 0.1.6 reads its files once more, under new names, and those of the folder that comes first after it. Your marks on them don't count there, and one may show on another file.

If you've just left out a folder, wait until `hayfind status` says that nothing is waiting to be removed. Until then 0.1.6 would still find what was in it. If you changed the profile by hand, let the index job run once before you copy the file, so your change is in it. If the file isn't there, 0.1.7 hasn't changed your settings, and you can leave out the first line.

When you install 0.1.7 again, your folder list, your apps and your hours are as they were, except for what you changed in 0.1.6 meanwhile. To install it again, use the first two lines under *Upgrade*: `uv tool upgrade` stays at 0.1.6 after this.

## Use it with Claude

hayfind has a plugin for Claude Code: ask Claude to find something you wrote, read, saved or talked about, and it runs the search, reads the results and tells you where the answer is. In a Claude Code conversation:

```
/plugin marketplace add RazorII/claude-plugins
/plugin install hayfind@razorii
```

Install hayfind first, as in [Install](#install): the plugin doesn't install it, and if it's missing, Claude points you back there. [claude-plugin/README.md](claude-plugin/README.md) says what the plugin runs and connects to, and which permission rules let Claude search without asking you each time.

Claude tells you where each file is: in iCloud Drive, in Documents, or the folder it's in. A file in iCloud Drive can come with a link. It opens on an iPhone or iPad, not on the Mac, and the Claude iPhone app doesn't open it, so go by the place.

Claude reads the results it uses, so what it reads goes to Anthropic like the rest of the conversation. On the iPhone, Claude Code's [Remote Control](https://code.claude.com/docs/en/remote-control) lets the Claude app carry on a session that runs on the Mac.

## Ways to use it

The index and every search stay on the Mac whichever way you ask. What differs is who reads the results: you, Claude, or a model that runs on the Mac.

- **The terminal.** `hayfind search` and `hayfind show`, as above. Nothing leaves the Mac.
- **Claude.** The plugin ([Use it with Claude](#use-it-with-claude)) lets Claude Code search for you, also from the iPhone through Remote Control. `hayfind mcp` (below) lets Claude Desktop search too, in its chat and in Cowork, on the Mac. Remote Control needs a Claude subscription, not an API key, and the Mac has to be awake. Either way, what Claude reads from your results goes to Anthropic.
- **A local model in Osaurus, also from the iPhone.** [Osaurus](https://osaurus.ai) is a Mac app that runs AI agents with the tools you give them, here with a model that Osaurus runs itself, or one in [Ollama](https://ollama.com) on the same Mac. Its iPhone app (a free beta on TestFlight, iOS 26 or later) talks to those agents, and there a file in iCloud Drive comes with a link: press and hold it, then choose Open, and the file opens in the Files app. The results go to that model and, when you ask from the phone, to your phone: directly on the same network or, with Osaurus's Anywhere (Beta) switched on, through Osaurus's servers, end-to-end encrypted, as [its docs](https://docs.osaurus.ai/devices) describe.

`hayfind mcp` is the MCP server (Model Context Protocol, the standard way an app gives its model tools) behind Claude Desktop and Osaurus. It has three tools, `search`, `read` and `link` (where a file is, and a link to it when it has one), and nothing that changes or forgets anything. The app starts it as you. It asks hayfind's search server the way the `hayfind` command does, so it opens no network port, and hayfind's own model runs only in that server, never under the app. `hayfind mcp connect claude-desktop --mcpb` makes an extension that Claude Desktop installs. `hayfind mcp connect osaurus --apply` shows what it would change in Osaurus, asks you, and hands the settings to Osaurus's own command. Without `--mcpb` or `--apply`, both only print the settings (for Osaurus, name the model with `--model`). hayfind never edits another app's files itself. [docs/other-apps.md](docs/other-apps.md) has the steps, the checks and the traps, with the versions they were tested on.

Know what that hands over: an app connected to `hayfind mcp` can search and read everything hayfind indexes. While finding files by name is on, it can also find the names of files hayfind can't read, such as photos and videos, in the folders you index. A file that one of your documents mentions is listed with that document either way. Connect only apps you trust with all of it, keep an Osaurus agent that has these tools on a model that runs on the Mac, and don't share that agent with anyone.

An app can also help you set hayfind up, if you connect a second server for it: `hayfind mcp connect claude-desktop --setup`. It sees your settings and how many files your folders hold, and it can prepare a change to the folders, the apps, the schedule, the model, what search by meaning gets ready first or whether files are found by name, and to nothing else. It can't make the change. hayfind gives you a line to run in Terminal, `hayfind config apply ID`, which shows you the plan and asks before it changes anything. [docs/other-apps.md](docs/other-apps.md#setting-hayfind-up-from-an-app) says what the app sees, and what this doesn't protect you from.

## Tiers

Setup picks a tier from the Mac's memory, and says so when the first index needs most of that memory free. `hayfind models check` shows the same at any time, for your model or another one. The tier decides which model embeds your text, and on tier 1 the memory also decides which of its two models; you can change either later with `hayfind profile set-tier`, and hayfind then builds the new index beside the old one and switches only when it is complete.

| Tier | Mac memory | Search by meaning | Peak memory while indexing | Disk for the model |
|---|---|---|---|---|
| 0, exact | any | none: exact search only, no model, no extra environment | none | none |
| 1, small | under 12 GB | F2LLM-v2-0.6B (voyage-4-nano as an option for text mostly not in English) | about 3 GB | about 2.3 GB |
| 1, small | 12 to 23 GB | voyage-4-nano (F2LLM-v2-0.6B as an option) | about 4 GB | about 1.8 GB |
| 2, medium | 24 to 47 GB | F2LLM-v2-4B | about 12 GB | about 9 GB |
| 3, large | 48 GB and up | Nemotron-3-Embed-8B, with the Nemotron-3.5-Rerank-8B reranker | about 24 GB, the reranker about 25 GB more | about 34 GB |

The disk column is the model's Python environment, about 1.1 GB on every tier that runs a model, plus the pinned weights: 1.2 GB for F2LLM-v2-0.6B and 0.7 GB for voyage-4-nano on tier 1, 8.1 GB on tier 2 and 32.7 GB on tier 3. `hayfind setup --plan` shows the download for your profile before anything is fetched.

Every model is pinned to an exact revision, and the model libraries to exact versions, so an update can't quietly change your index. Only one model runs at a time. `hayfind models show` prints what your profile runs.

A search by meaning is a full search unless you ask for `--fast`. On tier 3 a full search has the reranker reorder its top 20 results; tiers 1 and 2 have no reranker, so there both are the same search. The reranker costs about 25 GB more memory, and a warm full search takes about 6 to 12 seconds where a fast one takes about 0.2 seconds ([Benchmarks](#benchmarks)), for a small gain in ranking: 0.009 nDCG@10 on SciFact, and a small gain on the maintainer's own searches so far. `hayfind profile set-reranker off` turns it off, so a full search answers as a fast one does; `hayfind profile set-reranker on` turns it back on.

The index job starts every 15 minutes and decides what to do. On battery, in Low Power Mode, when the Mac is hot or short of memory, or in your quiet hours, it waits. Otherwise it collects new text, and `hayfind schedule` says when the rest happens:

- **New and changed files** are added within 15 minutes, a few minutes of work at background priority. Or only when the Mac is idle, or at night.
- **Big jobs** (the first index, or a new one after you change the model) run when the Mac is idle and on power, and stop when you come back. Or at night.
- **"Now" in setup** builds the first index at once, also while you use the Mac. It still stops on battery, or when the Mac gets hot or short of memory, and goes on later.
- **At night** means 01:00 to 06:00, for both, until you choose other hours: in setup, or with `hayfind schedule set night=23:00-07:00 --apply`.

A search always comes first: a running batch gives the GPU back to it. While a job runs, hayfind keeps the Mac from going to sleep on its own. It never wakes a sleeping Mac, and a MacBook you close still sleeps. `hayfind pause 1h` stops the work for an hour, `hayfind pause tonight` until morning, and `hayfind pause off` ends the pause.

## Benchmarks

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

Each figure comes from one run. The first search varies from run to run: `air-t1` took 4.70 s with 0.1.6 and 6.27 s with 0.1.7, `pro-t2` 5.48 s and 4.29 s. The scores are the same as with 0.1.6 (tier 3: as with the pre-release of 0.1.0, the last time we ran it).

[docs/benchmarks.md](docs/benchmarks.md) says how the runs went and how to rerun them, with the install, memory, disk and heat figures and what the numbers don't show, and the raw results are in [docs/benchmarks/scifact/](docs/benchmarks/scifact/), a file per run.

## Full Disk Access

Whether hayfind needs it depends on your folders. Documents, Desktop and iCloud Drive, which setup suggests, need it. Your Claude conversations (`~/.claude`) and folders outside the places macOS protects, such as `~/Notes`, are read without it.

You can finish setup without it. hayfind then indexes the folders it can read, and setup, `hayfind status` and `hayfind doctor` name the ones that wait.

If setup said `no Full Disk Access needed` for each folder you index, and you don't index Notes or Reminders, you can skip the rest of this section and the Full Disk Access steps setup and `hayfind doctor` print. The `needs full_disk_access` doctor prints beside a reader is what that reader needs for the places macOS protects, not a sign that your folders need it.

macOS protects `~/Documents`, `~/Desktop`, `~/Downloads`, iCloud Drive, other volumes, Notes and Reminders. A folder there reads as denied in `hayfind status` and `hayfind doctor` until you grant access, and nothing of it is deleted from the index meanwhile. To index those places, grant Full Disk Access to `/bin/bash`, the program launchd starts the index job with:

1. Open System Settings, then Privacy & Security, then Full Disk Access.
2. Click +, press Command-Shift-G, type `/bin/bash`, click Open, and make sure its switch is on.

Know what that grants: every bash script launchd starts, or an app runs through bash, can then read every file on this Mac, not only hayfind's job. If that is more than you want, keep your notes in a folder macOS doesn't protect (for example `~/Notes`) and leave Full Disk Access alone.

Prove the grant from launchd, never from a terminal (a terminal run uses the terminal's own permission):

```
echo verify > ~/.hayfind/run/manual-run
launchctl kickstart -k gui/$(id -u)/io.github.razorii.hayfind.index
```

When that run has ended, `hayfind status` shows access ok for every protected source you chose, and `~/Library/Logs/hayfind/launchd.err.log` holds no "Operation not permitted". A source still denied: switch `/bin/bash` off and on again in that list, then prove it again.

## Privacy

Nothing leaves the Mac: hayfind reads, indexes and searches on your Mac only. It has no telemetry, no account and no server of its own. The model libraries run offline. Only installing, upgrading and setting up download anything: uv fetches hayfind from `pypi.org` and `files.pythonhosted.org` (or from `github.com` and `release-assets.githubusercontent.com`, if you install the release's file), and a Python 3.14 from `releases.astral.sh` when your Mac has none uv can use; setup fetches the model's Python packages (and Python 3.14.8 when uv doesn't have it) and the pinned model weights from Hugging Face. Credential stores, browser profiles and password managers are never indexed, whatever the profile says, and secrets found in text are redacted before they are stored. An app you connect, such as Claude Desktop or Osaurus, decides for itself what happens to the results it gets: see [Ways to use it](#ways-to-use-it). Fetching the web pages your conversations link to is off by default (it would send those addresses out); you can turn it on in the profile. [PRIVACY.md](PRIVACY.md) has the details.

## Your profile

`~/.config/hayfind/profile.json` holds every choice: the folders you index and leave out (`locations`), the apps (`sources`), the tier and its models, the schedule, and how alerts reach you (a macOS notification by default). You don't have to edit it by hand:

```
hayfind config                                  # your settings, on one page
hayfind config why ~/Documents/Taxes            # is this folder indexed, and which rule decides
hayfind locations add ~/Projects                # index one more folder
hayfind exclude ~/Documents/Taxes               # leave a folder out
hayfind exclude --name "*.log"                  # leave files out by name, everywhere
hayfind apps off reminders                      # stop reading an app
hayfind schedule set big=night                  # do the big jobs at night, 01:00 to 06:00
hayfind schedule set night=23:00-07:00          # other hours for the night
hayfind config undo                             # show the last change and take it back
```

A command that changes something shows its plan and writes nothing until you run it again with `--apply`. That is your yes. A few always ask in Terminal as well: `hayfind config apply`, `hayfind config undo`, taking a left-out folder off the list, a plan that deletes text only hayfind still has, a change that would read something your command didn't name, and settings that run a program, read a password or send something. The plan says how many documents would come in or go out, and with `--apply` the command prints that number as it writes. What you leave out can't be found any more once you apply it. The files themselves stay where they are. A folder can be brought back, also one inside a folder you left out: `hayfind locations include ~/Documents/Taxes/2026`. An app you switch off is hidden from searches at once, and hayfind asks separately whether to delete what it had read. If you said no, run `hayfind apps off` again and it asks again. `hayfind config undo` shows what it would take back. An empty file named `.hayfind-ignore` keeps its folder out whatever the list says.

A profile from 0.1.6, with `roots` and `exclude.paths`, keeps working as it is. [docs/contracts.md](docs/contracts.md) describes every key, and what a plug-in can add: your own readers, page fetchers, alert backends and setup or status hooks, in a folder the profile names in `plugin_paths`.

## Uninstall

```
hayfind setup --unload        # stops and removes the three jobs
uv tool uninstall hayfind     # removes the hayfind command
rm -rf ~/.hayfind ~/.config/hayfind ~/Library/Logs/hayfind
```

The model weights stay in the Hugging Face cache (`~/.cache/huggingface/hub`) until you remove them; if you granted `/bin/bash` Full Disk Access, switch it off in System Settings. The PATH line `uv tool update-shell` wrote stays in your shell's startup file, for uv's other tools. uv also keeps every Python 3.14 it downloaded and its package cache; `uv python uninstall 3.14` and `uv cache clean` remove them, if nothing else of yours uses them.

## What's planned

What the next release will hold is in [What's next](https://github.com/RazorII/hayfind/issues/3), updated whenever the plan changes. What each release changed is in its notes, under [Releases](https://github.com/RazorII/hayfind/releases).

Smaller things you can run into today, with what to do meanwhile, are in SUPPORT.md's [Known and planned](SUPPORT.md#known-and-planned).

Nothing here has a date yet.

- Spreadsheets and presentations: `.xlsx`, `.pptx`, `.xls`, `.ppt` and `.csv`. A sheet or CSV whose rows are records, such as orders or transactions, can also be read row by row, so a search lands on the one row. You choose which files, and `hayfind status` suggests ones that look like records.
- Text in images and scans: screenshots, photos of documents or labels, and scanned PDFs without a text layer are read with OCR when they are indexed, so a search finds the words in them. The text goes into hayfind's index only: nothing is written beside your files and no copy is made. Photos without text are skipped.
- Searchable PDFs, if you want them: in folders you name, hayfind runs [pdfintake](https://github.com/RazorII/pdfintake) on scanned PDFs, so each file gets its own text layer, in place. Files that must stay exactly as they are (signed or certified PDFs, PDF/A, password-protected files) are never changed: they get a searchable copy in hayfind's own folder that links back to the original. Setup already asks where the text of scans should go, and keeps your answer until then.
- Recordings: a reader for the transcripts [audiointake](https://github.com/RazorII/audiointake) makes on your Mac, so each hit points to the moment it was said and you can filter by speaker. It finds recordings in a folder you name and starts audiointake on them itself. The transcripts go in hayfind's own folder and link back to each recording, or beside the recordings if you prefer. Transcripts in a folder you index are already found today, as Markdown.
- More sources: Apple Mail, Messages, Safari bookmarks and Reading List (only those two, never your browsing history), and the text of what was on screen if you run [screenpipe](https://github.com/screenpipe/screenpipe). Mail, Messages and Safari need Full Disk Access, as Notes and Reminders do.
- Your chats in [Osaurus](https://osaurus.ai), indexed like your Claude Code conversations, so a search finds what was said in them.
- YouTube videos linked in your conversations, in Claude Code or in Osaurus: their transcripts are indexed, so a search finds what was said in them. Only videos that come up in a conversation, never your watch history, and only with page fetching on (`pages.fetch`), which sends the links off the Mac.
- Links that open a file on the Mac. Today every file in a result says where it is, and a file in iCloud Drive can have a link that opens it on your iPhone or iPad. When an app reads the file, it also gets the link to its folder.
- Transcripts and scans that lead back to their original: a hit in a transcript or in a scan's text also gives you the recording or the image it came from.
- Links that open a note in Notes or a reminder in Reminders, once a test shows that Apple's own links for them still work on the iPhone. Apple doesn't document them.
- Your calendar as a source, with a link that opens the event's day in Apple Calendar or in Fantastical, whichever you use. Neither app has a link that opens a single event.
- Later: folders in Google Drive, Dropbox, OneDrive and other online storage, read through [rclone](https://rclone.org) if you use it. You sign in with rclone and choose the folders. hayfind fetches new and changed files one at a time, keeps their text in its index on your Mac and deletes the copy. Off unless you turn it on. We're still working out the details: which defaults suit most people, and which choices you get.
- Later: smaller archive copies of recordings that are already transcribed, if you turn it on: spatial audio kept as stereo, a conversation as mono. The original is kept for a while before it goes.
- Later: a local HTTP endpoint on `127.0.0.1`, with its own key for each app or agent, and pools that limit a key to some sources and folders.
- Later: a small helper app that setup builds and signs on your Mac, so Full Disk Access goes to that one app instead of to `/bin/bash`.
- Later: search for pictures by what they show, as a separate module, once an evaluation has picked the model.

### Only if a test shows it

These depend on a test result, so they may never happen.

- Searches by meaning that also weigh exact-word matches, if tests on the benchmark sets show they find more without pushing the best result down. 0.1.6's measurements are in [Fused with exact search](docs/benchmarks.md#fused-with-exact-search).
- Shorter search results for the model to read, so answers come faster, only where tests show the answers keep their facts.
- Osaurus without the Ollama option. The guide starts with a model that Osaurus runs itself, and has a second way with a model in Ollama, which can be faster. If tests on the same Mac show Osaurus running the same model (Qwen or another) about as fast as Ollama, or faster, the guide drops the second way. Until then it keeps both.

If you have both apps on a Mac with Apple silicon, you can run that test yourself: [docs/runner-speed.md](docs/runner-speed.md) has the steps and the rules for a fair run. Send us what you get, faster or slower, in a [runner speed report](https://github.com/RazorII/hayfind/issues/new?template=4-runner-speed.yml).

## Contributing and security

To report a bug or a search that missed, or to tell us how hayfind ran on your Mac, see [SUPPORT.md](SUPPORT.md): it says what a report needs, what never goes in one, and which Macs and setups we most want to hear from. To change the code, see [CONTRIBUTING.md](CONTRIBUTING.md). Report a security problem privately, as [SECURITY.md](SECURITY.md) says, not in a public issue.

## Licence

MIT, see [LICENSE](LICENSE), except `src/hayfind/voyage_model.py`, which is under the Apache License 2.0. [THIRD-PARTY.md](THIRD-PARTY.md) has its licence and the notice for the gitleaks rules hayfind adapts.
