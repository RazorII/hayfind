# hayfind contracts, version 1

The four contracts every hayfind module meets at: the **text record** an intake tool hands the index, the **source reader** a plug-in implements, the **query API** every front end calls, and the **profile** that says how one Mac runs it. Version 1 carries ten amendments, nine made before the first release and one since; they are folded into the text below and listed at the end.

Words used here: **must** is a rule the code enforces or a test checks; **should** is the default a module may depart from with a reason in its docs; *(planned)* marks a part that is specified now so that front ends don't need changing later, but is not built yet.

## 0. Rules for all four

- **Each contract has its own integer version,** starting at 1. Adding an optional field, a new op or a new value to an open list does not change the version. Removing a field, changing a field's meaning or type, or tightening what is accepted does, and the core then refuses the old version with a clear error rather than guessing.
- **Unknown fields are ignored, never an error,** in every JSON object a contract defines. That is what makes additions safe.
- **Nothing leaves the Mac.** No contract has a field that sends text, queries or file names anywhere. There is no telemetry, and a module that adds any breaks this contract.
- **Originals are never changed by indexing.** No contract writes to a source file, its metadata or its extended attributes. Derived text lives in the index's own store or, for documents, in the PDF text layer an intake tool made on purpose.
- **Text is NFC-normalised** before it is hashed, stored or compared. Hashes are SHA-256, lowercase hex. Times are ISO 8601 with an offset, and calendar dates are days in the index's own time zone. **One index, one zone:** the zone is fixed when the index is created (the profile's `timezone`, else the system's IANA zone) and recorded in its metadata as `timezone`; every row is written in it, and a change of zone is a migration, never a mix (see 4.6).

## 1. The text record

What an intake tool (or the core's own image reader) produces for one unit of derived text. The core stores it in the derived-text store (1.4) unless the text already lives beside the original in a form a reader indexes directly (a Markdown transcript, a PDF's layer read by the files reader).

### 1.1 Shape

```json
{
  "contract": "text-record", "contract_version": 1,
  "source_sha256": "<the bytes of the file the user has on disk>",
  "source_kind": "pdf | image | audio",
  "unit": "page | turn | image",
  "anchor": {"page": 3}  or  {"start_s": 12.4, "end_s": 18.9}  or  {},
  "lang": ["th", "en"],
  "lang_basis": "detected | hinted | forced | requested | unknown",
  "text": "…",
  "speaker": null,
  "producer": {"tool": "pdfintake", "tool_version": "0.4.0", "route": "layer | ocr | asr",
               "engines": {"name": "version"}, "packs": [{"id": "…", "version": 1}]},
  "producer_key": "<sha256 of the canonical JSON of producer>",
  "quality": {"flags": []},
  "made_at": "2026-11-17T09:30:00Z"
}
```

- **Primary key:** `(source_sha256, unit, anchor, producer_key)`. A moved or renamed file finds its text again by hash.
- **`source_sha256` is the file on disk,** not an earlier input. A PDF made from three photos is its own source; the photos are not tracked through it.
- **`producer_key`** is SHA-256 over `producer` serialised with sorted keys and no spaces, its strings NFC and not ASCII-escaped, as UTF-8. A producer that leaves out `tool_version`, `engines` or `packs` is keyed as if it had written them as `null`, `{}` and `[]`, so one producer has one key however it spells them. Any change in tool version, route, engine or pack gives a new key, and a new key starts the re-derive gate (1.5). A producer that does not know its own tool version writes `"tool_version": null`; the key is still computed.
- **`speaker`** is a hint, never a fact: a name on a voice nobody enrolled is often wrong. Search may filter by it only when the user asks to.
- **`quality.flags`** is an open list. Known values: `font_map_partial`, `garbled_text`, `underread`, `truncated`, `no_text_layer`, `low_confidence`. A flagged unit is still indexed; the flag travels to the result.

### 1.2 Units and anchors, per kind

| Kind | Unit | Anchor | Who makes it |
|---|---|---|---|
| PDF | one page | `{"page": n}`, counted from 1 | `pdfintake text` (1.3) reads the existing layer; it never runs OCR |
| Audio | one speaker turn; a turn over the chunk size is split at sentence ends, each piece with its own times | `{"start_s", "end_s"}` in seconds from the start | the core's audio reader *(planned)*, from audiointake's transcript JSON as it is |
| Image that stays an image | the whole image | `{}` | the core's image reader *(planned)*: text detector first (no text, no record), then RapidOCR with pinned models |

### 1.3 What the intake tools emit, and how it maps

**pdfintake `text`**. `pdfintake text INPUT [--out FILE|-] [--format jsonl|txt] [--pages N-M] [--record ID] --json`. JSONL: one header line `{source_sha256, tool_version, pages, producer}`, then one line per page `{page, text, chars, layer: "pdfintake|other|none", flags}`. It refuses an image (`unsupported_input`, exit 2), never writes a PDF, and writes no text into its own record. The core turns each page line into a text record with `route: "layer"`.

**audiointake transcript JSON (format 1), accepted unchanged.** *(planned)* `input.sha256` → `source_sha256`; `turns[]` → units with `start`/`end` → anchor and `speaker` → speaker; `options.lang` → `lang` with `lang_basis: "requested"`, or `unknown` when it was empty (auto); `engines` and `packs` → `producer`. The transcript JSON carries no audiointake version, so the reader takes it from the run record while that exists (records are pruned after 90 days) and otherwise writes null. A later transcript format may add the version; the reader then prefers it.

**The core's image reader.** *(planned)* Writes `route: "ocr"`, `engines` with the detector and recogniser model hashes, and `lang` from script detection on the result.

### 1.4 The derived-text store

A SQLite file in the state folder (4.2), never synced, never inside a cloud-synced folder.

- `derived_text(source_sha256, unit, anchor JSON, producer_key, producer JSON, lang, lang_basis, speaker, text, quality JSON, made_at, stale INTEGER DEFAULT 0, PRIMARY KEY (source_sha256, unit, anchor, producer_key))`
- `producer_current(source_kind PRIMARY KEY, producer_key)`: which producer is current for each kind.
- `seen_paths(path PRIMARY KEY, source_sha256, size, mtime_ns)`: a file is hashed again only when its size or mtime changes.
- **Forgetting:** text whose hash no `seen_paths` row points to is deleted at the next collect. Deleting an original therefore removes its text; nothing derived outlives its source.
- **Replacing a source's text** puts its new rows in first, then deletes the old producers' rows they replace: those at the same unit and anchor, or all of them when the new records are the whole source. A partial re-make leaves the rest of the old text in place, stale.
- **Text a reader converts straight into the index** (the files reader's PDFs through `pdftotext`, with `pdfinfo`'s metadata lines as an engine, kind `pdf`; its Word, RTF and OpenDocument files through `textutil`, kind `office`) has no text record: the index's `doc_producer` table names the producer of each such document instead. Documents read as they are (Markdown, plain text, HTML, mail) have none, and neither has a document whose conversion failed or whose tool's version couldn't be read. A reader hands the collector a document's producer as it yields it; the collector records it with the document. Each tool's version is read once per run from what it prints for its version flag (`-v` for poppler's tools); a read that names no version is tried again, up to three times in a run, before the producer counts as unknown. `textutil` prints none and ships with macOS, so its version is the system's version and build.
- Beside the three tables the store keeps `producers` (every producer seen, its kind and JSON), the re-derive queue, the side table of 1.5 and one verdict per kind and producer. `source_kind` is an open list: `pdf`, `image`, `audio`, `office`.

### 1.5 Re-deriving

When `producer_current` moves for a kind, old rows are marked `stale` and stay searchable. A sample (30 units by default) is re-derived into a side table and compared with the old text: the producer's own quality flags, the rate of garbled characters, and, where the search log has found documents among the sample, the rank of the found document with old and new text. Only "better, or the same with fewer flags" releases the full re-derive, which runs in the heavy window (4.4) and deletes a source's old rows only after its new rows exist. Otherwise the new version is skipped for that kind and logged once; the owner is told once when the new text was worse.

