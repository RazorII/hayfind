# Privacy

hayfind indexes and searches what is on your Mac, on your Mac. What it reads never leaves the Mac, and neither does what you search for. An app you connect to it decides for itself what happens to the results it gets, as [Apps you connect](#apps-you-connect) says.

## What it reads

Only what your profile (`~/.config/hayfind/profile.json`) names, and only while the index job runs. The one exception is the guided setup. It counts the files in the folders it suggests, in the other visible folders of your home folder (not Library or Applications) and in folders you add there, also in ones hayfind doesn't index. On a new Mac, once you've agreed to download the model, it also reads up to 30 files of each kind in each ticked folder, to time the work and to see how many of your PDFs have no searchable text. It keeps the counts and the times, no text. If you connect the setup server, the counts it gives an app come from a job that counts the files in your folders, at most once an hour, and reads none.

Your profile can name:

- **Files** in the folders you index (`locations`, or `roots` in a profile from before 0.1.7): text, Markdown, HTML, PDF (with `pdftotext`), Word and other office files (with macOS's own `textutil`) and mail files. Folders you leave out, folder names you leave out, and any folder holding a `.hayfind-ignore` file are not listed or read. If you bring back a folder inside one you left out, hayfind goes straight to that one and lists nothing else in the outer folder. Claude Code conversations held in a folder you leave out stay in the search: Claude Code keeps them in `~/.claude/projects`, not in that folder. To leave those out too, leave out their own folder there, or switch the app off.
- **The names of files hayfind can't read**, such as photos, videos and files that are only in iCloud, in the folders you index: name, place, size and date. It opens and downloads none of them. While finding files by name is on, the list holds all of them, so a search can find them. While it's off, the list holds only the files one of your documents mentions, to show them with that document. It's on for a new setup, and off after an upgrade until you turn it on with `hayfind config set names.search=on --apply`; `hayfind config set names.search=off --apply` turns it off.
- **Your Claude conversations**, from `~/.claude/projects` (switch off with `hayfind apps off chats --apply`; what happens then is the same as for Notes below, and web pages only those conversations link to are hidden and not fetched while it's off).
- **Apple Notes and Reminders**, only if you switch them on (`hayfind apps on notes --apply`, or in setup) and grant Full Disk Access. When you switch one off, searches stop finding it at once. What hayfind had read stays on this Mac, hidden, and can be found again when you switch it back on. Deleting it is a second question; for conversations it says how many exist only in hayfind. Enter means no, and `hayfind apps off` run again asks again. An app that was already off before 0.1.7 is hidden too. hayfind copies their stores into its state folder and reads the copies; it never writes to the originals.
- **Readers you add** as plug-ins, from the folders `plugin_paths` names. A plug-in runs with your permissions, so add only code you trust.

Never indexed, whatever the profile says: credential stores, browser profiles and cookie stores, password-manager data, token caches and locked notes. That includes any folder called `.ssh`, `.aws` or `.gnupg`, wherever it is, and files that hold keys or logins, such as `.kdbx`, `.gpg`, `.ovpn`, `server.key` or anything ending in `.env`: hayfind doesn't list their names either. A plug-in can add to that list, never take from it.

## What it keeps

Everything stays in `~/.hayfind`, which setup makes private to your account (0700) and excludes from Time Machine:

- the index: the text of every document it read, split into passages, with its title, date and path, and which of your folders are in iCloud Drive;
- the vectors the model made from that text;
- a search log: what you searched for, when, which mode, the name or address of each result shown, which results you marked as useful, and which of the results shown you or your assistant then read through hayfind, so the ranking can be measured against your own use;
- logs of the background jobs, which hold counts, exit codes and paths, never document text;
- the list of names of files it can't read, described above;
- the names of other files your documents mention, as the documents write them;
- your last ten sets of settings, so `hayfind config undo` works, and today's settings in the form 0.1.6 reads, in case you go back;
- if you went back to 0.1.6 and came forward again: the names of the files you had hayfind forget in between (`settings/from-0.1.6.json`);
- a history of what changed in your settings, when, and which program asked (`hayfind config history`);
- which version of hayfind you had before, and whether you've seen what's new since;
- changes that were prepared but not applied. Each can be applied for a day;
- if you connected the setup server: what it told the app, so you can look it up.

Before anything is stored, every document, and every file name in the list above, is scanned for secrets with gitleaks, and what it finds is replaced by a placeholder. A key is found with Markdown's backslashes in it, too (`ghp\_…`). Originals are never changed: hayfind writes nothing into your files, their metadata or their extended attributes.

`hayfind exclude PATH --apply` leaves a folder out: its documents can't be found any more. If you bring the folder back, hayfind reads it again. `hayfind forget <id>` takes one document out for good, and the next collect skips it. No search finds the text after that, but it can stay inside hayfind's files on this Mac until an index run has cleaned it out. The next run does that, whatever your schedule, if there's enough free disk space and no search is open. Otherwise a later run does it. The number codes made from the text (vectors) go in the same run after `forget`, and about 30 days later in every other case, so that a folder you bring back costs no new work. A conversation whose original is gone from this Mac stays, and can still be found, until you delete the chats (`hayfind apps off chats --apply`) or `forget` it. The names and paths of files, and the addresses of pages, stay in the search log and the job's logs. Removing `~/.hayfind` removes everything hayfind has kept.

## What goes over the network

- **Installing and upgrading** (`uv tool install`, `uv tool upgrade`): hayfind comes from PyPI: `pypi.org`, which sends the file from `files.pythonhosted.org`. If you install the file attached to the GitHub release instead, it comes from `github.com`, which sends it from `release-assets.githubusercontent.com`. When your Mac has no Python 3.14 uv can use, uv downloads one from `releases.astral.sh`, Astral's mirror of the Python builds, and only if that fails from GitHub, through the same two hosts.
- **Setup**, when you say yes to the download on its first screen, or ask for search by meaning with `--venv` or `--models`: uv downloads the pinned Python packages (and Python 3.14.8 itself when it doesn't have that version yet), and the pinned model weights come from Hugging Face. Nothing is uploaded, and no account or token is needed. If you stop setup after that yes, it removes what it can tell it downloaded in that run, and names what it leaves. If you also say yes to connecting Claude Code, Claude Code downloads hayfind's plug-in from GitHub (`RazorII/claude-plugins`).
- **Nothing else, by default.** Indexing and searching run offline: the model libraries are started with the Hugging Face hub offline and telemetry off, there is no telemetry of hayfind's own, and no part of hayfind has a server anywhere. Searches go from the `hayfind` command to a server on your Mac over a unix socket, which only your account can reach.
- **Page fetching, if you turn it on** (`pages.fetch`, off by default): hayfind then fetches the web pages your conversations link to, so it sends those addresses to the sites they name, and the address of a page it can't fetch (a dead link, or one that keeps failing) to the Internet Archive (archive.org) to find a saved copy. Before the first page of each run it also loads Apple's own connection check once (`www.apple.com/library/test/success.html`), so that a Mac that's offline doesn't mark every page dead. Nothing else. Logged-in pages, local network addresses, API endpoints and downloads are never requested.
- **Alerts** go where `notify.backend` sends them: a macOS notification by default, or a mail through the SMTP server you name. An alert holds the step, exit codes, counts and log paths, never document text. After an update, one notice goes the same way. It holds the version and a command, nothing else.

## Apps you connect

hayfind answers the apps you connect to it on your Mac: the Claude Code plugin, which runs the `hayfind` command, and apps that start `hayfind mcp`, such as Claude Desktop and Osaurus. Each one gets what it asks for: results with their titles, paths, places, links, snippets and the paths of other files a document mentions, also of files hayfind can't read, such as a photo a note names, and, when it reads a document, that document's text. An app that knows a file's full path can also ask for its link. While finding files by name is on, results can include the names and paths of files hayfind can't read, such as photos and videos, in the folders you index. From there they are the app's, and its model reads them. A model that runs in the cloud sends what it reads to its provider, like the rest of the conversation: Claude sends it to Anthropic, and an Osaurus agent on a cloud model sends it to that model's provider. A model that runs on your Mac, in Ollama or in Osaurus itself, keeps it on the Mac, as long as the app's other models that read the chat run on the Mac too (in Osaurus, the core and compaction models under Settings, Models, Model Defaults), and apart from what the app syncs. Osaurus keeps each chat, and its Devices feature copies chats, with what the model wrote from your results, to your own iPhone and Macs: directly on the same network or, with Anywhere (Beta) on, through Osaurus's servers, end-to-end encrypted, as [Osaurus's docs](https://docs.osaurus.ai/devices) say. hayfind's search log records each app's searches under the app's name, and `hayfind history` shows them. [docs/other-apps.md](docs/other-apps.md) has each route and what it hands over.

The setup server is separate, and off unless you connect it (`hayfind mcp connect claude-desktop --setup`). It can't search or read your documents. An app connected to it sees your settings, this Mac's chip, memory and free disk, and how many files your folders hold. Documents, Desktop, Downloads and iCloud Drive are named; every other folder is shown as F1, F2 and so on, and one inside those four as Documents/F2. File names are never sent. In Terminal you can allow it to see the real folder names. `hayfind config facts --level counts --show` prints exactly what the app gets, and hayfind keeps a list of what it told which app.

If you tell the app a folder's name yourself, in the chat, the app knows it, and hayfind's answer repeats it. For a folder it hasn't already shown the app, that answer doesn't say whether the folder exists or how many files it holds. Terminal shows you that before you say yes.

The app can prepare changes to your folders, the three built-in apps, the schedule, the model, what search by meaning gets ready first, and whether files are found by name. It can't prepare any other change.

A change the app prepares does nothing until you run `hayfind config apply ID` in Terminal and type yes. That holds for the setup server. It doesn't hold for a program that can already run commands on your Mac as you: such a program can edit hayfind's settings itself, as it can edit any other file of yours.

## Questions

Ask in the repository's Discussions, or report a privacy problem as [SECURITY.md](SECURITY.md) says.
