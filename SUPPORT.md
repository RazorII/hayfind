# Testing and reporting

hayfind has run on only a few Macs so far, and no two Macs hold the same files or run the same setup, so a report from a Mac or a setup we haven't seen is the most useful help you can give. This page says what we'd like tried, what a report needs so we can find the cause, and what never goes in one.

Everything in an issue is public, and an edit doesn't take it back: the old text stays in the issue's edit history. Read [What never goes in an issue](#what-never-goes-in-an-issue) before you paste anything.

## Where to go

| You want to | Go to |
|---|---|
| Report something broken: the install, setup, the index job, a search that fails or hangs | a [bug report](https://github.com/RazorII/hayfind/issues/new?template=1-bug.yml) |
| Say a search didn't find what it should have, or ranked it too low | a [search result report](https://github.com/RazorII/hayfind/issues/new?template=2-search-result.yml) |
| Tell us how hayfind ran on your Mac, good or bad | a [test report](https://github.com/RazorII/hayfind/issues/new?template=3-test-report.yml) |
| Tell us how fast Ollama and Osaurus ran the same model on your Mac | a [runner speed report](https://github.com/RazorII/hayfind/issues/new?template=4-runner-speed.yml), after the test in [docs/runner-speed.md](docs/runner-speed.md) |
| Tell us how hayfind did on the SciFact benchmark on your Mac | a [SciFact report](https://github.com/RazorII/hayfind/issues/new?template=5-scifact.yml), after *How to rerun* in [docs/benchmarks.md](docs/benchmarks.md#how-to-rerun) |
| Tell us how well hayfind's models found Belebele's passages on your Mac, in other languages too | a [Belebele report](https://github.com/RazorII/hayfind/issues/new?template=6-belebele.yml), after *Languages* in [docs/benchmarks.md](docs/benchmarks.md#languages) |
| Tell us how well hayfind's models found the right file or PDF in the Files and PDFs set on your Mac | a [Files and PDFs report](https://github.com/RazorII/hayfind/issues/new?template=7-files-and-pdfs.yml), after *Files and PDFs* in [docs/benchmarks.md](docs/benchmarks.md#files-and-pdfs) |
| Ask a question or suggest something | [Discussions](https://github.com/RazorII/hayfind/discussions) |
| Report a security or privacy problem, such as your own text turning up in a log, an alert or an error message | privately, as [SECURITY.md](SECURITY.md) says, never in an issue |
| Change the code | [CONTRIBUTING.md](CONTRIBUTING.md) |

Look through [Known and planned](#known-and-planned) and the open issues first. If yours is in an open issue, a comment with your Mac, your macOS version and your hayfind version helps as much as a new issue.

## What never goes in an issue

What hayfind reads is private, and a report shouldn't change that. Never paste:

- Text from your files, notes, mail or conversations. That includes `hayfind show` output, search results with their titles and snippets, and screenshots of either.
- Your real search questions. `hayfind history` lists them, and the first line of a search's own output repeats the question.
- File names, folder names and paths in your home folder. A document's id is a path too: `file:` followed by where the file is.
- Whole log files, `hayfind status --json`, your profile (`~/.config/hayfind/profile.json` lists your folders), what `hayfind config`, `config history` or a plan prints (they name your folders too), and anything from `~/.hayfind`: the index, the vectors and the search log.
- Claude Code conversation transcripts.

Describe things instead. "A scanned PDF of about 40 pages from 2019", "a Markdown note of about 3,000 words, in German" and "a five-word question about a kitchen appliance" tell us what we need. The issue's title is public too, so keep it as plain.

If you paste something by mistake, edit it out, then delete the old version: click **edited** at the top of the issue or comment, choose the revision that added it, then **Options** and **Delete revision from history**. People watching the repository may already have had it by email. Only a maintainer can delete a whole issue: if you'd rather yours were gone, ask in a comment that doesn't repeat what was in it.

If your own text turns up somewhere hayfind says it never goes (a log, an alert, an error message), or a secret the scan should have caught shows up in a search, that's a security problem. Report it privately, as [SECURITY.md](SECURITY.md) says, and say where it turned up, not what it was.

## What every report needs

These print nothing private, so they can go in as they are:

```
hayfind --version
sw_vers -productVersion
sysctl -n hw.model machdep.cpu.brand_string
echo "$(( $(sysctl -n hw.memsize) / 1073741824 )) GB"
hayfind models show
uv --version; betterleaks version; gitleaks version; pdftotext -v 2>&1 | head -1
```

Say too:

- How you installed hayfind: `uv tool install` as the README says, through the Claude Code plugin, a wheel you built, or a checkout. From a checkout, add `git rev-parse --short HEAD`: a checkout's version number stays the same between releases.
- The exit code: `echo $?` straight after the command that went wrong. hayfind's are 0 results or done, 1 no results, 2 usage, 3 no index yet, 4 the server failed or was busy, and 5 refused. `hayfind setup` stops with 1 when a step failed and 3 when it refused something, such as the place of the state folder, and it numbers its steps, so say which one it stopped at.
- Whether you used the Claude Code plugin, and `claude --version` if so.
- `hayfind doctor --share`, as the next part says. It checks the whole setup without changing anything, and prints what it finds cleaned for a report. It's what we read first.

## Cleaning doctor and status output

`hayfind doctor` prints paths in your home folder and names of yours, so paste what this prints instead:

```
hayfind doctor --share
```

It's the same checks, cleaned for a report:

- `~` in place of your home folder, and `<path>` in place of any other path of yours, or of the part of one that isn't hayfind's own (`~/.config/hayfind/<path>` for a profile you named yourself);
- `folder` for each folder doctor names;
- `plugin-1`, `plugin-2` for your plug-in readers' and alert backends' names, wherever they appear, file names included (a name that is also a word doctor uses, such as `state`, stays as it is, and the last line lists it), and `permission-1`, `permission-2` for the permissions your plug-ins name;
- `owner` for a search log owner name of your own, and `owner-2`, `owner-3` for older ones an old search log still lists, and `my.prefix` for a launchd label prefix of your own;
- `<address>`, `<host>` and `<service>` for the mail addresses, mail server and Keychain service your `notify.smtp` names;
- `$(id -u)` for your user id, so the `launchctl` line under `launchd_proof` still runs as it is;
- your time zone as its UTC offset, in the `zone` row (`<zone>` if this Mac can't read it);
- `<url>` for a web address, with or without `https://`, except the pages doctor's own fixes link to, and `<host>` for any other server name, wherever it appears;
- `<value>` for a value of yours that a row quotes (the `profile` and `deny_lists` rows, and an error about one of your plug-ins), and `<key>` for a part of a profile key hayfind doesn't know;
- `<text>` for what one of your plug-ins says in its own words, and for Python's error about one (a plug-in that can't be loaded, a check or an alert backend that fails): only the error's type stays, if it is one of Python's own, and an error from the system keeps its own words, with each file or program it names cleaned as above.

Paths that say nothing about you stay readable: hayfind's own folders keep the rest of their path (`~/.hayfind/run`), the folders every Mac has keep their names (`~/Documents`), and the system's, Homebrew's and Xcode's paths stay as they are (`/bin/bash`).

A path without quotes around it that's no longer on disk may take the words after it with it, up to the end of their clause, since doctor can't tell where its name ends. Anything one of your plug-ins prints while doctor checks it is left out, and only counted, on a `left out:` line.

It ends with the alerts hayfind sent or tried to send: each subject, how often, and whether it went out, with paths removed, your plug-ins' names numbered as above, what a plug-in alert backend answered as `<text>`, and your `notify.subject_prefix` replaced. An alert whose subject starts with a prefix your profile no longer sets is left out and only counted, and so, when your profile has no prefix, is any alert hayfind doesn't send itself. `hayfind doctor --share --json` is the same, as JSON. Read it through before you paste it, as with anything you post.

What `hayfind setup` prints isn't cleaned for you: its screens and its plan name your folders in full, so replace those by hand.

When a form asks for `hayfind status`, clean it with this, which also leaves out the redactions line:

```
hayfind status --no-scan 2>&1 | sed -e "s|$HOME|~|g" | grep -v '^redactions per rule'
```

That line counts the secrets the scan cut out of your files, by kind, so it says what kinds of secrets your files hold. Keep it only when your report is about redaction. Replace your plug-ins' names by hand (`plugin-1`, `plugin-2`, as `--share` does) and any path outside your home folder (`<path>`), and leave out any line a plug-in of yours adds. Never paste `hayfind status --json`: it holds your plug-ins' file paths, the search log's owner name and more, and no `sed` line cleans all of it.

## Log lines worth sending

Never a whole log: send the lines for your problem, cleaned, and read them before you paste, as with doctor.

Nothing indexed, a job that failed, or search by meaning that never starts working: the index job's log says what it decided on each tick, and why.

```
grep -h -E 'scheduler:|deferred|not started|FAILED|done: ok=|secret scan failed' ~/.hayfind/logs/job-*.log | tail -40 | sed "s|$HOME|~|g"
```

Folders that can't be read, or files left out: the collector's own log lines name your files, so send how many of each kind there were.

```
grep -oh '"kind": "[^"]*"' ~/.hayfind/logs/events-*.jsonl | sort | uniq -c | sort -rn
```

Alerts: `hayfind doctor --share` ends with their subjects and whether each went out, cleaned. Leave the alerts' bodies out: they hold paths.

Full Disk Access, once you've proved the grant from launchd as the [README](README.md#full-disk-access) says (with a launchd label prefix of your own, put it in place of `io.github.razorii.hayfind`):

```
grep -c 'Operation not permitted' ~/Library/Logs/hayfind/launchd.err.log
grep -c EX_CONFIG ~/Library/Logs/hayfind/launchd.err.log
launchctl print gui/$(id -u)/io.github.razorii.hayfind.index | grep -E 'state =|runs =|last exit code'
```

A Python traceback: send it whole, with your home folder replaced, and read its last line first. An error can name a file, or repeat what you typed, so replace those.

The search server: only the lines around the failure in `~/Library/Logs/hayfind/server.err.log` (or in `~/.hayfind/logs/server.log`, when hayfind started the server itself), cleaned the same way.

## When a search misses

The best report reproduces the miss on text anyone may read. Put a few public texts (Wikipedia articles, Project Gutenberg books) in a new folder outside `~/Documents`, `~/Desktop` and `~/Downloads`, say `~/hayfind-test`, and add it with `hayfind locations add ~/hayfind-test`, which shows a plan and the line that applies it. Once `hayfind status` counts them, and on a tier with search by meaning its vectors line says `0 missing`, search. Then the issue can name the texts and the exact question, and we can run it ourselves. Your own files can turn up in the same results, so send the line the first check below prints, not the results. Afterwards, `hayfind locations remove ~/hayfind-test --apply` takes the folder out, and its texts can't be found any more.

When the miss only happens on your own files, describe it without them: the kind of question, with a made-up one of the same shape, and the document by its kind. Then run these two checks. Each prints one line that holds nothing of yours. Your question and the file's name stay on your screen, and `--no-log` keeps the question out of hayfind's search log. Send only that line, never an error printed above it, which can name the file.

Where the file you expected ranked, in the top 50:

```
hayfind search --no-log -k 50 --json "your real question" | /usr/bin/python3 -c '
import json, sys
t = sys.stdin.read()
r = json.loads(t) if t.strip() else sys.exit("no answer: the error above says why")
ranks = [x["rank"] for x in r.get("results") or [] if sys.argv[1] in "%s %s" % (x.get("doc_id"), x.get("path"))]
print(r.get("mode_used"), r.get("notes"), r.get("timings"), ranks or "not in the top 50")
' "part of the expected file's name"
```

Put `--fast` or `--exact` after `search` to try those modes too. For a Claude Code conversation, give its session id in place of the file's name.

Whether it's indexed, and with how much of its text:

```
hayfind show "~/path/to/the/file" --json | /usr/bin/python3 -c '
import json, sys
t = sys.stdin.read()
d = json.loads(t) if t.strip() else sys.exit("not in the index, or the error above says why")
c = d.get("chunks") or []
print("state", d.get("state"), "· chunks", d.get("n_chunks"), "· flags", d.get("flags"),
      "· withheld", sum("chunk withheld" in (x.get("text") or "") for x in c),
      "· redactions", sum(x.get("redactions") or 0 for x in c))
'
```

Together they tell us whether the file never made it into the index (a cloud placeholder, a type hayfind doesn't read, a folder you left out or one it can't reach), went in without text (a scanned PDF), was held back by the secret scan, or was there all along, which makes it a ranking problem. `hayfind config why PATH` names the rule when a folder or a skip pattern keeps a file out.

## What we'd like tested

Any Mac helps, and a test report is welcome when everything worked too. These help most, roughly in this order:

1. **Macs with 8 GB of memory.** Tier 1 runs there with `f2llm-v2-0.6b`, but its first build of search by meaning needs 7.2 GiB of memory available, the Mac on power and cool, and, unless you chose otherwise in setup, nobody using it. We don't know how often an 8 GB Mac gets there. `hayfind status` shows how much is free while it waits.
2. **16 GB laptops, fanless ones above all:** heat and memory pressure during the first build, and how long it takes. From 0.1.6 they get `voyage-4-nano`, whose first build waits for 7.8 GiB of memory available.
3. **24 GB and 48 GB Macs,** the smallest that setup gives tier 2 and tier 3, where the model takes the largest share of memory; and larger Macs on tier 3, with the reranker.
4. **Desktops left on, and laptops that sleep when idle.** hayfind keeps the Mac awake while a job runs and never wakes it, so how long the first build takes depends on how the Mac is used, and on the schedule you chose.
5. **Intel Macs,** with exact search (tier 0). `hayfind doctor` warns there; we'd like to know what else does or doesn't work.

On any Mac:

- **macOS versions.** CI tests on GitHub's virtual Macs, with fake models and no background jobs, so a real Mac on any version adds something, and one older than macOS 15 most of all.
- **Text not in English.** Search by meaning on it, and tier 1's two embedders compared on the same text: `hayfind profile set-tier small --embedder voyage-4-nano`, or `--embedder f2llm-v2-0.6b` on a Mac with 12 GB or more, then `hayfind setup --models`. Exact search has its own handling for Thai only, so we'd like to hear how it does on other scripts written without spaces between words (Chinese, Japanese, Khmer, Lao, Burmese) and on right-to-left scripts.
- **Big folders:** 10,000 or 100,000 files, many PDFs, long Markdown or text files (over 100 KB), mail archives (`.eml`), years of Claude Code conversations.
- **Cloud folders and other disks:** iCloud Drive with Optimize Mac Storage on, Dropbox, Google Drive and OneDrive files that are online only, external drives, network shares, exFAT and case-sensitive volumes, and file names that aren't plain ASCII.
- **A Betterleaks other than 2.0.3,** the version hayfind is tested with (`hayfind doctor` warns about any other). Homebrew installs the newest one. Tell us `betterleaks version`, whether the job log says `secret scan failed`, and the `ls-unsliceable` count on the redactions line (the one case where that line, or just that count, belongs in a report).
- **Full Disk Access:** whether the grant survives a restart and a macOS update.
- **Upgrades and uninstalling:** a newer release installed over an older one, as the README's [Upgrade](README.md#upgrade) says, or an older one over a newer one, as [Going back](docs/upgrading.md#going-back) says, and anything an uninstall as the README says leaves behind.
- **The first `hayfind setup --venv` from an empty Hugging Face cache:** how long the download took, and whether it finished.
- **The Claude Code plugin,** including with Claude Code's sandbox on.
- **What macOS shows:** a notice about background items when setup loads the jobs, and whether hayfind's alerts show up as notifications, under which name.
- **Ollama against Osaurus's own engine,** if you have both apps: [docs/runner-speed.md](docs/runner-speed.md) times the same model in each, and the results decide whether the guide for Osaurus keeps the option with Ollama. It has a [report form](https://github.com/RazorII/hayfind/issues/new?template=4-runner-speed.yml) of its own.

Numbers worth noting, all safe to share: how long install and setup took; how long until `hayfind status` showed a finished collect, and until its vectors line said `0 missing`; the time of a first search after a pause and of one right after it (use a made-up question and `--no-log`, and send only the first line, the one with the time: the results under it are your own files); swap before and after the first build (`sysctl vm.swapusage`); and whether the Mac got hot.

Five tests need no files of yours at all. The SciFact benchmark ([docs/benchmarks.md](docs/benchmarks.md), *How to rerun*): its `combine` step refuses any path, host or account name and any question's text, so the file it writes can go into a [SciFact report](https://github.com/RazorII/hayfind/issues/new?template=5-scifact.yml) as it is. The Belebele benchmark ([docs/benchmarks.md](docs/benchmarks.md#languages), *Languages*): its questions and passages are Belebele's own, and its `combine` step refuses any path, host or account name and a time of day, so the file it writes can go into a [Belebele report](https://github.com/RazorII/hayfind/issues/new?template=6-belebele.yml) as it is. The Files and PDFs benchmark ([docs/benchmarks.md](docs/benchmarks.md#files-and-pdfs), *Files and PDFs*): it makes its own made-up files and PDFs, and its `combine` step refuses any path, host or account name, a time of day and any field that could hold a question's text, so the file it writes can go into a [Files and PDFs report](https://github.com/RazorII/hayfind/issues/new?template=7-files-and-pdfs.yml) as it is. The runner speed test ([docs/runner-speed.md](docs/runner-speed.md)): it sends the two apps only filler text of its own, and its `combine` step refuses your home folder or any other `/Users` path, your account's and your Mac's names, a time of day and a network address, and leaves out anything `run` doesn't write, so the file it writes can go into a [runner speed report](https://github.com/RazorII/hayfind/issues/new?template=4-runner-speed.yml); read it before you post it. And the test suites, from a checkout, as [CONTRIBUTING.md](CONTRIBUTING.md) says: tell us which tests failed or skipped, and why, since a skip isn't a pass, with your home folder replaced in any traceback.

## Expected, not a bug

- A search after 10 minutes without one waits while the model loads.
- The index job waits while the Mac is on battery, in Low Power Mode, hot, short of memory or in your quiet hours. The first build of search by meaning runs when you chose in setup: by default while the Mac is idle and on power. If you chose "at night", that's 01:00 to 06:00 unless you set other hours; `hayfind schedule set night=23:00-07:00 --apply` changes them. `hayfind status` says what it waits for, with the free memory it needs and the free memory there is. Exact searches (`--exact`) work as soon as the first files are collected; search by meaning starts while the index is still being built, on the text that is ready so far.
- "Now" in setup runs while you use the Mac, so the Mac gets warmer and slower until it's done. It stops on battery, or when the Mac gets hot or short of memory, and goes on at a later run. `hayfind pause 1h` stops it for an hour.
- A folder in `~/Documents`, `~/Desktop`, `~/Downloads`, iCloud Drive or another volume reads as denied until you grant Full Disk Access, as the [README](README.md#full-disk-access) says.
- A file that is only a cloud placeholder (in iCloud Drive, Dropbox and the like) isn't downloaded or read: `hayfind status` counts it under `evicted skipped`. While finding files by name is on, a search finds one in iCloud Drive by its name. A folder iCloud hasn't downloaded isn't looked into, so the files in it aren't found at all.
- A scanned PDF has no text to read, and an encrypted one can't be read: both are found by their name only. Text in images is planned.
- hayfind reads `.md`, `.markdown`, `.txt`, `.html`, `.htm`, `.docx`, `.doc`, `.rtf`, `.rtfd`, `.odt`, `.pages`, `.pdf`, `.xlsx`, `.xlsm`, `.xls`, `.numbers`, `.ods`, `.csv`, `.tsv`, `.pptx`, `.pptm`, `.ppsx`, `.ppt`, `.pps`, `.key`, `.odp`, `.eml`, `.emlx` and `.webarchive` files. Pages, Numbers and Keynote documents saved by iWork '09 or older aren't read, and neither is a `.key` file that isn't Keynote's. Pictures, scans and recordings aren't read yet, nor is source code. hayfind also looks into archives (`.zip`, `.tar`, `.tar.gz`, `.tar.bz2`, `.tar.xz`, `.tgz`, `.tbz`, `.tbz2`, `.txz`, and one file packed as `.gz`, `.bz2` or `.xz`) and into an archive inside one, but no deeper. The files in them that it can read are found like any others, and a link opens the archive. `hayfind config set archives=off --apply` turns that off, and the documents inside archives can't be found any more. Other archives (`.7z`, `.rar`, `.zst`, `.iso`) aren't read, and nothing with a password is. A Pages, Numbers or Keynote document that was saved as a folder isn't read inside an archive. In very large archives and sheets it stops at a limit: `hayfind status --files` names the files it only read in part. A file that one of your documents mentions is listed with that document. While finding files by name is on, a search also finds these files by their name: up to three at the end of the results. Hidden files and folders aren't read, nor are folders such as `node_modules`, `.git` and `venv`, nor text files over 2 MB.
- `collect held N deletes` means more than 20 of a source's documents, and more than 5% of them, looked gone at once, as after moving or renaming a big folder. Check, then run `hayfind collect --source <the source it names> --allow-deletes` once. What you leave out or remove with a hayfind command isn't held: its plan shows you the number, and so does the command when it writes. What goes because you put a `.hayfind-ignore` file in a folder, or changed the profile by hand, is still held. After a change by hand, that lasts until your next change to the folders with a hayfind command: its plan counts those documents too, and they go with it. An app you switch off isn't deleted at all, only hidden.
- A search in an app names where a file is, and each link says where it opens: on this Mac, or on iPhone or iPad. Only files in iCloud Drive have one for the iPhone. Some files have no link for the Mac: one that is only in iCloud, one of a kind hayfind doesn't know, and a script or a program. Not every app opens a link you click: the place beside it says where to look.
- A command that leaves a folder out can take a moment while an index run is busy: it stops the run first. Once it's done, no search finds anything from that folder. If the command is interrupted, the next index run finishes the job.
- Claude Code conversations held in a folder you left out are still found. They're kept in `~/.claude/projects`, not in that folder. To leave those out, leave out their own folder there, or hide all of them with `hayfind apps off chats --apply`.
- After an upgrade from 0.1.6, an app that was already off isn't found any more. Its entries are hidden, not deleted.
- A folder you left out and then renamed is indexed again, because hayfind knows it by its path. `hayfind config` names left-out folders that aren't there any more.
- After a macOS update, hayfind reads Word, RTF and ODT files again (macOS's own converter reads them), so the index job is busier for a while.
- After an upgrade, `hayfind status` and searches in Terminal end with a line that says hayfind was updated. It goes away once you've seen what's new, with `hayfind whats-new` or `hayfind setup`. If you haven't seen it a day after the update, hayfind also sends you one notification, once per version. Results in JSON, and what a connected app gets, never have it.

## Known and planned

We know about these already, so they need no new issue unless one behaves differently from what's written here. Each says what to do meanwhile and, once a release is set to hold the fix, which one. New file types, sources and the other bigger additions are in the README's [What's planned](README.md#whats-planned).

- `hayfind setup` doesn't check for the Command Line Tools. The jobs run on `/usr/bin/python3`, which asks to install them when they're missing. Meanwhile, install them before setup, as [What you need](README.md#what-you-need) says (`xcode-select --install`); `hayfind doctor` warns when they're missing. Planned: setup checks for them first.
- A folder you index that has gone, such as one on a drive that isn't plugged in, gets two alerts from the index job's third run on: that collect couldn't reach it, and that collect can't list it. Nothing under it is updated or deleted while it's gone. Plug the drive back in. If you moved or renamed the folder, run `hayfind locations move OLD NEW`. Its plan says whether hayfind keeps the folder's documents or reads them again. Your marks, and what you told hayfind to forget, move along either way. If you don't want the folder any more, run `hayfind locations remove PATH --apply`: its documents can't be found any more after that. Planned: one alert per folder.
- Nothing in hayfind tells you when the Osaurus agent with hayfind's tools runs on a cloud model or on Osaurus's Claude Code runtime, where what it reads leaves the Mac. One click in the chat's model picker can make that change, and picking a model on the phone changes the agent's model too. `hayfind history` still says `via osaurus`. Meanwhile, leave the agent's model as `hayfind mcp connect` set it ([docs/other-apps.md](docs/other-apps.md) step 17). Planned: `hayfind doctor` warns about it where it can read Osaurus's settings.
- A scanned PDF without a text layer has no words for hayfind to read, so a search by what it says doesn't find it. Meanwhile, give it a text layer with [pdfintake](https://github.com/RazorII/pdfintake) (`pdfintake run`) in a folder you index, and hayfind finds the searchable copy. Planned: hayfind reads scans itself.

This product includes software developed by David Giffin <david@giffin.org>.
