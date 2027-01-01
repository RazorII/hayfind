# Using hayfind

The README's [Install](../README.md#install) gets hayfind running. This page has the rest: what setup asks and makes, when the index is built, what hayfind reads, and how to change your settings.

## Setup

`hayfind setup` asks what it needs on five screens: this Mac and its search model, the apps, the folders, when to do the work, and the plan. Enter takes what a screen suggests. Your settings are written only after your yes on the last screen. A yes on the first screen downloads the search model at once, so setup can time it on your Mac. If you stop later, setup removes what it can tell it downloaded, and names what it leaves. After an upgrade, it first shows what's new.

While it counts your files, macOS may ask whether Terminal may open a folder. That answer is for Terminal only. If you say no, the folder stays in the list without a count.

### Without questions

To set hayfind up without questions, for example from a script, name the folders yourself (`~/Notes` stands for the folder you want indexed, and it must exist already). The first line shows what the second would do, and writes nothing:

```
hayfind setup --plan --root ~/Notes --venv --load all
hayfind setup --root ~/Notes --venv --load all
```

- `--root PATH` names a folder to index. Repeat it for more folders. To add one later, run setup again with `--root`, or `hayfind locations add PATH`. Setup tells you which of them macOS protects (see the README's [Full Disk Access](../README.md#full-disk-access)).
- `--venv` makes the model's Python environment with uv and downloads the pinned model weights for your tier (`--models` does the download on its own); on tier 1 that is about 1.3 GB in all, or about 0.8 GB on a Mac with 12 GB or more, where tier 1 runs voyage-4-nano. Leave it out for exact search only.
- `--load all` installs and starts the three jobs. Without it nothing is loaded: you can read the rendered jobs in `~/.hayfind/launchd/` first. `--unload` takes them out again.

### What setup makes

With the screens or without, setup makes the state folder `~/.hayfind` (private to you, and excluded from Time Machine), writes your profile to `~/.config/hayfind/profile.json`, copies hayfind's code from where uv installed it into the state folder, where the background jobs run it, and renders three background jobs: the index job (every 15 minutes), the search server (started when a search asks for it) and a daily freshness check. You can run it again at any time. On a Mac that's set up, the screens start from your settings, and pressing Enter five times changes nothing.

### uv and Python

An uv older than 0.12.22 can't download the Python 3.14.8 that the model's environment runs on, and `hayfind setup --venv` stops and says so: `uv self update` (or `brew upgrade uv`, when Homebrew installed it) brings it up to date. A uv set not to download Python on its own (`python-downloads`) needs `uv python install 3.14.8` first, and one set to `never` refuses that too: set it to `manual` first.

hayfind itself takes a few MB, and about 80 MB more when uv downloads its own Python 3.14. Search by meaning runs on uv's own Python 3.14.8, which `--venv` downloads if uv doesn't have it yet, even when Homebrew's Python 3.14 is installed.

The parts of hayfind that read your files run on the system Python, `/usr/bin/python3`, with the standard library and two small libraries that come with hayfind, so there is nothing more to install for them.

## The first index

You choose in setup when the first full index runs: when the Mac is idle and on power (the default), at night, or now. The night is 01:00 to 06:00 unless you choose other hours, in setup or later with `hayfind schedule set night=23:00-07:00 --apply`. `hayfind status` shows how far it has got and, when it isn't running, what it waits for. Exact searches (`--exact`) work as soon as the first files are collected; search by meaning starts while the index is still being built, on the text that is ready so far. If you chose a later time and want the index now after all, or set hayfind up without `--load`, run `hayfind collect`, then `hayfind embed run --full` for search by meaning, with the Mac on power.

hayfind loads the model for the first search, and unloads it after 10 minutes without a request. So a search after a pause waits while the model loads: about 7 seconds for a tier 1 model on an M1 MacBook Air with 16 GB. Searches less than 10 minutes apart don't wait.

## When the work happens

The index job starts every 15 minutes and decides what to do. On battery, in Low Power Mode, when the Mac is hot or short of memory, or in your quiet hours, it waits. Otherwise it collects new text, and `hayfind schedule` says when the rest happens:

- **New and changed files** are added within 15 minutes, a few minutes of work at background priority. Or only when the Mac is idle, or at night.
- **Big jobs** (the first index, or a new one after you change the model) run when the Mac is idle and on power, and stop when you come back. Or at night.
- **"Now" in setup** builds the first index at once, also while you use the Mac. It still stops on battery, or when the Mac gets hot or short of memory, and goes on later.
- **At night** means 01:00 to 06:00, for both, until you choose other hours: in setup, or with `hayfind schedule set night=23:00-07:00 --apply`.

A search always comes first: a running batch gives the GPU back to it. While a job runs, hayfind keeps the Mac from going to sleep on its own. It never wakes a sleeping Mac, and a MacBook you close still sleeps. `hayfind pause 1h` stops the work for an hour, `hayfind pause tonight` until morning, and `hayfind pause off` ends the pause. The pause commands act at once, without `--apply`.

## Searching

| Command | What it does |
|---|---|
| `hayfind search "the butter churn that fit the pantry shelf"` | Searches by meaning |
| `hayfind search --exact "QT-2718"` | Finds exact words, phrases in double quotes, codes and numbers |
| `hayfind search --source chat --since 2026-01-01 "grinder settings"` | Only your Claude Code conversations, from a date on |
| `hayfind search --in ~/Projects/plan "grinder settings"` | Only files in this folder and below |
| `hayfind search --fast "grinder settings"` | Skips the reranker, which only tier 3 has |
| `hayfind show <path or session>` | One result in full; a `doc_id` from `--json` works too |

The first Claude Code conversation in an answer, and each one you `show`, comes with the command that opens it again: `cd <folder> && claude --resume <id>`. hayfind only prints it.

A result says where in its file it is: the page of a PDF, the slide of a presentation, the sheet and the rows of a spreadsheet. Hidden slides and sheets are found too, and the result says that they're hidden. The page is counted from the file's first page, so it can differ from the number printed on the page.

While finding files by name is on, a search also lists files hayfind can't read, such as photos, by their name: up to three, at the end of the results.

### Opening a file Claude found

Claude tells you where each file is: in iCloud Drive, in Documents, or the folder it's in. Claude Code names only the place. In Claude Desktop, say which device you want to open a file on, and it can come with a link for that one: most files for this Mac, a file in iCloud Drive for an iPhone or iPad too. If you name none, you get both. Claude's apps may show a link as plain text, and the Claude iPhone app doesn't open it, so go by the place.

## What hayfind reads

In the folders you index: Markdown, text and HTML, PDFs, Word, Pages and other texts (`.docx`, `.doc`, `.pages`, `.rtf`, `.rtfd`, `.odt`), spreadsheets (`.xlsx`, `.xlsm`, `.xls`, `.numbers`, `.ods`, `.csv`, `.tsv`), presentations (`.pptx`, `.pptm`, `.ppsx`, `.ppt`, `.pps`, `.key`, `.odp`), saved mail (`.eml`, `.emlx`) and Safari's web archives (`.webarchive`), and also the documents inside zip and tar archives (`.zip`, `.tar`, `.tar.gz`, `.tgz` and the like). 7z, rar, zst and iso files aren't read. In very large archives and sheets hayfind stops at a limit, and [SUPPORT.md](../SUPPORT.md#expected-not-a-bug) says what else stays out. `hayfind status` says how many of each are searchable, and why the others aren't.

### Looking for secrets

Betterleaks scans every document for secrets before it is stored, and `pdftotext` from poppler reads PDFs. hayfind looks for them on your PATH, then in Homebrew's folder.

hayfind is tested with Betterleaks 2.0.3, and `hayfind doctor` warns when yours is another version. Until the versions match, hayfind leaves out very long pieces of text. Redaction cuts each secret out at the position Betterleaks reports, so every scan also checks where it reports markers that hayfind planted in the text. If your Betterleaks reports them anywhere else, the index job stores nothing from that scan and alerts you. [gitleaks](https://github.com/gitleaks/gitleaks) 8.30.1, which hayfind used before, still works where Betterleaks isn't installed. Once you add Betterleaks, hayfind scans everything it has stored again, because Betterleaks knows more kinds of secrets.

## Your settings

`~/.config/hayfind/profile.json` holds every choice: the folders you index and leave out (`locations`), the apps (`sources`), the tier and its models, the schedule, and how alerts reach you (a macOS notification by default). You don't have to edit it by hand:

| Command | What it does |
|---|---|
| `hayfind config` | Your settings, on one page |
| `hayfind config why ~/Documents/Taxes` | Is this folder indexed, and which rule decides |
| `hayfind locations add ~/Projects` | Index one more folder |
| `hayfind exclude ~/Documents/Taxes` | Leave a folder out |
| `hayfind exclude --name "*.log"` | Leave files out by name, everywhere |
| `hayfind apps off reminders` | Stop reading an app |
| `hayfind schedule set big=night` | Do the big jobs at night, 01:00 to 06:00 |
| `hayfind schedule set night=23:00-07:00` | Other hours for the night |
| `hayfind config undo` | Show the last change and take it back |

A command in this table that changes something shows its plan and writes nothing until you run it again with `--apply`. That is your yes. Only `hayfind config undo` has no `--apply`: it shows its plan and then asks you in Terminal. (`hayfind profile set-tier` and `set-reranker`, in [Models and tiers](models.md), write at once; `--dry-run` shows the change first.) A few others always ask in Terminal as well: `hayfind config apply`, taking a left-out folder off the list, a plan that deletes text only hayfind still has, a change that would read something your command didn't name, and settings that run a program, read a password, send something or share folder names. The plan says how many documents would come in or go out, and with `--apply` the command prints that number as it writes. What you leave out can't be found any more once you apply it. The files themselves stay where they are. A folder can be brought back, also one inside a folder you left out: `hayfind locations include ~/Documents/Taxes/2026`. An app you switch off is hidden from searches at once, and hayfind asks separately whether to delete what it had read. If you said no, run `hayfind apps off` again and it asks again. `hayfind config undo` shows what it would take back. An empty file named `.hayfind-ignore` keeps its folder out whatever the list says.

A profile from 0.1.6, with `roots` and `exclude.paths`, keeps working as it is. [contracts.md](contracts.md) describes every key, and what a plug-in can add: your own readers, page fetchers, alert backends and setup or status hooks, in a folder the profile names in `plugin_paths`.

## Full Disk Access

macOS protects `~/Documents`, `~/Desktop`, `~/Downloads`, iCloud Drive, other volumes, Notes and Reminders. A folder there reads as denied in `hayfind status` and `hayfind doctor` until you grant access, and nothing of it is deleted from the index meanwhile. How to grant it, and what that allows, is in the README's [Full Disk Access](../README.md#full-disk-access).

If setup says `no permission needed` beside every folder and app you chose (without questions: `no Full Disk Access needed` for each folder, and no Notes or Reminders), you can skip that section and the Full Disk Access steps setup and `hayfind doctor` print. The `needs full_disk_access` doctor prints beside a reader is what that reader needs for the places macOS protects, not a sign that your folders need it.

This product includes software developed by David Giffin <david@giffin.org>.