- **The queue** a move fills holds exactly the documents whose `doc_producer` row (or text record) names another producer of that kind, plus the kind's documents no row names whose indexed text has a body: text a producer made before anyone recorded it (as in an index migrated from schema version 1, or while the tool's version couldn't be read). A failed conversion has no row and no body, so no version bump queues it. A queued document that is made again in the meantime (it changed, or a full collect ran) leaves the queue. When a kind moves back to a version that already has a verdict, the documents queued for it take that verdict at once.
- **For text a reader converts, a unit is one document.** A sample takes up to half its units from documents the search log found, then a stable spread of the rest, and walks on past any it can't make now (not on disk, unreadable), up to three tries per unit.
- **The signals:** conversion errors, counted apart from the flags (a sampled document whose old text has a text layer and which the new producer fails to convert: the decision waits for the next sample, which tries it once more, and it counts only if it fails again); flags `no_text_layer` (under 40 characters), `garbled_text` (at least 5 % garbled) and `underread` (under half the other text's characters); the garbled share, which counts the replacement character, private-use and unassigned code points, surrogates and control characters other than whitespace; and a found document's rank, its best chunk against the logged query vector among that search's own candidates, with the old text and with the new (the main model; none where it has no vectors). Where a logged search with a query vector found a sampled document, the decision waits until its ranks are compared.
- **The verdict:** worse on any signal (a conversion error, more flags, a garbled share higher by more than 0.05 percentage points, that is 0.0005 of the characters, or more found documents ranked lower than higher) skips; better on the garbled share or the ranks releases; the same with fewer flags releases; the same skips.
- **The full re-derive** never stores a document whose conversion fails, or whose new text has no text layer where its indexed text has one: its old text, chunks and producer stay, it is tried again at the next runs, and after three runs it is skipped for that version.

## 2. The source reader

A reader turns one kind of place (a folder of files, a notes database, a conversation log) into documents and chunks. Readers know nothing about vectors, ranking or who is asking.

### 2.1 Registration

Each reader module declares `READER = ReaderSpec(...)`, or `READERS = [...]` when one module serves two sources. The core finds readers in three places, in this order: its own `readers/` package; the Python entry-point group `hayfind.readers`; every folder listed in the profile's `plugin_paths`. A name or alias that collides with one already loaded refuses the second reader with an error naming both. The core only reads a plug-in folder: every module it loads from one, a reader or any other plug-in, is compiled from its own source, never from a bytecode cache beside it, and no bytecode is written while it loads, a helper it imports then included, whatever the Python's own settings.

```python
# Runs on /usr/bin/python3 3.9: no `X | None`, and fields without a default come first.
@dataclass(frozen=True)
class ReaderSpec:
    name: str                    # stored as the document's source; [a-z][a-z0-9_]{1,23}
    scan: Callable               # scan(ctx) generator, 2.2
    api: int = 1                 # this contract's version; the core refuses an api it doesn't know
    aliases: tuple = ()
    label: str = ""              # shown when a chunk is withheld
    header_prefix: str = ""      # the chunk's first-line prefix, stripped for snippets
    extra_keys: tuple = ()       # the only keys allowed in Doc.extra; anything else is an error
    result_field: Optional[str] = None # key of this source's object in a result (3.3)
    result_from_extra: tuple = ()      # extra keys copied into that object
    grouped: bool = False        # identical copies fold into one result with several locations
    order: int = 50              # run order; a reader that consumes another's output runs after it
    after: tuple = ()
    probe: Optional[Callable] = None   # probe(source, fresh=False, stats=None) -> "ok" | "denied" | "evicted" | "missing"
    permissions: tuple = ()      # e.g. ("full_disk_access",); shown by status and doctor
    others_words: bool = False   # holds other people's words (messages, recordings, mail)
    named_places: tuple = ()     # the paths it reads, as shown to the user
    # optional trailing fields (amendment 1)
    result: Optional[Callable] = None  # result(doc_id, extra, db) -> the source object, when it is computed
    on_gone: str = "delete"      # a known document no longer yielded: "delete" it, or keep it as "missing"
    meta_prefix: str = ""        # the meta keys this reader owns start with it (ctx.meta, ctx.meta_out)
    claims: Optional[Callable] = None  # claims(rel_path) -> True for a file this reader indexes itself
    stat_keys: tuple = ()        # extra collect counters this reader writes
    # optional trailing fields (amendment 9)
    listed_after: str = ""       # in every listing this source comes right after the one named; "" puts it after the built-ins, in run order
    plural: str = ""             # the report's title for this source's panel; "" uses label
    id_prefix: str = ""          # what this reader's doc ids start with before the ':', when that isn't its name
    describe: Optional[Callable] = None  # describe(result) -> str, the middle of a result's line in the text output
    withheld_title: str = "id"   # what a withheld document shows after its label: "id" (its doc id's tail) or "path" (its file name)
    card_exempt_keys: tuple = () # line keys whose numbers the card-number rule leaves alone, in this reader's documents only
```

- **`probe`** is called as `probe(source, fresh=False, stats=None)`: `source` is the reader's name (one module may serve two), `fresh=True` asks for a forced fresh read (a new backup copy, for a reader that keeps one), and `stats` is a counter it may add to.
- **`result`** computes the source object for readers whose object is not a plain copy of `extra` keys: an id taken from `doc_id`, a key renamed from `extra`, or values read from the index (such as the sessions a page was linked from).
- **`claims`** lets a reader take files out of another reader's way: a file another reader claims is not indexed again as a whole file.
- **`on_gone`**: most readers' documents are deleted once their original is gone; a reader whose originals expire on their own (a conversation log that is pruned, for instance) keeps them, marked `missing`.
- **`describe`** is used by the command line's text output only; if it raises, the generic line is used.
- **`card_exempt_keys`** names keys at the start of a line (`key:`); it narrows the card-number rule for this reader's own documents only and never changes gitleaks' rules.

There is no list of allowed sources in the database schema: the registry is the check, and a `sources(name, first_seen, spec_hash)` table records every reader that has ever written. Documents from a reader that is no longer installed stay searchable and are never deleted for that reason; `status` names them.

### 2.2 `scan(ctx)`

`ctx` carries: `full` (rebuild) or incremental; `known` (doc_id → source_key from the last run); `known_hash`; `sources` (which of the module's sources to produce); `staging` (the only folder a reader may write, besides `stores`); `deadline` (stop between documents once passed); `limit`; `since_run`; `meta` and `meta_out` (small key/value state the reader keeps between runs); `stats` (a counter for `stat_keys` and the core's own counters); and three lists the reader appends to: `unlisted` (prefixes whose listing failed), `evicted_dirs` (cloud placeholders not on disk) and `incomplete` (sources whose scan could not finish).

Two more fields serve particular readers (amendment 2):

- **`db`**: a read-only connection to the index, for a reader that builds its documents from what the index already holds (pages linked from conversations, say). It may be `None`; the reader then opens its own read-only connection. A reader never writes through it.
- **`stores`**: a folder in the state folder where a reader keeps lasting copies between runs (a backup copy of an app's database that must not be read in place, say). Unlike `staging` it is not emptied between runs, and only the reader that owns a copy reads it.

It yields, in any order:

| Yield | Means |
|---|---|
| `Doc(doc_id, source, title, date, date_last, path, content_hash, source_key, chunks, extra, born, …)` | new or changed; `chunks` are `ChunkIn(seq, text, date)` and each chunk's text starts with its header line |
| `Seen(doc_id)` | unchanged and still there |
| `KeyOnly(doc_id, source_key, date, date_last)` | the file's size or time changed but its bytes did not |
| `EvictedDoc(doc_id, path)` | a cloud placeholder that was not downloaded; counted as seen, never deleted |

After a scan, every known document that was not yielded is deleted (or marked `missing`, per `on_gone`), except under `unlisted` or `evicted_dirs` prefixes and in `incomplete` sources. A run that would delete more than 5 % (at least 20) of a source's documents is refused and the owner is told; the user can allow it once.

### 2.3 What a reader must never do

Open a network connection or fetch anything (fetching is the core's job, through fetch plug-ins); write anywhere but `ctx.staging` and `ctx.stores`; open a credential store (the login keychain, password managers, browser profiles and cookie stores, token caches); write to the index directly; put keys outside `extra_keys` in `extra`; load a model or use the GPU. The core enforces the credential-store refusal and the `extra_keys` rule in code; the rest is enforced by review and, later, by running collection with the network denied.

### 2.4 Permissions

A reader that needs Full Disk Access lists it in `permissions` and supplies a `probe` that makes one real read. `doctor` and `status` show each reader's probe result. A denied probe makes that source `incomplete` for the run: nothing is deleted, the owner is told once. A probe that answers `missing` fails the run the same way only when the user named the place (a folder in `roots`) or the index already holds that source's documents, and the owner is told what is missing and the fix, not that a permission dropped (except where a reader reads copies the index job makes under its own grant: a copy that isn't there is reported as a permission that may have dropped, which explains it as well), while `doctor` warns about it; any other missing source is optional: it is skipped, nothing of it is deleted, and the run stays ok with no alert. With no folder in `roots` the files reader is such an optional source, so taking every root out of the profile keeps what was indexed and raises nothing. The files reader probes each root: when the first root is denied, or no root can be read, the whole source is refused as above; otherwise a root that is missing or can't be listed is left out (its documents are kept; the owner is told the root can't be reached, not that a permission dropped, and `doctor` warns about it) while the others are read. A place the user excluded (4.5) is not missing: a probe that finds nothing because the user excluded it answers `ok`. Readers run under `/usr/bin/python3` with the standard library only, so they inherit the grant the scheduler's shell holds; anything that needs a third-party package or tool works on a copy in `staging`.

## 3. The query API

One server answers every front end. It is the only place that decides what an asker may see.

### 3.1 Transport

A Unix socket in the state folder, mode 0600, one JSON object per line each way, one request per connection. Every request carries `"v": 1`; one without it, or with any other value, is answered `protocol`, whatever it asks. The server tells the owner by the user id of the process at the other end of the socket (`getpeereid`): its own user is the owner, and a peer whose id can't be read is not. `hayfind mcp` is an MCP front end over stdio. It runs as the user whose app starts it, so it reaches the socket as the command line does and is the owner only when that user is. It opens no port, never starts the server itself (when the server isn't there, it answers with an error naming `hayfind setup --load server`), and offers only `search` and `show`, as its tools `search` and `read`, never an op only the owner may call. Its searches are logged with the asker its `--asker` names (`mcp` by default), as the owner's only when that asker is one of the profile's `log.owner_askers` (4.1). An HTTP facade *(planned)* binds to `127.0.0.1` only, holds no index, forwards to the socket and always needs a key (3.4).

### 3.2 Ops

| Op | Request (besides `v`, `op`, `key`) | Answer | Who may call |
|---|---|---|---|
| `ping` | — | `{ok, pong, v}` | anyone |
| `search` | `query`, `mode` (`exact`, `fast`, `full`), `k`, `scope` {sources, since, until, tags, exclude_sessions}, `session_id`, `log`, `fallback_exact` | `{ok, search_id, mode_used, notes[], results[]}`, plus `timings` and `index` for the owner | anyone with a key |
| `show` | `doc_id`, `chunk` | `{ok, doc}`: the document's row, tags, chunks (only `chunk`, when given), `flags` and source object; `doc` is null for a document that doesn't exist or that the asker may not see | anyone with a key, for documents they can see |
| `mark` | `search_id` or `"last"`, `outcome`, `docs`, `found`, `note` | `{ok}`, with the search id, outcome, document ids and ranks it recorded | the asker who ran that search |
| `status` | — | counts, coverage, models, generations for the owner: the server's own state, and under `status` what `hayfind status --json` shows (its `server` block empty: the rest of the answer is that); `{ok, v, up}` for anyone else | anyone with a key |
| `forget` | `doc_id` | `{ok}`, with the document's id (null when nothing matches), how collect skips it, and for a page how many snapshots went; the document is removed and its path skipped from then on | owner |
| `history` | `limit` (1 to 1000, 20 by default) | `{ok, owner_initiator, searches[]}`: the newest searches in the search log, newest first, each with its `search_id`, `ts`, `asker`, `initiator`, `session_id`, `query`, `mode`, `mode_used`, `k`, the documents it showed (`shown`), its `notes` and its `outcomes` (oldest first: `ts`, `outcome`, `doc_ids`, `ranks`, `inferred`, `by`, `note`); no query vector and no rankings. `owner_initiator` is the name the log records the owner's searches under. A `limit` out of range is `bad-request` | owner |
| `shutdown`, `replay`, `report` | — | `shutdown`: `{ok, bye}`; `replay` and `report` run from the command line only in this version (the owner gets `unknown-op` over the socket) | owner |

The `exact` mode runs behind the server, so a front end never reads the index itself. A scope's `tags` are the tags its documents must carry (the server's own scope calls them `ws`; both, differing, is `bad-request`). A scope that names a source no installed reader answers to, and that the index doesn't hold either, is `bad-request`, never a wider search. With `fallback_exact`, a search by meaning that can't run (`busy`, `no-vectors`, `lock-mismatch`, `sanity`, `internal`) is answered in exact mode instead, with a note saying why; the log keeps the mode asked for. `show` and `forget` take a doc id, or anything else that names one document: a path, a URL, a session or its first 8 characters.

**Searching without a model.** On a profile that runs no embedder (tier 0, or one whose `models.embedder` is null or unknown), a `fast` or `full` search is answered in exact mode and logged as exact; the owner gets a note saying why only when the profile is exact only by mistake, since tier 0 is a choice. For such a profile, and whenever there is no venv, the client starts the server on `/usr/bin/python3`. Without a venv that server answers every op, and a `fast` or `full` search on a tier with an embedder `no-vectors` (naming why for the owner), without loading a model or taking the GPU lock. Exact search, `show`, `mark`, `forget` and `status` therefore work on every install.

**Anyone else.** A peer who isn't the owner gets `ping` and `status` without detail, a search without `timings` or `index`, a fallback note that names no GPU holder and no path, and an `internal` error without its detail. Until keys exist (3.4) the asker who ran a search can't be told from anyone else, so their `mark` is answered as one for a search the log doesn't hold, and nothing is recorded. `forbidden` answers `forget`, `shutdown`, `replay`, `report` and `history` for them, and nothing else.

**Forgetting.** `forget` removes the document's chunks (and their full-text rows), tags and producer rows and the document itself in one transaction, and records it in the index's `forgotten` table: by its path when its reader makes one document per path (a file, a page, a conversation), else by its doc id with the path left null (a document that shares its path with others, whose other documents, and new ones, are still collected; a note; a reminder; a plug-in reader's document). Collect leaves out every item a reader yields whose doc id or path was forgotten. A forgotten page is never fetched again (its fetch record is set `skipped`, reason `forgotten`) and its snapshots are removed. A forget is refused with `busy` while a collect runs, or for a page while a page fetch runs, since either would store it again. On the command line it is `hayfind forget <doc> [--json]`, which takes anything `show` takes.

**The search log and history.** The server logs every search that asks to be (`log`, true by default) in the state folder's `log.db`, with the asker, the initiator, the question, the scope, the modes asked and used, and what was shown; `mark` adds outcomes. The initiator is the owner's (the profile's `log.owner_initiator`, 4.1), `claude` (a session searching on its own) or `unknown`; any other value a request gives is logged as `unknown`. On the command line, `hayfind search --initiator owner` always stands for the owner's initiator, whatever the profile names it (a front end that can't know the name, such as the Claude plugin's skill, passes that word), and `--help` shows `owner` and `claude` on every install (the owner's own name is taken too); a search that names no initiator is the owner's when its asker is one of the profile's `log.owner_askers` (4.1), else `unknown`. A `log.db` made by this version has no CHECK on the initiator: the core checks it before every insert. A `log.db` made before keeps the CHECK it was made with, which lists the owner's name of that time, and takes every insert whose initiator that CHECK lists; while the profile names another owner, the owner's searches are answered but not logged (the note says `not logged: InitiatorError`), and setting `log.owner_initiator` to that name ends it. `history` gives the log back to the owner alone; on the command line it is `hayfind history [--limit N] [--json]` (exit 0 with searches, 1 when the log holds none yet, 2 for a `--limit` out of range, 3 without a state folder, 4 when the server fails), and its JSON carries `owner_initiator` beside the searches. `replay` and `report` read the same log on the command line, on any install, and the report (its text, its PDF and its once-only mail) names the profile's own models, compares only the setups the profile runs, and says a pair it can't run is not compared.

### 3.3 A result

`rank, doc_id, source, title, date, path, locations[], snippet, chunk_seq, chunk_date, score_vec, score_rr, state, flags[]`, and one source object under the key the reader's `result_field` names. The built-in readers use the keys `session`, `page`, `note` and `reminder`; a plug-in reader names its own, and a client ignores keys it does not know. `flags` carries the text record's quality flags, each once, in their order; it is `[]` until a producer fills them.

### 3.4 Askers, keys and pools *(planned)*

- **Every route has a key.** The server reads a key file (keys live in the system keychain, never in the profile) mapping each key to `{asker, pool}`. The request's own `asker` field is logged as a hint and never trusted. A local call with no key is the owner only when it comes over the 0600 socket from the owner's user; the facade always needs a key.
- **A pool is server-side and default-deny.** The profile defines it (4.5). A pooled asker sees a document only if its source is in the pool and its path starts with an allowed prefix. Sources with `others_words` are never in a pool unless the pool names them.
- **Effective scope is the requested scope narrowed by the pool,** applied before ranking in both the vector and the exact path, so scores, snippets and counts never reflect a hidden document. Until pools exist, the server's per-document check covers `show` only.
- **A pooled asker gets less back:** no `timings`, no `index` block, no counts in `status`, a generic `internal` error with the detail kept in the server's log, `page.sessions` filtered, and the same "no document matches" for a hidden document as for one that doesn't exist. Pooled routes never fall back to running a search themselves; when the server is busy or down they answer `busy`.
- **The log records the asker resolved from the key and the pool.** A pooled asker reads only its own rows; `replay` and `report` are owner-only.

### 3.5 Errors

`protocol, bad-request, unknown-op, empty-query, busy, no-vectors, lock-mismatch, sanity, already-running, forbidden, internal, restarting`. `forbidden` is new in v1 and only ever answers the owner-only ops; for documents, a hidden one is reported as missing. `busy` also answers a `forget` while a collect or a page fetch runs, and `no-vectors` a search by meaning on a server that can't run one, and an exact search before any index exists. `restarting` carries `"retry": true`: the server leaves rather than answer from settings that moved since it started (the profile file, or the record of the space searches use, compared by path, inode, size and modification time before each request is read; a shutdown is still answered), and a server the client started on `/usr/bin/python3` because there was no venv answers a search by meaning with it once a venv exists. The client then asks once more, of a server started afresh (amendment 7).

### 3.6 The Claude plugin

The repo's `claude-plugin/` is a Claude Code plugin, and a front end like any other: one skill and its manifest and README, with no hooks, no MCP server, no package-manager file and no process of its own, so it reaches the index only through the `hayfind` command and the server behind it. The skill runs `doctor`, `search`, `show`, `mark` and `history`, each with `--json` where it reads the answer, and every command and option it names must be one the command line has. It names the release it belongs to (`hayfind X.Y.Z or newer`, the manifest's version, which must be the package's) and installs only that release, from its release's wheel, and only on the user's yes, as with every setup step it offers. `hayfind --version` prints `hayfind X.Y.Z`, the package's version, and `doctor --json` carries the same as `version`, so a front end can tell an older install by its number: both answer even when the profile can't be used (one written for a newer hayfind, say), doctor reporting the profile as a failed check, while every other command stops with the reason. The skill's frontmatter holds only its name and description, each as text, so it grants Claude no tool of its own: the plugin's tests read SKILL.md as written and split it only at a newline, and refuse any other line there in any spelling (a quoted key, a space or a tab before the colon, a flow mapping), a line holding `---` or a line break other than a newline, a key given twice, and a name or description a YAML parser would read as anything but a whole string; only a line that is exactly `---` opens or closes it. A search the user asked for passes `--initiator owner` and one Claude makes on its own `--initiator claude` (3.2), so the log tells them apart whatever name the profile gives the owner; it shows earlier searches only when the user asks for them. It runs only on a Mac where hayfind is set up. Its README allows, in both forms the skill writes the command (`hayfind` and `~/.local/bin/hayfind`), only the commands the skill runs on its own, one rule per command; every other command stays on ask, and a command the skill starts naming stays on ask until it is decided.

## 4. The profile

How one Mac runs hayfind: its tier, what it reads, what it never reads, when it works, and who else may ask.

### 4.1 Format and place

One JSON file, `~/.config/hayfind/profile.json`, overridable with `HAYFIND_PROFILE`. JSON, not TOML, because the scheduler and the readers run on the system `/usr/bin/python3` (3.9 on current macOS, no `tomllib`) to keep the Full Disk Access grant, and they must read the profile too. `hayfind profile edit` checks it against the schema before saving. A missing file at the default place means the defaults below; a missing file at a place that was named (an argument or `HAYFIND_PROFILE`) is an error.

```json
{
  "contract": "profile", "contract_version": 1,
  "tier": "small",
  "models": {"embedder": "f2llm-v2-0.6b", "reranker": null, "device": "auto"},
  "roots": [],
  "sources": {"claude_transcripts": true, "apple_notes": false, "apple_reminders": false},
  "exclude": {"paths": [], "marker_file": ".hayfind-ignore"},
  "tags": {"marker_file": null, "depth": 1},
  "plugin_paths": [],
  "schedule": {"policy": "idle", "idle_min_s": 300, "heavy_needs_ac": true, "light_on_battery": false,
               "thermal_max": "nominal", "pressure_max": "normal", "quiet_hours": null},
  "memory": {"reranker_min_free_gib": null, "max_model_procs": 1},
  "timezone": null,
  "notify": {"backend": "macos"},
  "launchd": {"label_prefix": "io.github.razorii.hayfind"},
  "tools": {},
  "pools": {}
}
```

`null` means "work it out": the timezone is the system's, the reranker's memory floor is the larger of its tier's (24 GB on tier 3) and 3/8 of the Mac's memory, `device` picks the GPU when there is one. The profile setup writes leaves the floor out, so this rule gives it. `roots` is empty by default (amendment 4): the folders a user would most want indexed, such as `~/Documents`, are protected by macOS, and a fresh install has no Full Disk Access yet, so setup takes the folders and says which need the grant: `hayfind setup --root PATH` (repeatable) writes each folder that exists into the profile's `roots` (a new profile's, or after an existing one's own, every other key kept) and names those in or holding a place macOS protects (`~/Documents`, `~/Desktop`, `~/Downloads`, iCloud Drive, a cloud storage folder, another volume; the home folder holds `~/Documents`, the root other volumes), which the index job reads only once `/bin/bash` has Full Disk Access.

**Source switches.** `sources.<key>` false switches a reader off: the contract's keys `claude_transcripts`, `apple_notes` and `apple_reminders` name the conversation, Notes and Reminders readers, and any reader can also be switched by its own name or by any of its aliases (the one alias map every command takes); a reader is on unless one of its switches says false, so a plug-in reader is on by default. Collect never reads a source that is off and deletes nothing of it (its documents stay searchable); `collect` and `status` name it as off. A switch that turns on a key no installed reader answers to is shown as missing.

**Roots.** Every folder in `roots` is read, in its order. A file of the first root is the document `file:<path relative to it>`; a file of a later root is `file:<absolute path>`, so two roots never give one id; a root inside another, as written or once its symlinks are resolved, is read once, by the root listed first. Each root's folders that can't be listed, are evicted or are excluded only ever stand for that root's own documents. Folder tags (`tags.marker_file`) are the first root's folders, so a later root's documents carry none.

Objects in a profile merge key by key into the defaults; lists and `null` replace. These optional keys may also appear (unknown keys are ignored, so they need no version change):

| Key | Default | Means |
|---|---|---|
| `readers.<name>` | `{}` | settings for one reader; the reader checks them itself |
| `models.challenger` | `null` | a second embedder built beside the main one, for comparison |
| `models.dtype` | `"auto"` | the dtype an embedder's vector space is built in, `bfloat16` or `float16`; part of its lock, so a change builds a new space. `auto`: the tier's (4.3), unless setup's timing probe chose one |
| `bench.dir` | `null` | an embedding benchmark folder whose model rows the install's drift check compares with the core's |
| `gpu.lock_dir` | `null` | the folder holding the GPU lock (null: the state folder's `run/`); `hayfind setup` makes it 0700, with every missing folder its path goes through, at the path as written (a `..` included), so setup and every model process use one folder; it checks one that is there without changing it (one another account owns, or other accounts may write in, is a problem: exit 1), and refuses (exit 3) a home folder or one holding it, another account's home folder and a system folder, judged by where the path resolves |
| `tools.<name>` | — | the absolute path of one external tool |
| `tools.extra_path` | `[]` | folders added after `/usr/bin:/bin:/usr/sbin:/sbin` in every job's `PATH` |
| `pages.fetch` | `false` | fetch the pages that conversations link to; this sends their URLs off the Mac. Off, `pages fetch` requests nothing and `pages refetch` is refused; `pages sync` and `pages list` work either way |
| `pages.user_agent` | `null` | the User-Agent of every page request, 1 to 200 printable ASCII characters (null: the core's own) |
| `pages.fetcher` | `null` | the page fetcher for every URL no route claims, by name (null: the first one installed; the core's own is `plain`) |
| `pages.helper_python` | `null` | the interpreter a route's helper script runs on, an absolute or `~/` path, for routes that use one |
| `notify.subject_prefix` | `null` | every alert subject's prefix (null: the backend's own, else `hayfind: `) |
| `notify.smtp` | — | the `smtp` backend's server: `host`; `port` (null: 465 with `ssl`, else 587); `security`, `starttls` (the default) or `ssl`; `from`; `to`, one address or a list; `user` (null: `from`); `keychain_service` (below) |
| `notify.<name>` | `{}` | settings for a plug-in notify backend; the backend checks them itself |
| `readers.convo.projects` | `~/.claude/projects` | the folder the conversation reader reads transcripts from |
| `readers.convo.owner_label` | `"User"` | how a chunk names the person at the keyboard (`<label>: …`): one line, no colon, and not the assistant's own label |
| `readers.convo.fetch_tools` | none | a regular expression, or a list of them: a shell command a session ran that matches one fetched every URL on its command line. None: only the assistant's own web-fetch tool counts |
| `readers.convo.skip_projects` | `[]` | transcript folders never read: a folder's name, or a working folder's path starting with `/` or `~` (resolved against `$HOME`), turned into its transcript folder's name |
| `log.owner_initiator` | `"owner"` | the initiator recorded in the search log for the owner's own searches (3.2), and the name of the owner's group in `report`; `claude` and `unknown`, the other two initiators, give `"owner"` |
| `log.owner_askers` | `["cli"]` | the askers whose searches naming no initiator are the owner's (3.2): the command line by default; an owner whose own agent searches for them adds that agent's asker. `[]`: none |
| `exclude.dir_names` | `[]` | folder names never descended into, wherever they are |

**Notify backends.** `notify.backend` names the notifier: `none` (nothing is sent; the alert still goes to the event log), `log` (one JSON line per alert in the state folder's `logs/alerts.jsonl`, attachments saved beside it), `macos` (the default: a notification plus the same log line; a notification can't carry a file, so it shows each attachment's saved path), `smtp` (a mail through `notify.smtp`), or a plug-in's. `notify.smtp.keychain_service` is the name of the one login-Keychain item that holds the password, read only when a mail goes out; the profile never holds the password itself, and null means the server is used without logging in. A plug-in backend is a module in a `plugin_paths` folder that declares `NOTIFY_BACKEND = NotifyBackend(name, send, subject_prefix=None, api=1)` or `NOTIFY_BACKENDS = [...]`; `send(subject, body, attachments, settings)` returns `"sent"` once its job is done or `"not sent: <why>"`, and `settings` is the profile's `notify.<name>` object. A plug-in can't take a built-in backend's name. Whatever the backend, an alert's subject never names the product, which its prefix names once (collect's subjects name their step: `collect couldn't find file`); an alert carries no private text (the step, exit codes, counts and log paths only), goes out at most once per 24 hours for the same kind and subject, and is recorded in the event log with the backend that handled it.

**Page fetchers, routes and skip rules.** A route is one site's own way in: it claims a URL and fetches it itself. Every URL no route claims goes to the page fetcher `pages.fetcher` names (unset: the first one installed, by order and then name). The core registers no route and one fetcher, `plain`, which makes one GET through `/usr/bin/curl` (or `tools.curl`), follows redirects by hand, checks every redirect target and resolved address against the skip rules, and keeps text and HTML only. A module in a `plugin_paths` folder adds routes (`PAGE_ROUTE` or `PAGE_ROUTES`: `Route(name, match, fetch=None, python=None, per_run=None, order=100, api=1, reads_api=None)`), fetchers (`PAGE_FETCHER` or `PAGE_FETCHERS`) and skip rules (`PAGE_SKIP_RULE` or `PAGE_SKIP_RULES`: `SkipRule(name, check, order=100, api=1)`); routes, fetchers and skip rules share one namespace, and a name that is taken is refused. A skip rule's `check(url, parts, host, path)` returns the reason a URL is never requested, or None; the rules are asked after the credentials and scheme checks and before the core's own (logged-in pages, LAN addresses, API endpoints, downloads), by order and then name, and one that raises keeps the URL from being requested. A route whose `reads_api(url, parts, host, path)` answers True for an `api.*` URL takes it past the API-endpoint rule to its `match`. While a plug-in folder has any problem (a module that fails to load, a route, fetcher or skip rule refused), `pages fetch` and `pages refetch` request nothing and exit 1, since what didn't load could be a route or a skip rule that keeps pages on the Mac. `pages refetch` refuses (exit 5) a page the owner forgot. A fetcher hands each result to the core's mapping with its own label, which the reasons stored for a page it found behind a login or refused as local name (`plain` stores "plain fetcher").

### 4.2 Folders

| What | Default | Override |
|---|---|---|
| Profile | `~/.config/hayfind/profile.json` | `HAYFIND_PROFILE` |
| State: index, vectors, derived text, search log, staging, socket | `~/.hayfind/` | `HAYFIND_HOME` |
| launchd stdout and stderr | `~/Library/Logs/hayfind/` | — (launchd can't write logs inside `~/Documents`) |
| Model weights | the Hugging Face cache | `HF_HOME` (`HF_HUB_CACHE` for its hub folder alone) |

The state folder is excluded from Time Machine by default and must not sit inside a cloud-synced folder; setup refuses one that does.

**Setup, deploy and the launchd jobs.** `hayfind setup` makes the state folder (0700, excluded from Time Machine before anything lands in it; refused inside iCloud Drive, `~/Documents`, `~/Desktop`, a Dropbox, Google Drive, OneDrive or Box folder, inside `~/Downloads`, when it is the home folder, the root or a folder holding a home folder, and when its socket path would pass 103 bytes; folders compare as the volume compares names, so on a case-insensitive volume `~/documents` is `~/Documents`), writes the profile at the default place only when there is none (a profile `HAYFIND_PROFILE` names must exist) and, with `--root`, adds folders to an existing profile, named or not (4.1), makes the folder the profile's `gpu.lock_dir` names (4.1), deploys, and renders three launchd jobs, `<label_prefix>.index` (every 900 seconds, `/bin/bash` first), `<label_prefix>.server` (socket-activated, the venv's Python, offline) and `<label_prefix>.freshness` (daily), into the state folder's `launchd/`. It loads nothing unless asked (`--load server|all`; `--unload` takes them out). A non-default `HAYFIND_HOME` or `HAYFIND_PROFILE`, and an `HF_HOME` or `HF_HUB_CACHE` setup's caller has, is written into every job, so launchd's runs read the same state, profile and model weights. Setup writes no `HOME` into a job, and launchd runs every job with the account's own home: a setup run with `HOME` moved (a test home) leaves out a `HAYFIND_HOME` or `HAYFIND_PROFILE` that is the default under that `HOME`, so its jobs read the account's own state folder and profile, and a second install's own `label_prefix` keeps its labels apart from the first one's but not its state. Every step is safe to repeat; `--plan` says what setup would do, the models the models step would get among it, each with its repository, pinned revision and download size, and writes nothing, `--venv` makes the venv the model tiers need through uv (the profile's `tools.uv`, else the first on `PATH`, else the first program of `/opt/homebrew/bin/uv`, `/usr/local/bin/uv`, `~/.local/bin/uv` and `~/.cargo/bin/uv`, so a run with a bare `PATH`, from ssh, cron or launchd, finds it; with none, setup stops, exit 1, before anything is made, saying what is missing and how to install it), on CPython 3.14.8 exactly with the `models` extra's pins installed under the constraints file the package ships (`venv-constraints.txt`, every package the venv ends up with at an exact version; one that is missing, holds a loose line or holds a pin at another version stops setup, exit 1, before anything is made; a venv that is there is kept only when its own interpreter says it is CPython 3.14.8, and is made again otherwise) and its packages compiled to bytecode, offline (what uv installs, and a kept venv's by its own Python), so the first search or embed doesn't write the bytecode first, and then runs the models step, `--models` runs the models step alone (it downloads, of the pinned revision of each model the profile runs, the files its loader reads: the root's configs, tokenizer files, chat templates, model card, code and weights in one format, and every module folder its `modules.json` names, never an export in another format or the repository's images; none on tier 0, on the venv where their files aren't there yet, into the cache `HF_HUB_CACHE`, `HF_HOME` or the default names, which the jobs and the server read, then proves each resolves with the hub offline; nothing else ever downloads a model), `--root PATH` adds a folder to index (4.1), and `--no-deploy` leaves the deploy out. The server job runs on the venv's Python whenever there is a venv, on every tier (launchd starts it again as it was rendered after a change of tier, and on a profile that runs no embedder it answers in exact mode), and on `/usr/bin/python3` (exact searches, `show`, `mark`, `forget` and `status`) while there is none; a run that would render another server job than the one installed says which `--load` installs it. Setup exits 0 when done, 1 when a step failed, 2 on a usage error (a root that is no folder, or is the state folder) and 3 when it refuses the state folder or the profile's `gpu.lock_dir`. `hayfind doctor [--json]` checks the setup and changes nothing: one line per check (`ok`, `info`, `warn` or `fail`, with the fix where there is one), exit 0 when every run can start, warnings or not, and 3 when a check fails, such as a server job whose interpreter or program doesn't exist. Its `gpu_lock` check fails when the GPU lock folder is missing and no model process could make it (its parent missing or not writable), isn't a folder this account can write, or holds a `gpu.lock` it can't open, since every search by meaning and the index job's embed step take the lock there; it warns when the folder is missing but a model process would make it, and when another account owns it or other accounts may write in it, and only informs on a profile that runs no model. Its `log_initiator` check warns when a search log made before this version has a CHECK that leaves out the profile's `log.owner_initiator` (3.2). Its `telemetry` check warns only when the venv holds onnxruntime, which setup never installs, and onnxruntime's telemetry folder changed after the venv was made; a folder another app made (the venv holds no onnxruntime, or nothing in the folder is newer than the venv) is an `info` line saying so. Its `deny_lists` check puts the deny-lists together as collect's guard does (4.5) and fails when that can't be done, since every collect then refuses to start: for a folder in `plugin_paths` that isn't there or can't be listed, with the fix "restore the folder or take it out of plugin_paths", and for a plug-in whose `DENYLIST_EXTRA` can't be read or used, naming the file; while it fails, no reader is probed, and each reader the profile switches on warns that it wasn't. Its reader check applies collect's own rule (2.4), so a reader warns whenever a collect would alert about it: to a probe that finds nothing there, a source collect counts as required (a folder in `roots`, or a source whose documents the index holds, or may hold when the index can't be read) warns, since every collect then fails while it still starts, naming the reader and the fix ("make the folder, or take it out of roots" for a root), never the path, and a copy the index job makes under its own grant that isn't there warns as collect's alert does, that Full Disk Access may have dropped; any other such source gets an `info` line. A root the files reader leaves out while it reads the others warns too, named by its place in `roots` (its first entry there, a duplicate or another spelling of it counted as an entry) and its last path part, never the path, with the fix for what the probe found there. doctor reads the index without writing any of its files: rows a writer still holds in its write-ahead log are read through its `-shm` when that is there, and an `index_read` line says when they can't be (a `-wal` holding rows with no `-shm`), since the zone and reader checks may then miss the newest rows; the event lines a probe would log are kept in memory.

**What a deploy holds.** The deploy copies the package and every folder `plugin_paths` names into `code-<stamp>/` (a plug-in folder into `plugins/<id>/`, mapped in `DEPLOYED.json`'s `plugins`), so a launchd job never reads code from a synced or protected folder; code running from a deploy reads `plugin_paths` as those copies, while the deploy itself always plans from the folders the profile names. A plug-in module may hold a module-level literal `DEPLOY_FILES = {"<path in the code folder>": "<absolute or ~/ file>", …}`, read with `ast` and never run: the deploy copies each named file too. A path in the code folder is relative and plain and lies outside `hayfind/` and `plugins/`; any entry that can't be used, or two sources for one path, stops the deploy and keeps the code that runs.

**Status and setup hooks.** A module in a `plugin_paths` folder may declare `STATUS_HOOK = StatusHook(name, gather, render=None, api=1)` or `STATUS_HOOKS = [...]` (from `hayfind.hooks`): `gather(scan)` returns keys `status --json` shows besides the core's own (`scan` is false for `status --no-scan` and the server's status op), and `render(st)` returns the lines the text status prints for them, after the search log's line. A key the core or an earlier hook shows already, `warnings` and `hook_problems` (status sets them after the hooks run), and a hook that fails, are named under `hook_problems` and in a warning; the rest of status still shows. A `render` that returns one string prints it as one line. It may also declare `SETUP_HOOK = SetupHook(name, before_load=None, job=None, api=1)` or `SETUP_HOOKS = [...]`: `job(kind, job, state, env)` gets a copy of each job `hayfind setup` renders (a dict, as plistlib reads it) and returns the job to write instead, or None to keep it as rendered; a changed `Label` is refused, and changing the copy in place without returning it changes nothing; `before_load(kinds, state, env)` is asked before `--load` installs anything and returns None, or the reason the load is refused (exit 3, nothing installed or loaded). A setup hook that fails, or a plug-in folder whose setup hooks can't be read, refuses the load too. A hook's name is lowercase and taken once.

### 4.3 Tiers

Picked at setup from the Mac's memory, changeable later; a change of tier is a change of embedder, which builds a new vector space beside the old one and switches only at full coverage.

| Tier | Mac memory | Embedder | Reranker | Indexing peak |
|---|---|---|---|---|
| 0 exact | any | none (full-text index) | — | — |
| 1 small | under 24 GB | F2LLM-v2-0.6B; voyage-4-nano as the option for collections mostly not in English | none | about 3 GB, with no swap on a 16 GB Mac |
| 2 medium | 24–47 GB | F2LLM-v2-4B | none, or a small reranker if an evaluation earns it | about 12 GB; not for 16 GB, where it brings swap and critical memory pressure |
| 3 large | 48 GB and up | Nemotron-3-Embed-8B | Nemotron-3.5-Rerank-8B | 22–24 GB, the reranker about 25 GB more |

Only one model process runs at a time on every tier; the GPU lock guarantees it. A model is pinned by repository, revision, prompts, token cap and dtype; any change gives a new vector space, never an in-place rewrite.

The tiers ship with the core as data: each names its embedder (and the options it offers), its reranker, its dtype and the memory its reranker needs free, and each model its measured indexing peak and its download: the repository, revision, file count and bytes of the files its loader reads at the revision its row pins, which `setup --plan` and the models step show. Setup writes a tier's models into the profile; `hayfind profile set-tier <0-3|exact|small|medium|large|auto> [--embedder NAME] [--dry-run]` writes another tier's later (`auto`: the tier this Mac's memory picks; exit 0 written or shown, 2 a tier or embedder it doesn't offer, 3 a profile it can't write or that wouldn't load), and `models.*` is what runs. `hayfind models show` prints the tier, the space searches use, one being built beside it, the challenger and the reranker with their measured memory; `hayfind models challenger-ready` exits 0 when the daily challenger step should run, else 1. Tier 0 runs no model and needs no venv: a search answers in exact mode at once. The dtype is `float16` on tier 1, because `bfloat16` is slow on an M1 (`float16` ran 1.7 times faster there, with near-identical vectors), and `bfloat16` on tiers 2 and 3. voyage-4-nano runs its repository's own Python code when it loads; F2LLM-v2-0.6B doesn't. A vector space is an embedder and its lock (model, revision, prompts, dtype, token cap and padding), in a folder named for both. The space searches use is recorded in the state folder as soon as it holds vectors, complete or not. When the profile asks for another space (another embedder, another dtype, or a row that changed in a later core), searches keep the recorded space while the new one is built beside it, and the new one takes over only once it covers every chunk: searches never move to an incomplete space. The job's embed step refreshes the space searches use; building the new one is heavy work the scheduler starts on its own (4.4). With nothing recorded yet, an existing space of the profile's embedder is kept over an empty one.

### 4.4 Schedule

launchd starts the job every 15 minutes; the job decides what to do from what it can read with system tools: idle time, power source, thermal state, memory pressure, and whether a search is running.

| State | When | What runs |
|---|---|---|
| defer | on battery (unless `light_on_battery`), a thermal warning, memory pressure above normal, or quiet hours | nothing; logged |
| light | on power, pressure normal, the user may be active | collect and incremental embedding for up to 10 minutes, at background priority |
| heavy | on power, idle for `idle_min_s`, thermal nominal, free memory above the model's measured peak plus a margin | first build, re-derive queue, a new vector space, replay |
| yield | a search asks for the GPU | the batch stops within one batch and gives the GPU back |

A heavy run stops when the user comes back and resumes at the next tick. Exit codes: 0 done or stopped on time, 75 yielded to a search, 76 on battery, 77 user returned, 5 GPU busy; all but 0 mean "deferred", never "failed". A 5 means GPU busy only from a step that waits for the GPU lock: from collect or a re-derive step that reads originals it is a refusal to start (4.5, 4.6), which the job counts as a failed step. These are the codes of the scheduler's decision and of a step that stops; the job's own process exits 0 when its tick ran or only deferred, and 1 when a step failed, and its runs row counts the deferred steps.

`schedule.policy` is `idle` (the default: as the table says), `light` (never heavy work, so a first build, a new vector space, the re-derive and the daily steps never run) or `off` (every tick defers); the profile refuses any other name. `thermal_max` and `pressure_max` are the warmest thermal state (`nominal`, `fair`, `serious`, `critical`) and the highest memory pressure (`normal`, `warn`, `critical`) at which the job runs at all, so at the defaults any thermal warning, or pressure above normal, defers the tick; raising them lets light work run, never heavy work, which always needs thermal nominal and pressure normal. `light_on_battery` lets light work run on battery; with `heavy_needs_ac` false, heavy work may too. `quiet_hours` (`"22:00-07:00"`, over midnight when the end comes first) are read in the profile's zone. A reading the job can't take never defers on its own: it only keeps the tick from heavy work (a power reading that fails counts as on power). A run the owner starts by hand overrides the policy, the battery and quiet hours (it runs light), but not heat or memory pressure: then it collects and loads no model.

Which models a tick works on comes from the tier selection (4.3): the space searches use (main), the profile's new space while it is built beside main, and the challenger. Heavy work needs free memory above the largest measured indexing peak among those, plus 4 GiB; a model with no measured peak keeps every tick light. A light tick embeds the main space only, never the new one. While the main space holds no vectors yet (nothing recorded, nothing complete), its first build waits for a heavy tick; once a heavy tick has stored vectors and the space is recorded, light ticks carry on with it. On tier 0 no model loads on any tick and no venv is needed; heavy ticks still run the re-derive, `gc` and the report.

Light work runs at background priority, heavy work at normal priority. A heavy tick asks again just before its embedding (collect may have taken minutes), then embeds main for up to 60 minutes and, in the minutes left, the new space beside it. It then gates the re-derive queue (1.5): when a sample waits for its ranks, it compares them on the venv under the GPU lock, then applies the released documents until a deadline 20 minutes on. Once a day, on the first heavy tick after 03:00 in the index's zone, it builds the challenger and runs replay, `gc` and the report. Every tick that runs checks the producers' versions, which only queues. A heavy step stops within one batch when the user comes back (it is asked to through the GPU lock, as a search asks), and no more heavy work starts on that tick. Every job run records in its runs row the tick's `mode` as it ended (`defer`: nothing ran; `yield`, `light` or `heavy`), the `reason`, and `deferred_user`, the heavy work the user's return ended; `status` shows them. A tick that defers is not a failure, but it collects nothing, so freshness counts only job rows whose mode isn't `defer`.

### 4.5 Exclusions and pools

- **Never indexed, whatever the profile says:** credential stores, browser profiles and cookie stores, password-manager data, token caches, locked notes. The profile cannot turn this off.
- **The secret scan reads gitleaks' positions as gitleaks 8.30.1 reports them:** when the gitleaks it runs reports the position of a scan's canary token, or of the canary on the first or second line of its multibyte probe, in a way this hayfind doesn't read (another line or column, characters counted instead of bytes, or the probe's finding missing), collect stores nothing from that batch and exits 1, as for any other secret-scan failure. An item whose own canary doesn't come back at all was never read whole: that item alone is withheld (none of its text is stored), and the rest of the batch is stored as usual.
- **A big item is scanned as overlapping slices:** gitleaks 8.30.1 reads a file in fragments and never reports a secret across the cut between two, so an item (a chunk's text, or a document's meta item) of 100,000 bytes or more is staged as overlapping slices, each read as one fragment. Slices overlap by at least 8,192 bytes, and by more than twice the longest stretch any rule needs to see whole in that item: for the rules with a bound, three times 1,213 bytes, which covers a percent-encoded match; for the rules without one, a bound read from the item's own runs of key characters, its private keys, curl commands and otpauth links. A finding is redacted at its place in the item and counted once, and every slice's canary must come back, or the item is withheld as above. The item is withheld whole, rule `ls-unsliceable`, wherever no slicing is shown safe for it: its slices would need more overlap than half a slice (48,000 bytes; one run of key characters longer than about 21,000 bytes needs that); a finding reported where a slice is cut is longer than that bound (a secret found only after decoding is reported as its whole encoded segment, which can run the length of a line) and no other slice's finding covers it; or the gitleaks the scan runs isn't 8.30.1, the version the bounds come from. A chunk withheld so is stored as its withheld line; a document whose meta item it is is stored with its title, links and other metadata withheld when its path, scanned alone, is clean, and isn't stored otherwise. What slicing can't see is a secret that exists only after decoding and needs more than the raw text shows (a marker, quote or line break written encoded, or text encoded twice), when no slice reports any part of it. An item under 100,000 bytes is scanned as before, in both passes.
- **Adding to the never-indexed lists:** a module in a `plugin_paths` folder may hold a module-level literal `DENYLIST_EXTRA = {"<list>": [entries], …}` naming any of the six deny lists (`CREDENTIAL_PATHS`, `CREDENTIAL_NAME_PARTS`, `BROWSER_STORE_DIRS`, `BROWSER_PROFILE_MARKERS`, `CREDENTIAL_FILES`, `CREDENTIAL_FILE_PARTS`). It is read with `ast` from the file's text and never run. Extras only add: a plug-in can't remove an entry, widen a list that exempts a file, or allow anything. A `CREDENTIAL_PATHS` entry must be absolute or start with `~`, and a name entry must hold no `/`; the entries of the three name lists matched against a lower-cased name are NFC-normalised and lower-cased. A plug-in folder that can't be listed, a file that can't be read or parsed, an extras value of the wrong shape, or an entry that could never match stops the guard, and with it collection: collect refuses to start in one line naming the folder or the plug-in file, with exit 5, and reads nothing, and so do the re-derive steps that read originals (`sample`, `gate` and `apply` of `python -m hayfind.derived`, 1.5), while `check`, which reads none, exits 0 and logs that it couldn't read the files reader's producers (the index job never reaches it then, since collect's refusal ends the run); `hayfind doctor`'s `deny_lists` check fails for the same cause (4.2).
- **Excluded by the user:** paths in `exclude.paths`, folders named in `exclude.dir_names` (by the files reader), and any folder holding the `exclude.marker_file` (default `.hayfind-ignore`; looked for, never opened). An `exclude.paths` entry is compared after resolving symlinks and NFC-normalising, with a trailing slash, so `Shared/` never takes `Shared-private/`, and also by device and inode, so a spelling in another case matches on a case-insensitive volume. The core applies them in its folder walk, which the built-in readers list folders through: nothing at or below an entry, or in a marked folder, is listed or read. A plug-in reader that lists folders itself must list them through that walk, or check each path with the core's `excluded(path)`. A document under a place excluded later is deleted when collect next runs its reader, whatever the reader's `on_gone` says (an excluded conversation is deleted, not kept as missing), under the delete cap. A reader that opens a file at a fixed path rather than through the walk checks it with `excluded(path)` first and treats an excluded file as gone. The built-in Notes reader does so for the Notes store: an excluded store probes ok, is never read or copied, and its notes leave the index through the delete guards; the Reminders stores are listed through the walk, and a folder whose stores are all excluded probes ok.
- **Pools** *(planned)*: `"pools": {"<name>": {"sources": [...], "path_prefixes": [...], "deny_path_prefixes": [...]}}`. Prefixes are compared after resolving symlinks and NFC-normalising, with a trailing slash, so `Shared/` never admits `Shared-private/`. Which asker belongs to which pool lives in the key file (3.4), not here.

### 4.6 An existing index and its zone

An existing index keeps its zone, recorded as `timezone`, and that recorded zone always wins: once the core opens an index it writes and compares every date and time in the index's zone, whatever the profile or the system says, so a date filter or an ordering never shifts between rows written before and after an upgrade (amendment 5). A profile that names another zone is not refused; its `timezone` only decides the zone of a new index. A new index takes the profile's `timezone`, else the system's IANA zone (amendment 3), and is never created without one. A recorded zone this Mac doesn't know stops a writer; a reader keeps the zone it has. Changing an index's zone is a migration. An index of schema version 1 records no zone: `hayfind migrate` records the profile's or the system's zone only when its UTC offset equals the offset the index's own creation time carries, both at that time and now, and otherwise refuses. A run takes the index's zone before it takes its first time stamp. A writer (collect, `pages sync`, the job's run records) refuses an index of an older schema in one line naming `hayfind migrate`, with exit 5, and changes nothing; `status` flags such an index (`needs_migrate`).

## 5. Still open

1. **Does a pool also take tags,** not only path prefixes? Tags survive renames; prefixes don't.
2. **The transport for off-Mac askers** to the facade. An app that brings its own way off the Mac (Osaurus's iPhone app reaches the agents on the Mac directly on the same network, or through Osaurus's own servers) needs none from hayfind, which listens nowhere but the socket.

## Amendments to version 1

Amendments 1 to 9 were made before the first release, so the version stays 1. Amendment 10 came with 0.1.1 and adds a front end but nothing to the socket's protocol, so it changes no version either.

1. **Optional trailing `ReaderSpec` fields** after `named_places`: `result`, `on_gone`, `meta_prefix`, `claims` and `stat_keys` (2.1), and the probe's call shape, `probe(source, fresh=False, stats=None)`.
2. **Two `ctx` fields for particular readers** (2.2): `db`, a read-only index connection for a reader that builds on what the index holds, and `stores`, a folder for lasting copies a reader keeps between runs. `stats` is listed with the rest.
3. **A new index's zone** is the profile's `timezone`, else the system's IANA zone, where version 1 first said UTC (0, 4.6).
4. **The default `roots` is empty** (4.1), because the usual folders are protected by macOS and a fresh install has no Full Disk Access.
5. **An index's recorded zone always wins** (4.6), where version 1 first said the core refuses a profile whose zone has another UTC offset than the index's. Nothing is mixed either way: every row is still written in the index's own zone.
6. **Producers of text a reader converts** (1.1, 1.4, 1.5): the index's `doc_producer` rows stand in for text records, a unit is a document, and `office` joins the source kinds. The canonical JSON behind `producer_key` keeps non-ASCII characters as they are and fills in a missing `tool_version`, `engines` or `packs`. A skipped version is logged once and the owner is told only when the new text was worse, where version 1 first said the owner is told of every skip: `textutil`'s version is the system's, so every macOS update would otherwise send one.
7. **`restarting` joins the errors** (3.5), with `"retry": true`, so a running server never answers from settings that moved since it started (the profile, the space searches use) and the client needs no new error handling to get the answer from a new one.
8. **`history` joins the ops** (3.2), the owner's alone like `forget`, `shutdown`, `replay` and `report`. The search log's owner initiator is the profile's `log.owner_initiator` (4.1), which `--initiator owner` always names, and the owner's askers are the profile's `log.owner_askers`; a new log has no CHECK on the initiator, and an existing log keeps its own (3.2).
9. **Optional trailing `ReaderSpec` fields for how a source is listed, shown and redacted** (2.1): `listed_after`, `plural`, `id_prefix`, `describe`, `withheld_title` and `card_exempt_keys`, so a plug-in reader is listed, shown and redacted as precisely as a built-in one and the core names no source it doesn't ship. A reader that sets none behaves as before.
10. **`hayfind mcp`, a front end over stdio** (3.1), with 0.1.1: two read-only tools over `search` and `show`, no port, and no op only the owner may call. The HTTP facade stays planned, and the transport for off-Mac askers stays open only for it (5).
