# What's planned, in detail

Nothing here has a date yet. What the next release will hold is in [What's next](https://github.com/RazorII/hayfind/issues/3), updated whenever the plan changes. Smaller things you can run into today, with what to do meanwhile, are in SUPPORT.md's [Known and planned](../SUPPORT.md#known-and-planned).

- Text in images and scans: screenshots, photos of documents or labels, and scanned PDFs without a text layer are read with OCR when they are indexed, so a search finds the words in them. The text goes into hayfind's index only: nothing is written beside your files and no copy is made. Photos without text are skipped.
- Searchable PDFs, if you want them: in folders you name, hayfind runs [pdfintake](https://github.com/RazorII/pdfintake) on scanned PDFs, so each file gets its own text layer, in place. Files that must stay exactly as they are (signed or certified PDFs, PDF/A, password-protected files) are never changed: they get a searchable copy in hayfind's own folder that links back to the original. Setup already asks where the text of scans should go, and keeps your answer until then.
- Recordings: a reader for the transcripts [audiointake](https://github.com/RazorII/audiointake) makes on your Mac, so each hit points to the moment it was said and you can filter by speaker. It finds recordings in a folder you name and starts audiointake on them itself. The transcripts go in hayfind's own folder and link back to each recording, or beside the recordings if you prefer. Transcripts in a folder you index are already found today, as Markdown.
- More sources: Apple Mail, Messages, Safari bookmarks and Reading List (only those two, never your browsing history), and the text of what was on screen if you run [screenpipe](https://github.com/screenpipe/screenpipe). Mail, Messages and Safari need Full Disk Access, as Notes and Reminders do.
- Mail sorted by what it is, on your Mac, so newsletters and notices don't crowd out the mail that matters.
- After Apple Mail, Thunderbird and `.mbox` files.
- Outlook's `.msg` files.
- The files inside 7z and rar archives, with Homebrew's libarchive.
- Your chats in [Osaurus](https://osaurus.ai), indexed like your Claude Code conversations, so a search finds what was said in them.
- YouTube videos linked in your conversations, in Claude Code or in Osaurus: their transcripts are indexed, so a search finds what was said in them. Only videos that come up in a conversation, never your watch history, and only with page fetching on (`pages.fetch`), which sends the links off the Mac.
- Transcripts and scans that lead back to their original: a hit in a transcript or in a scan's text also gives you the recording or the image it came from.
- Links that open a note in Notes or a reminder in Reminders, once a test shows that Apple's own links for them still work on the iPhone. Apple doesn't document them.
- Your calendar as a source, with a link that opens the event's day in Apple Calendar or in Fantastical, whichever you use. Neither app has a link that opens a single event.
- Later: folders in Google Drive, Dropbox, OneDrive and other online storage, read through [rclone](https://rclone.org) if you use it. You sign in with rclone and choose the folders. hayfind fetches new and changed files one at a time, keeps their text in its index on your Mac and deletes the copy. Off unless you turn it on.
- Later: smaller archive copies of recordings that are already transcribed, if you turn it on: spatial audio kept as stereo, a conversation as mono. The original is kept for a while before it goes.
- Later: a local HTTP endpoint on `127.0.0.1`, with its own key for each app or agent, and pools that limit a key to some sources and folders.
- Later: a small helper app that setup builds and signs on your Mac, so Full Disk Access goes to that one app instead of to `/bin/bash`.
- Later: search for pictures by what they show, as a separate module, once an evaluation has picked the model.

## Only if a test shows it

These depend on a test result, so they may never happen.

- Searches by meaning that also weigh exact-word matches, if tests on the benchmark sets show they find more without pushing the best result down. 0.1.6's measurements are in [Fused with exact search](benchmarks.md#fused-with-exact-search).
- Shorter search results for the model to read, so answers come faster, only where tests show the answers keep their facts.
- Osaurus without the Ollama option. The guide starts with a model that Osaurus runs itself, and has a second way with a model in Ollama, which can be faster. If tests on the same Mac show Osaurus running the same model (Qwen or another) about as fast as Ollama, or faster, the guide drops the second way. Until then it keeps both.

If you have both apps on a Mac with Apple silicon, you can run that test yourself: [runner-speed.md](runner-speed.md) has the steps and the rules for a fair run. Report what you get, faster or slower, in a [runner speed report](https://github.com/RazorII/hayfind/issues/new?template=4-runner-speed.yml).
