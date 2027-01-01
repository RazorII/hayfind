# Security

Please report a security problem privately, not in a public issue: open the repository's **Security** tab and choose **Report a vulnerability** (https://github.com/RazorII/hayfind/security/advisories/new). Only the maintainer sees the report, and you'll get a reply there.

hayfind runs on your own Mac. It sends nothing anywhere unless you turn on page fetching or alerts by mail (see [PRIVACY.md](PRIVACY.md#what-goes-over-the-network)). It does read files from the folders you name, copies the Notes and Reminders stores, runs background jobs under launchd, may have Full Disk Access through `/bin/bash`, and keeps an index of private text, so these are the things worth reporting:

- **A crafted file** (a document, an archive, a mail, a transcript, a page) that makes hayfind or a tool it runs (`pdftotext`, `textutil`, `betterleaks`, `gitleaks`, `curl`) run code, start a program hayfind didn't mean to start, read or write outside the folders it names, change the original, or hang past its time limits.
- **Text where it shouldn't be**: a secret Betterleaks or gitleaks would catch reaching the index unredacted, also when it's written with Markdown's backslashes; document text in a log, an alert, an error message or a process's command line; anything from a credential store (any `.ssh`, `.aws` or `.gnupg` folder is one), a browser profile or a password manager in the index.
- **A network connection** from indexing or searching, or from page fetching while `pages.fetch` is off; a page request to a logged-in page, a local network address or an address a skip rule refuses.
- **The search server answering someone else**: another account on the Mac reaching the socket, or a peer that isn't the owner getting `forget`, `shutdown`, `replay` or `report`, or a result's detail.
- **A way past the pins**: a model loaded at a revision other than its pinned one, or a Python package installed at another version than setup pins.
- **The state folder escaping**: `~/.hayfind` or its files readable by other users, a state folder accepted inside a cloud-synced folder, or the index written into a folder that is backed up when setup says it isn't.
- **A background job doing more than it says**: a job that writes outside the state folder and the log folder, or reads a folder you left out.
- **A folder you left out that is still found**: a search, `read` or `link` that returns something from it after hayfind said the change was applied. That holds inside zip and tar archives too, for a folder, for a name you left out, and for all of them once `archives` is off.
- **`link` answering too much**: telling an app anything about a file hayfind doesn't have in its index or its list of names, beyond that it can't help.
- **The setup server doing more than it should**: a change applied without your yes, also by `hayfind config apply` when there is no terminal to ask in, a change to a setting it doesn't offer, a real folder or file name sent to an app that is allowed to see counts only, or an answer that shows whether a folder it wasn't shown exists.

hayfind runs the programs that read your files (`pdftotext`, `pdfinfo`, `textutil` and its own reader) shut off from the rest of the Mac. If `pdftotext`, `pdfinfo` or `textutil` doesn't work that way on your Mac, not even with a file hayfind made for the test, hayfind runs it without that protection. `hayfind status` and `hayfind doctor` then say so. No file of yours can bring that about, and hayfind's own reader never runs without the protection.

Fixes go out as a new release. Each release is on PyPI and attaches the same wheel, `hayfind-X.Y.Z-py3-none-any.whl`, to the GitHub release, whose page lists its SHA-256. A published release is never edited: GitHub's immutable releases lock its files and its tag, so a fix is always the next version.
