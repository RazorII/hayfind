# hayfind plugin for Claude

Search what is on your Mac from a Claude conversation. hayfind keeps an index of your own text, on the Mac: the folders you choose, your Claude Code conversations, and Apple Notes and Reminders when you turn them on. Ask Claude to find something you wrote, read, saved or talked about, and it runs the `hayfind` command, reads the results, opens the documents that answer and tells you where they are.

It searches by meaning, so you can describe what you remember rather than guess the exact words, and by exact words when you know them: a phrase, a code, a number. Your searches are logged on the Mac too, so you can look back at them, and when you tell Claude which result answered, hayfind can later tell you whether a smaller model would serve you as well.

## Requirements

- Claude Code on a Mac, ideally with Apple silicon, which hayfind's model tiers are measured on. The plugin can't run in claude.ai's cloud sandbox: the index and everything it reads are on your Mac.
- hayfind installed and set up on that Mac (below), with [uv](https://docs.astral.sh/uv/) to install it and the Command Line Tools (`xcode-select --install`), whose system Python runs the parts of hayfind that read your files. Searching by meaning needs its model environment (`hayfind setup --venv`); exact search needs nothing more.
- [gitleaks](https://github.com/gitleaks/gitleaks), which hayfind scans every document for secrets with before it stores anything, and poppler, whose `pdftotext` reads PDFs: install both with [Homebrew](https://brew.sh) (`brew install gitleaks poppler`), or name your copies in the profile's `tools`. Without gitleaks `hayfind doctor` fails, and nothing is indexed; without poppler, PDFs are left out.

## What the plugin runs and connects to

- **The plugin is one skill**: instructions that tell Claude how to use the `hayfind` command. It has no hooks, no MCP servers and no background processes of its own.
- **It runs one command, `hayfind`**, MIT licensed with one file under the Apache License 2.0, source at [github.com/RazorII/hayfind](https://github.com/RazorII/hayfind): `search`, `show`, `mark`, `history` and `doctor`. Claude installs or sets hayfind up only when you say yes.
- **Searching never goes online.** The index, the model and the search log are on your Mac, and only your own user account can read the log back.
- **Only installing and setting up hayfind downloads**, from these hosts and no others:
  - Installing hayfind: the release's wheel from `github.com`, which sends the file from `release-assets.githubusercontent.com`, checked against the SHA-256 written into the skill before uv installs it. When the Mac has no Python 3.14 uv can use, uv downloads one from `releases.astral.sh`, Astral's mirror of the Python builds, and only if that fails from `github.com` and `release-assets.githubusercontent.com`.
  - `hayfind setup --venv`, the model environment for searching by meaning: a Python 3.14.8 that uv manages, downloaded the same way when uv doesn't have that version yet (this needs uv 0.12.22 or later; with an older uv, setup stops before it makes anything and says how to update it), the model libraries from `pypi.org` and `files.pythonhosted.org`, and then the profile's models from `huggingface.co` and the download hosts it sends their files from, under `hf.co`. `hayfind setup --models` downloads only the models.
  - gitleaks and poppler, when you install them with Homebrew: from `formulae.brew.sh` and `ghcr.io`, which sends the files from `pkg-containers.githubusercontent.com`.
- **Fetching the web pages your conversations link to is off** unless you turn it on in hayfind's profile (`pages.fetch`); then those pages' addresses go to their sites.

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

hayfind itself, if it isn't on the Mac yet (it needs [uv](https://docs.astral.sh/uv/)), pinned to the release this plugin belongs to and checked against its SHA-256 before uv installs it, with gitleaks and poppler, then set up with a folder to index (`~/Notes` stands for one of yours, and it must exist already):

```
mkdir -p ~/.local/bin && curl -fsSL -o ~/.local/bin/hayfind-0.1.5-py3-none-any.whl https://github.com/RazorII/hayfind/releases/download/v0.1.5/hayfind-0.1.5-py3-none-any.whl && echo "46f4442471ea9f0625343a65ecd94d33a4e5db9bb09e960f5f9b12b3c6e09379  $HOME/.local/bin/hayfind-0.1.5-py3-none-any.whl" | shasum -a 256 -c - && uv tool install --python 3.14 ~/.local/bin/hayfind-0.1.5-py3-none-any.whl && { rm -f ~/.local/bin/hayfind-0.1.5-py3-none-any.whl; true; } || { rm -f ~/.local/bin/hayfind-0.1.5-py3-none-any.whl; echo "Nothing was installed."; false; }
brew install gitleaks poppler
uv tool update-shell
~/.local/bin/hayfind setup --root ~/Notes
```

uv puts the `hayfind` command in `~/.local/bin`. `uv tool update-shell` adds that folder to your PATH, so a new Terminal window finds `hayfind` by its name; until then, `~/.local/bin/hayfind` runs it. `hayfind setup --venv` adds the model environment for searching by meaning, and `hayfind setup --load all` installs the background jobs that keep the index fresh. Setup says which folders macOS protects and need Full Disk Access. A plain `uv tool upgrade` fails on an install made this way, because uv looks for the wheel file the line deleted: to move to a later release, ask Claude, whose skill installs it over the old one, checked the same way.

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

Every other hayfind command stays on ask, so in Claude Code's default permission mode Claude asks you before it changes the index or sets anything up.

## Examples

- "Where did I write down the plan for the garden shed?" Claude searches by meaning, opens the note that answers and tells you its path and date.
- "Find the conversation where we chose the database for the app." Claude searches your Claude Code conversations and sums up what was decided there.
- "Search for the exact phrase \"quarterly review\" in my files since March." Claude runs an exact search limited to your files and dates.
- "That second result was it." Claude records that result as the answer, so your searches can later judge the models.
- "What have I searched for lately?" Claude shows your newest searches, newest first, with what answered each one.

Source, issues and the full documentation: [github.com/RazorII/hayfind](https://github.com/RazorII/hayfind). MIT licensed, with one file under the Apache License 2.0.
