# hayfind plugin for Claude

Search what is on your Mac from a Claude conversation. hayfind keeps an index of your own text, on the Mac: the folders you choose, your Claude Code conversations, and Apple Notes and Reminders when you turn them on. Ask Claude to find something you wrote, read, saved or talked about, and it runs the `hayfind` command, reads the results, opens the documents that answer and tells you where they are.

It searches by meaning, so you can describe what you remember rather than guess the exact words, and by exact words when you know them: a phrase, a code, a number. Your searches are logged on the Mac too, so you can look back at them, and when you tell Claude which result answered, hayfind can later tell you whether a smaller model would serve you as well.

## Requirements

- Claude Code on a Mac, ideally with Apple silicon, which hayfind's model tiers are measured on. The plugin can't run in claude.ai's cloud sandbox: the index and everything it reads are on your Mac.
- hayfind 0.2.0 or newer, installed and set up on that Mac as [its README says](https://github.com/RazorII/hayfind#install). The plugin doesn't install it. hayfind needs the Command Line Tools (`xcode-select --install`), whose system Python runs the parts of hayfind that read your files. Searching by meaning needs its model environment (`hayfind setup --venv`); exact search needs nothing more.
- [Betterleaks](https://github.com/betterleaks/betterleaks), which hayfind scans every document for secrets with before it stores anything, and poppler, whose `pdftotext` reads PDFs: install both with [Homebrew](https://brew.sh), as hayfind's README says, or name your copies in the profile's `tools`. Without Betterleaks, or gitleaks in its place, `hayfind doctor` fails, and nothing is indexed; without poppler, PDFs are left out.

## What the plugin runs and connects to

- **The plugin is one skill**: instructions that tell Claude how to use the `hayfind` command. It has no hooks, no MCP servers and no background processes of its own.
- **It runs one command, `hayfind`**, MIT licensed apart from the parts [THIRD-PARTY.md](https://github.com/RazorII/hayfind/blob/main/THIRD-PARTY.md) names, source at [github.com/RazorII/hayfind](https://github.com/RazorII/hayfind): `search`, `show`, `mark`, `history`, `doctor` and, when you ask about your settings, `config` and `config why`. It never changes a setting: it tells you the command, and you run it. When Claude runs `hayfind config` for you, it reads the names of the folders you index and leave out. Search results can also hold the names of files hayfind can't read: those a document mentions, and, while finding files by name is on, those whose name fits. The plugin doesn't install it: if it's missing, Claude tells you and points you to the install instructions in hayfind's README.
- **Searching never goes online.** The index, the model and the search log are on your Mac, and only your own user account can read the log back.
- **Only installing and setting up hayfind downloads**, from these hosts and no others:
  - Installing hayfind, as its README says: from `pypi.org`, which sends the file from `files.pythonhosted.org`, or, if you install the GitHub release's file, from `github.com`, which sends it from `release-assets.githubusercontent.com`. When the Mac has no Python 3.14 uv can use, uv downloads one from `releases.astral.sh`, Astral's mirror of the Python builds, and only if that fails from `github.com` and `release-assets.githubusercontent.com`.
  - `hayfind setup --venv`, the model environment for searching by meaning: a Python 3.14.8 that uv manages, downloaded the same way when uv doesn't have that version yet (this needs uv 0.12.22 or later; with an older uv, setup stops before it makes anything and says how to update it), the model libraries from `pypi.org` and `files.pythonhosted.org`, and then the profile's models from `huggingface.co` and the download hosts it sends their files from, under `hf.co`. `hayfind setup --models` downloads only the models.
  - Betterleaks and poppler, when you install them with Homebrew: from `formulae.brew.sh` and `ghcr.io`, which sends the files from `pkg-containers.githubusercontent.com`.
- **Fetching the web pages your conversations link to is off** unless you turn it on in hayfind's profile (`pages.fetch`); then those pages' addresses go to their sites, a page that can't be fetched goes to the Internet Archive (archive.org) to find a saved copy, and each run first checks that the Mac is online with one request to `www.apple.com`.

## Install

In a Claude Code conversation:

```
/plugin marketplace add RazorII/claude-plugins
/plugin install hayfind@razorii
```

Or in Terminal:

```
claude plugin marketplace add RazorII/claude-plugins
claude plugin install hayfind@razorii
```

Install hayfind itself, with Betterleaks and poppler, and set it up as [hayfind's README says](https://github.com/RazorII/hayfind#install): the plugin doesn't install it, and if it's missing, Claude points you back there.

To let Claude search without asking each time, allow the five commands the skill runs, in both forms it uses, in your Claude Code permission settings (`permissions.allow` in `~/.claude/settings.json`):

```json
{
  "permissions": {
    "allow": [
      "Bash(hayfind doctor:*)",
      "Bash(hayfind search:*)",
      "Bash(hayfind show:*)",
      "Bash(hayfind mark:*)",
      "Bash(hayfind history:*)",
      "Bash(~/.local/bin/hayfind doctor:*)",
      "Bash(~/.local/bin/hayfind search:*)",
      "Bash(~/.local/bin/hayfind show:*)",
      "Bash(~/.local/bin/hayfind mark:*)",
      "Bash(~/.local/bin/hayfind history:*)"
    ]
  }
}
```

Every other hayfind command stays on ask, so in Claude Code's default permission mode Claude asks you before it changes the index or sets anything up. Leave it that way for `hayfind config`: a rule such as `Bash(hayfind config:*)` would also allow `hayfind config apply` and `hayfind config undo`, which change your settings.

## Examples

- "Where did I write down the plan for the garden shed?" Claude searches by meaning, opens the note that answers and tells you its path and date.
- "Find the conversation where we chose the database for the app." Claude searches your Claude Code conversations and sums up what was decided there.
- "Search for the exact phrase \"quarterly review\" in my files since March." Claude runs an exact search limited to your files and dates.
- "That second result was it." Claude records that result as the answer, so your searches can later judge the models.
- "What have I searched for lately?" Claude shows your newest searches, newest first, with what answered each one.

Source, issues and the full documentation: [github.com/RazorII/hayfind](https://github.com/RazorII/hayfind). MIT licensed, apart from the parts [THIRD-PARTY.md](https://github.com/RazorII/hayfind/blob/main/THIRD-PARTY.md) names.
