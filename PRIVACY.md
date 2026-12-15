# Privacy

hayfind indexes and searches what is on your Mac, on your Mac. What it reads never leaves the Mac, and neither does what you search for. An app you connect to it decides for itself what happens to the results it gets, as [Apps you connect](#apps-you-connect) says.

## What it reads

Only what your profile (`~/.config/hayfind/profile.json`) names, and only while the index job runs:

- **Files** in the folders you list in `roots`: text, Markdown, HTML, PDF (with `pdftotext`), Word and other office files (with macOS's own `textutil`) and mail files. Folders you list in `exclude.paths`, folder names in `exclude.dir_names`, and any folder holding a `.hayfind-ignore` file are never listed or read.
- **Your Claude conversations**, from `~/.claude/projects` (switch off with `sources.claude_transcripts`).
- **Apple Notes and Reminders**, only if you switch them on (`sources.apple_notes`, `sources.apple_reminders`) and grant Full Disk Access. hayfind copies their stores into its state folder and reads the copies; it never writes to the originals.
- **Readers you add** as plug-ins, from the folders `plugin_paths` names. A plug-in runs with your permissions, so add only code you trust.

Never indexed, whatever the profile says: credential stores, browser profiles and cookie stores, password-manager data, token caches and locked notes. A plug-in can add to that list, never take from it.

## What it keeps

Everything stays in `~/.hayfind`, which setup makes private to your account (0700) and excludes from Time Machine:

- the index: the text of every document it read, split into passages, with its title, date and path;
- the vectors the model made from that text;
- a search log: what you searched for, when, which mode, which results you marked as useful, and which of the results shown you or your assistant then read through hayfind, so the ranking can be measured against your own use;
- logs of the background jobs, which hold counts, exit codes and paths, never document text.

Before anything is stored, every document is scanned for secrets with gitleaks, and what it finds is replaced by a placeholder. Originals are never changed: hayfind writes nothing into your files, their metadata or their extended attributes.

`hayfind forget <id>` removes one document from the index for good, and the next collect skips it. Removing `~/.hayfind` removes everything hayfind has kept.

## What goes over the network

- **Installing** (`uv tool install`): hayfind's wheel comes from `github.com`, which sends the file from `release-assets.githubusercontent.com`. When your Mac has no Python 3.14 uv can use, uv downloads one from `releases.astral.sh`, Astral's mirror of the Python builds, and only if that fails from GitHub, through the same two hosts.
- **Setup**, when you ask for search by meaning (`--venv`, `--models`): uv downloads the pinned Python packages (and Python 3.14.8 itself when it doesn't have that version yet), and the pinned model weights come from Hugging Face. Nothing is uploaded, and no account or token is needed.
- **Nothing else, by default.** Indexing and searching run offline: the model libraries are started with the Hugging Face hub offline and telemetry off, there is no telemetry of hayfind's own, and no part of hayfind has a server anywhere. Searches go from the `hayfind` command to a server on your Mac over a unix socket, which only your account can reach.
- **Page fetching, if you turn it on** (`pages.fetch`, off by default): hayfind then fetches the web pages your conversations link to, so it sends those addresses to the sites they name, and the address of a page it can't fetch (a dead link, or one that keeps failing) to the Internet Archive (archive.org) to find a saved copy, and nothing else. Logged-in pages, local network addresses, API endpoints and downloads are never requested.
- **Alerts** go where `notify.backend` sends them: a macOS notification by default, or a mail through the SMTP server you name. An alert holds the step, exit codes, counts and log paths, never document text.

## Apps you connect

hayfind answers the apps you connect to it on your Mac: the Claude Code plugin, which runs the `hayfind` command, and apps that start `hayfind mcp`, such as Claude Desktop and Osaurus. Each one gets what it asks for: results with their titles, paths and snippets and, when it reads a document, that document's text. From there they are the app's, and its model reads them. A model that runs in the cloud sends what it reads to its provider, like the rest of the conversation: Claude sends it to Anthropic, and an Osaurus agent on a cloud model sends it to that model's provider. A model that runs on your Mac, in Ollama or in Osaurus itself, keeps it on the Mac, as long as the app's other models that read the chat run on the Mac too (in Osaurus, the core and compaction models under Settings, Models, Model Defaults), and apart from what the app syncs. Osaurus keeps each chat, and its Devices feature copies chats, with what the model wrote from your results, to your own iPhone and Macs: directly on the same network or, with Anywhere (Beta) on, through Osaurus's servers, end-to-end encrypted, as [Osaurus's docs](https://docs.osaurus.ai/devices) say. hayfind's search log records each app's searches under the app's name, and `hayfind history` shows them. [docs/other-apps.md](docs/other-apps.md) has each route and what it hands over.

## Questions

Ask in the repository's Discussions, or report a privacy problem as [SECURITY.md](SECURITY.md) says.
