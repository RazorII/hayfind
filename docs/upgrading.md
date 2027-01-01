# Upgrading and going back

The commands for an upgrade are in the README's [Upgrade](../README.md#upgrade). uv remembers where a tool came from, which is why the first upgrade from 0.1.6 or earlier has a line of its own. This page says what the upgrade changes, and how to go back to an older version.

## What's new after an upgrade

When the upgrade is done, `hayfind setup --load all` lists what's new: what needs you, what you can set, with what it is now and the command that changes it, and what works by itself. `hayfind whats-new` shows it again at any time, and there you change a setting by typing its number. If you upgrade without that line, `hayfind status` and searches in Terminal remind you until you've seen it.

## What changes for you

Your settings stay as they are. hayfind now looks for passwords and keys with Betterleaks, which knows more kinds of them than gitleaks: `brew install betterleaks`, best before you upgrade. If you add it later, hayfind looks through everything it has stored once more. Without it, hayfind keeps using gitleaks. If your profile names `tools.gitleaks`, take that out too, or hayfind stays with gitleaks.

After the upgrade, run `hayfind collect --all` once. hayfind then reads your files again, with the new checks for passwords and keys. It takes a while. If it answers `collect: already running`, your files haven't been read again yet: wait a few minutes and run it again.

If you have the Claude Code plugin from my own catalog, razorii, update it too: `claude plugin update hayfind@razorii` in Terminal, then start a new Claude Code session. It doesn't come with hayfind, and it updates by itself only if you turned that on. A copy from Anthropic's directory gets the new version once the directory has it: [Get updates sooner](../README.md#get-updates-sooner).

If you use Claude Desktop with hayfind, quit it once and open it again: until then it keeps the old list of tools.

### From 0.1.7

hayfind now also reads Pages documents, spreadsheets, presentations, Safari's web archives and mail saved as `.emlx`, and it looks into zip and tar archives. That's on from the start, also after an upgrade, and old archives often hold things you've forgotten about. To leave archives alone: `hayfind config set archives=off --apply`.

A result now says where in its file it is: the page of a PDF, the slide of a presentation, the sheet and the rows of a spreadsheet. The page is counted from the file's first page, so it can differ from the number printed on the page. PDFs that are indexed already show their page once hayfind has read them again: with `hayfind collect --all`, or by itself when it does the big jobs. For a Claude Code conversation, a search now prints the command that opens it again.

### From 0.1.6 or earlier

All of that is new for you too, and there's more. The first time you change a folder with one of the new commands or in `hayfind setup`, hayfind puts your folders and what you leave out into one list. It shows you the plan first: everything the new list does differently, and how many documents that brings into the search or takes out of it.

After the upgrade, hayfind reads your files once more: Markdown, text, HTML and Word files in a normal run of the index job, PDFs and mail when it does the big jobs. If your schedule never allows big jobs (`light` in 0.1.6), only `hayfind collect --all` reads the PDFs and mail again. [0.1.7's release notes](https://github.com/RazorII/hayfind/releases/tag/v0.1.7) say why, and how long the PDFs and mail took on a MacBook Air.

An app you switched off isn't found any more, also when 0.1.6 still showed what it had read from it. `hayfind config` says how many entries are hidden.

Searches can now also find files by name that hayfind can't read, such as photos. On a Mac you upgrade from 0.1.6 or earlier, that's off until you turn it on: `hayfind config set names.search=on --apply`. Files that one of your documents mentions are listed with that document either way.

If you use Osaurus, run `hayfind mcp connect osaurus --apply` once, so its hayfind agent gets the tools and instructions as they are now. The agent keeps its model.

## Going back

### Going back to 0.1.7

```
uv tool install --force --python 3.14 hayfind==0.1.7
hayfind setup --load all
hayfind collect --source file --allow-deletes
```

0.1.7 needs gitleaks: run `brew install gitleaks` first if you don't have it. It can't read Pages documents, spreadsheets, presentations, Safari's web archives, or mail saved as `.emlx`, and it doesn't look into zip and tar archives. The third line takes all of that out of its index, once; your files stay as they are. It also takes out everything 0.1.7 was holding back because it was a lot at once: what you deleted, moved or left out. If it answers `collect: already running`, nothing has been taken out yet: wait a few minutes and run that line again. Without it, if there are many, 0.1.7 sends an alert every day and also keeps what you've deleted since. They're read again when you come back.

After this, `uv tool upgrade` stays at 0.1.7. To come back to the newest version, use the first two lines under the README's [Upgrade](../README.md#upgrade).

### Going back to 0.1.6

Once your folders are in the new list that 0.1.7 brought, 0.1.6 can't read your settings, and says so. Before you go back, copy `~/.hayfind/profile-for-0.1.6.json` over your profile. It holds your folder list as it is today, in the form 0.1.6 reads.

```
cp ~/.hayfind/profile-for-0.1.6.json ~/.config/hayfind/profile.json
uv tool install --force --python 3.14 hayfind==0.1.6
hayfind setup --load all
hayfind collect --source file --allow-deletes
```

0.1.6 needs gitleaks: run `brew install gitleaks` first if you don't have it. It can't read Pages documents, spreadsheets, presentations, Safari's web archives, or mail saved as `.emlx`, and it doesn't look into zip and tar archives. The last line takes all of that out of its index, once; your files stay as they are. It also takes out everything 0.1.6 was holding back because it was a lot at once: what you deleted, moved or left out. If it answers `collect: already running`, nothing has been taken out yet: wait a few minutes and run that line again. Without it, if there are many, 0.1.6 sends an alert every day and also keeps what you've deleted since. They're read again when you come back.

Seven things can't be written in that form:

- Big jobs or new files at night only, and the hours you set for that. 0.1.6 does the big jobs whenever the Mac is idle and on power, and adds new files all day. If you never allow big jobs, that stays so.
- A folder you brought back inside one that's left out, by you or by default, such as iCloud Drive inside ~/Library, or a hidden folder. 0.1.6 leaves it out and takes its documents out of the index. They're read again when you come back to a newer version.
- What you left out by name, such as `*.log`. 0.1.6 indexes it again.
- An app you switched off. 0.1.6 stops reading it too, but searches find what was read from it again, unless you deleted that.
- Notes and Reminders, if you index your whole home folder, and your Claude Code conversations, if you keep their folder in ~/Library. 0.1.6 still finds what hayfind has read from them, but doesn't update them: in its settings they're switched off.
- Apps and photo or music libraries inside a folder you index. 0.1.6 reads the text files in them.
- The first folder in your list, if you've narrowed it, such as `Documents` to `Documents/Work`. 0.1.6 reads its files once more, under new names, and those of the folder that comes first after it. Your marks on them don't count there, and one may show on another file.

If you've just left out a folder, wait until `hayfind status` says that nothing is waiting to be removed. Until then 0.1.6 would still find what was in it. If you changed the profile by hand, let the index job run once before you copy the file, so your change is in it. If the file isn't there, hayfind hasn't changed your settings since 0.1.6, and you can leave out the first line.

When you come back to the newest version, your folder list, your apps and your hours are as they were, except for what you changed in 0.1.6 meanwhile. To come back, use the first two lines under the README's [Upgrade](../README.md#upgrade): `uv tool upgrade` stays at 0.1.6 after this.
