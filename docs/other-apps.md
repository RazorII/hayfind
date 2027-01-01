# Using hayfind from other apps

`hayfind mcp` lets apps on your Mac search hayfind: Claude Desktop, and Osaurus with a model that runs on the Mac, including from Osaurus's iPhone app. This page sets each one up and says what each one hands over. The steps are numbered through the whole page, so a report can name the step that went wrong.

Claude Desktop and Osaurus were tested on 2026-12-26 and 2026-12-27 in a test account on a MacBook Air (M1, 16 GB, macOS 27.3), with a test build of hayfind 0.1.7, Claude Desktop 20.3155.1, Osaurus 1.0.25 and Ollama 0.40.19. Claude Code was tested on 2026-11-29 (2.1.296, with hayfind 0.1.1, on macOS 26.6). The iPhone steps for Osaurus ran on another Mac (macOS 27.2.1, Osaurus 1.0.15, Ollama 0.40.19) with an agent set up by hand on a larger model, and the Osaurus iPhone app's TestFlight build 1.0 (15). That Mac was already paired with the six-digit code, and the phone was away from home, so it went through Osaurus's servers; a new pairing (step 15) and a question on the same network weren't tried. In the iPhone test, Osaurus ran a model in Ollama. These apps ship often, so a menu can have moved since: where a step links to an app's docs, those docs win where they differ.

## Pick a route

The index and every search stay on the Mac on every route. What differs is which model reads the results, and where they go from there.

Osaurus is needed only for the two Osaurus routes, Ollama only for the second of them, and Osaurus's iPhone app only to ask from the phone.

| Route | Where you ask | Who reads the results | Where the results go |
|---|---|---|---|
| The terminal | the Mac | you | nowhere |
| Claude Code, with the plugin | the Mac, or the iPhone through Remote Control | Claude | to Anthropic, like the rest of the conversation |
| Claude Desktop, chat and Cowork, with `hayfind mcp` | the Mac | Claude | to Anthropic, like the rest of the conversation |
| Osaurus with a model of its own, with `hayfind mcp` | the Mac, or the iPhone in Osaurus's app | that model, on the Mac | nowhere off the Mac; asked from the iPhone, to the phone too: directly on the same network, or through Osaurus's servers, end-to-end encrypted, with Anywhere (Beta) on |
| Osaurus with a model in Ollama, with `hayfind mcp` | the same | that model, on the Mac | the same |

Know what that hands over: an app connected to `hayfind mcp` can search and read everything hayfind indexes. While finding files by name is on, it can also find the names of files hayfind can't read, such as photos and videos, in the folders you index. A file that one of your documents mentions is listed with that document either way. Connect only apps you trust with all of it, keep an Osaurus agent that has these tools on a model that runs on the Mac, and don't share that agent with anyone.

`hayfind mcp` has three tools, `search`, `read` and `link`, and nothing that changes or forgets anything. `link` takes a file's name or its full path and says where the file is, with its link when it has one. A name is enough when only one file has it. All three take `links`, the device you want to open a file on: `iphone`, `mac` or `both`. The model sets it from what you ask. `link` answers only for files hayfind has in its index or its list of names, and it doesn't look at the disk. `search` takes `folders` (absolute paths, or paths starting with `~`) to look only in those folders and below. The app starts it as you, and it asks hayfind's search server over the same unix socket the `hayfind` command uses, which only your account can reach, so it opens no network port. It also handles a few things models do: it strips the quotes, backticks and stray line breaks a model leaves around an id it copies, and it turns hayfind's errors into a sentence the model can act on.

## Before you start

1. Install and set up hayfind as the [README](../README.md#install) says, with the jobs loaded: `hayfind setup` does that, and so does `hayfind setup --root <folder> --venv --load all`. `hayfind mcp` never starts the search server itself: when its job isn't loaded, the tools answer with an error that names `hayfind setup --load server`. If you chose exact search only, or left out `--venv`, every search is exact.

Set each app up with what `hayfind mcp connect` gives you, as below: it names your installed `hayfind` command, so the app's copy keeps up when you upgrade, while a copy started with a fixed version, such as `uvx hayfind@0.2.0 mcp`, stays at that version.

## Claude

2. **Claude Code.** Install the plugin as the README's [Use it with Claude](../README.md#use-it-with-claude) says. It runs the `hayfind` command and needs no `hayfind mcp`.
3. **Claude Code from the iPhone.** In a Terminal on the Mac, run `claude remote-control` and answer its questions: trust the folder (in your home folder it asks every time) and Enable Remote Control. In a session that's already running, type `/remote-control` instead ([Claude Code's Remote Control docs](https://code.claude.com/docs/en/remote-control)). On an iPhone signed in to the same Claude account, the session then shows in the Claude app's Code tab; or press the space bar in the Terminal to show a QR code and scan it. The plugin works in that session as it does at the Mac. Remote Control needs a Pro, Max, Ultra, Team or Enterprise plan (on Team and Enterprise an Owner switches it on first), and API keys aren't supported. The session stops answering while the Mac sleeps and picks up again when it wakes. The Claude app's own chats on the iPhone can't reach hayfind: hayfind listens on nothing but a socket on the Mac.
4. **Claude Desktop, chat and Cowork.** Make hayfind's extension for Claude Desktop, with the full path of your `hayfind` command in it, and open it:

   ```
   hayfind mcp connect claude-desktop --mcpb > hayfind.mcpb
   open hayfind.mcpb
   ```

   Claude Desktop asks before it installs an extension: click Install, and Install once more when it asks whether you want to install hayfind. Don't pass the `hayfind.mcpb` file on: your account's name is in it. To check: open Settings, Plugins: hayfind should be listed there as a Desktop extension. An answer that searched shows "Used Hayfind" above it. Cowork tasks search through the same extension. If you added hayfind to `claude_desktop_config.json` by hand with an earlier version, that entry keeps working and you don't need the extension too; `hayfind mcp connect claude-desktop` without `--mcpb` still prints it.

   To use that file instead of the extension, run `hayfind mcp connect claude-desktop`. It prints a block like this one, with the full path of your `hayfind` command:

   ```json
   {
     "mcpServers": {
       "hayfind": {
         "command": "/Users/you/.local/bin/hayfind",
         "args": ["mcp", "--asker", "claude-desktop"]
       }
     }
   }
   ```

   Open `~/Library/Application Support/Claude/claude_desktop_config.json` in a text editor ([MCP's guide to local servers](https://modelcontextprotocol.io/docs/develop/connect-local-servers)). If it isn't there, make it, with the block as its whole content. If it is, put the `hayfind` entry inside its `mcpServers`, beside any servers already there with a comma between them. Claude Desktop keeps settings of its own in the file too, so if it has no `mcpServers` yet, add the block's `"mcpServers": { … }` part beside them, with a comma after the entry before it. Save it, then quit Claude Desktop with Command-Q and open it again. To check: click + at the bottom left of the message box, then Plugins and Connectors: hayfind should be listed and switched on. An answer that searched shows "Used Hayfind" above it. Cowork tasks search through the same entry.

## Osaurus, with a model of its own

[Osaurus](https://osaurus.ai) is a Mac app that runs AI agents with the tools you give them. Here its agent runs a model in Osaurus itself, and searches with `hayfind mcp`. You need no other app for that.

5. **Osaurus.** Install it with `brew install --cask osaurus`, or from [osaurus.ai/download](https://osaurus.ai/download) (Apple silicon, macOS 15.5 or later, and Osaurus 1.0.19 or later for this page; [Osaurus's install docs](https://docs.osaurus.ai/installation)). Homebrew also puts the `osaurus` command on your PATH, which steps 6 and 7 need; after the download, add it under Settings, Server, Command Line Tool, Install CLI. Read each screen of its first launch before you press anything. On the first, switch "Share anonymous usage data" off before you press Get started: it stays on unless you do. On the model screen, choose "Keep it private, on this Mac". It downloads a model Osaurus runs itself (3.68 GB), which these steps don't use, but it keeps Osaurus's own default on the Mac; "Start chatting right away" makes a model on Osaurus's cloud the default instead. Whatever you pick, the first launch adds five starter agents that Osaurus may hand work to, and switches the Privacy Filter on, which matters here only with a model in Ollama (step 13). Afterwards, under Settings, Privacy & Security, Data Collection, make sure Share Anonymous Usage Data is off. Send Crash Reports is on from the first launch, so switch it off too if you'd rather not send those ([Osaurus's telemetry docs](https://docs.osaurus.ai/telemetry)).
6. **The model.** Fetch it into Osaurus: `osaurus pull mlx-community/Qwen3.5-4B-nvfp4`, a model that runs on the Mac and can call tools (3.0 GB, for a Mac with 16 GB of memory or more). `osaurus list` then shows it as `qwen3.5-4b-nvfp4`. With 64 GB of memory or more you can fetch a larger one instead: `osaurus pull OsaurusAI/Qwen4-35B-A3B-JANG_4M` (34 GB).
7. **hayfind's settings.** Hand them to Osaurus:

   ```
   hayfind mcp connect osaurus --apply
   ```

   A new hayfind agent gets the 4B model from step 6. For another one, name it: `hayfind mcp connect osaurus --model OsaurusAI/Qwen4-35B-A3B-JANG_4M --apply`. If Osaurus doesn't have the model yet, hayfind says which line fetches it.

   It needs Osaurus 1.0.19 or later. The first time, Osaurus asks in a window of its own whether to allow the `osaurus` command: click Allow. Then hayfind shows what will change in Osaurus, and asks you.

   It adds an MCP server and an agent, both named `hayfind`. The server runs on the Mac itself, with the full path of your `hayfind` command. The agent runs your model with the three hayfind tools, with web search, knowledge, memory, browser, computer use, Apple apps, sandbox and subagents off, outside the Orchestrator's subagents (the Orchestrator is Osaurus's default agent, which can hand work to other agents). It switches on no relay.

   One more thing can change, and it counts for all your agents: Osaurus's Core Model and Compaction Model read their chats. When one of them is a cloud model, or hayfind can't tell where it runs, it becomes the hayfind agent's model, so those chats stay on the Mac. Otherwise both stay as they are. No other setting changes.

   After your yes, `--apply` runs Osaurus's own `osaurus config apply` with `--yes`, which Osaurus asks for because hayfind's server is a command that runs outside its sandbox: the command is hayfind's own. When Osaurus has started that server and the agent still lacks its three tools, `--apply` applies the settings once more, then says it's connected. Running it again only updates the same entries, and the agent keeps the model it has. Run it again after you upgrade from 0.1.6 or earlier, so the agent gets `link`. To print the settings instead, for `osaurus config plan`, leave out `--apply` and name the model with `--model`. Run it before you pair a phone.
8. **Check it.** In Settings, Tools & MCP, Services, the hayfind row should say it's connected, with three tools, each marked read-only, and Test Connections, in the ⋯ menu of the Services header, checks every service again ([Osaurus's MCP docs](https://docs.osaurus.ai/remote-mcp-providers)). Tools & MCP, All Tools lists them as `hayfind_search`, `hayfind_read` and `hayfind_link`, and Settings, Agents, hayfind, Abilities, Tools should list exactly those three ([Osaurus's agent docs](https://docs.osaurus.ai/agents)). If hayfind isn't connected, quit Osaurus and open it again. Then ask the hayfind agent something only your files know: its answer comes under a "Worked for …" row that says how many steps it took; open it to see them.
9. **Thinking.** Step 7 switches thinking off for the 4B model (thinking is the model reasoning to itself before it answers), so it answers sooner. A larger model in Osaurus keeps its own setting, because it answers worse without thinking.

## Osaurus, with a model in Ollama

[Ollama](https://ollama.com) is a second app that runs models, and Osaurus can use a model in it. For the small model that can be faster: on the two Macs we timed, Ollama read long texts, such as search results, faster, most of all on the newer Mac. Osaurus wrote the answers faster. On the MacBook Air (M1, 16 GB), nine questions to the hayfind agent took about as long either way. [The runner speed test](runner-speed.md) shows how it is on your Mac. Do step 5 first; steps 6 and 7 aren't needed for this.

10. **Ollama.** Install it with `brew install --cask ollama-app`, or from [ollama.com/download](https://ollama.com/download) (macOS 14 or later). Open it (`open -a Ollama`). In Ollama's settings, switch Cloud off, so it offers no cloud models or web search, and raise the context length (how much text the model takes in at once) to 64k ([Ollama's docs](https://docs.ollama.com/context-length)). Ollama's default depends on the memory the GPU can use: below 24 GiB it is 4k, too small for an agent with tools, and Osaurus can't raise it per request.
11. **Its model.** Fetch the model into Ollama: `ollama pull qwen3.5:4b`, a model that runs on the Mac and can call tools (3.3 to 4.0 GB). Osaurus checks that the model is there when step 12 applies hayfind's settings.
12. **Change the agent's model.** Run step 7's line with `--model`, which names the model the way Osaurus does: `Ollama`, a slash, and the model's name in Ollama ([Osaurus's configuration docs](https://docs.osaurus.ai/configuration)):

   ```
   hayfind mcp connect osaurus --model Ollama/qwen3.5:4b --apply
   ```

   It does what step 7 says, also when you left that step out. With a model in Ollama, two more things change in Osaurus as a whole:

   - Ollama becomes a provider in Osaurus (localhost, port 11434, base path /v1) that waits up to 300 s for an answer. Osaurus gives a provider 60 s, and on the 16 GB Mac this page was tested on, one step of the model took 59 s. If Osaurus doesn't have Ollama yet, its window Connect Ollama opens: leave the key empty, click Test Connection, then Save. If it has Ollama but has lost the key, the window is called Update Ollama credentials: type any word as the key, such as `ollama`, because Osaurus doesn't go on without one.
   - The same model becomes Osaurus's Core Model and Compaction Model, for all your agents. Both read your chats, so this keeps them on the Mac. hayfind knows a cloud model only by its name, so it doesn't recognise one you copied under another name.

   Thinking is off for this agent too. That needs Osaurus 1.0.19 or later: an older one stops the agent's chats with "The selected model does not advertise a Thinking switch". Check it as in step 8. To go back to Osaurus's own model, run step 7's line with `--model mlx-community/Qwen3.5-4B-nvfp4`.
13. **The Privacy Filter.** Osaurus switches it on during its first launch. Switch it off for the Ollama provider alone, under Settings, Privacy & Security, Privacy Filter, Per-Provider ([Osaurus's Privacy Filter docs](https://docs.osaurus.ai/privacy-filter)). It treats Ollama as a cloud provider even on this Mac, so it holds back tool results with an email address, a phone number or a link for your review and hands the model placeholders. Keep it on for every other provider.

## From the iPhone

14. Join [Osaurus's iPhone beta](https://testflight.apple.com/join/yTF86bVb) in TestFlight (iOS 26 or later).
15. **Pair it** ([Osaurus's Devices docs](https://docs.osaurus.ai/devices)). On the Mac, open Settings, then Sharing, Devices, Add a Device and Show Code, and confirm with Touch ID or your password. Scan the code with the Osaurus app. Both screens then show six digits: choose Numbers Match only if they're the same. Same Network is the default, and the phone then reaches the Mac only on the same network. For use away from home, choose Anywhere (Beta) when the Mac asks, which carries the traffic through Osaurus's servers, end-to-end encrypted; every device needs the same setting. An older app without Add a Device pairs with the 6-digit code under Devices, Mobile, as the docs say.
16. **Keep the Mac awake.** On the Devices page, under iPhone, switch on Keep Mac Awake for iPhone. A closed MacBook lid still puts the Mac to sleep, and then the phone can't reach it. Leave Run Agents for My Other Devices on, as it is by default.
17. On the phone, pick the hayfind agent, listed under your Mac's name. Leave its model as it is: choosing a model on the phone changes the agent's default model, not just that chat.
18. Ask a question on Wi-Fi. If you chose Anywhere (Beta), ask once more with Wi-Fi off.

## Check it works

19. On the Mac, `hayfind history` lists each search with the app that asked: `via claude-desktop` or `via osaurus`. Ask one question at a time: `hayfind mcp` answers one call at a time.

`hayfind mcp connect` adds the app's asker (`claude-desktop` or `osaurus`) to `log.owner_askers` in your profile, `~/.config/hayfind/profile.json`, so these searches count as yours ([docs/contracts.md](contracts.md) 4.1 has the key). If someone else uses the app, take its asker out of that list, and its searches are logged as `unknown`.

## Where links open

Every result says where its file is. It comes with the link for the device you name in your question, such as "give me the link for my Mac". If you name none, or both, you get both links.

- **The link for this Mac** opens the file in the app your Mac uses for it. Most files have one, in iCloud Drive or not.
- **The link for iPhone or iPad** opens the file in the Files app of an iPhone or iPad signed in to the same Apple Account. Only a file in iCloud Drive has one. For any other file, hayfind says so, and names the place.

What happens when you use them:

| Where you read the answer | The link for this Mac | The link for iPhone or iPad |
|---|---|---|
| Osaurus on the Mac | click it; if nothing opens, use the place beside it | does nothing |
| Claude Desktop | can show as plain text: use the place beside it | does nothing |
| Osaurus's iPhone app | does nothing | press and hold it, then choose Open: it opens in Files |
| Safari, Notes and Messages on the iPhone | does nothing | opens in Files |
| The Claude iPhone app | does nothing | does nothing: use the place beside it |
| Claude Code, on the Mac or from the iPhone | not given: Claude names the place | not given: Claude names the place |

A file has no link for this Mac when it's only in iCloud and not downloaded, when hayfind doesn't know its kind, or when it's a script or a program, which a click would start. A folder has none either. After you leave a folder out, no file has one until the next index run. When a path is too long for an iPhone link, you get the link to its folder and the file's name.

## Setting hayfind up from an app

A second server lets an app help you with hayfind's settings. It's separate from the search tools, and it isn't connected unless you do it:

```
hayfind mcp connect claude-desktop --setup
```

It prints a block for Claude Desktop's settings file; step 4 above says how to put it in.

You can then say things like "leave my tax folder out" or "do the big jobs overnight". Or ask what you could leave out: it suggests folders from the counts. The app reads your settings, prepares the change and shows you what it would do. Then you apply it yourself, in Terminal, with the line it gives you:

```
hayfind config apply ID
```

That shows the plan again, asks you, and changes nothing until you type yes. Without a terminal to ask in, it refuses. `hayfind config undo` shows how to take it back, and asks.

**What the app sees.** Your settings, this Mac's chip, memory and free disk, and how many files your folders hold. Documents, Desktop, Downloads and iCloud Drive are named. Every other folder is F1, F2 and so on, one inside those four is Documents/F2, and a file name is never sent. If you name a folder it hasn't been shown, it's told that hayfind counts that one in Terminal, before you say yes. To see exactly what it gets, run `hayfind config facts --level counts --show`. If you want it to see your folders' names, run `hayfind config set suggest.share=names --apply` in Terminal; an app can't switch that on.

**What it can change.** The folders, the three built-in apps, the schedule, the model, what search by meaning gets ready first, and whether files are found by name. For anything else it tells you the command to run.

**What this doesn't protect you from.** The question in Terminal stops an app that has only this server. A program that can run commands on your Mac as you, such as Claude Code, can also change hayfind's settings directly. `--apply` is the yes for most of hayfind's commands, so don't put a hayfind command with `--apply` on Claude Code's list of commands that run without asking.

## Traps

| What you see | Why | What to do |
|---|---|---|
| A search through Osaurus stops after about 110 seconds | hayfind ends a call itself after about 110 s, with a note to ask in fast mode. Osaurus would end a call that shows no progress for 45 s, but it asks for progress and `hayfind mcp` sends it every 10 seconds | Ask again in fast mode |
| The tools answer that the search server isn't running | Its job isn't loaded, and `hayfind mcp` never starts it | `hayfind setup --load server` |
| The tools stop working after you reinstall hayfind somewhere else | The app runs the full path `connect` wrote, which no longer leads to `hayfind` | Run step 4's two lines again and install the new extension, or step 7's line for Osaurus |
| Osaurus's answers have no link and never use `hayfind_link` | The agent was set up before 0.1.7 and still has two tools | Run step 7 again |
| Claude Desktop doesn't have a tool that came with an upgrade, such as `link` in 0.1.7 | It runs the new version by itself, but keeps the list of tools it read when it started | Quit Claude Desktop with Command-Q and open it again |
| A link to a file does nothing on the Mac | It's the link for an iPhone or iPad, or the app you read it in doesn't open `file:` links | Ask for the link for your Mac, or use the place beside it |
| Step 7 or 12 stops with Osaurus's words about an access key | Osaurus's Require Access Key for Local Admin Routes is on, so its own command needs the key too | Run that step's line with the key in `OSAURUS_API_KEY`, as [Osaurus's CLI docs](https://docs.osaurus.ai/cli) say |
| Results reach the model as placeholders, or wait for your review (on the iPhone as Needs You items) | The Privacy Filter, with a model in Ollama. Osaurus's own on-device models skip it | Step 13. With a model on your Mac, your results stay on the Mac without it |
| The agent runs a cloud model | An Osaurus agent without a model of its own takes the Orchestrator's, which can be a cloud model | `connect` always names the model. Don't clear it, and don't pick another one on the phone (step 17) |
| Slow, rambling or empty answers from a small model | With a model in Ollama, its context is too small for the tools (step 10). Or an Osaurus older than 1.0.19 lets the model think before every answer | Raise the context, or update Osaurus |
| Usage data or crash reports on, a cloud model chosen, or the Privacy Filter on, after the first launch | Osaurus's first-launch screens | Step 5, and step 13 for the filter |
| The phone can't reach the Mac | The Mac is asleep (a closed lid too), Osaurus isn't open on it, or the phone is away from home on Same Network | Steps 15 and 16, with Osaurus left open |
| The phone lost the agent after one was removed | Seen with the older pairing, when an agent was removed away from home | Remove agents only while the phone is on the same network as the Mac |
| Someone else's chats with your agent | A shared agent, a guest link or a Workspace all run on your Mac, with its tools | Never share the hayfind agent in any of these ways. A template made from it runs on the other person's Mac, but with "Include how to connect my MCP servers" on it carries your `hayfind` command's full path, so don't publish one |
| A cloud Orchestrator gets your results | An Orchestrator on a cloud model that hands work to the hayfind agent gets its answers, and sends them to its provider | `connect` creates the agent outside the Orchestrator's subagents; Osaurus applies that only when it creates the agent, not to a `hayfind` agent you already have. Don't add it under Settings, Agents, Delegation |
| Osaurus's iPhone page says there's no cloud relay | That page says the phone talks to the Mac directly; Osaurus's Devices docs say Anywhere (Beta) goes through Osaurus's servers, end-to-end encrypted | This page follows the Devices docs |
| A step looks different on the phone | The iPhone app is a beta, and TestFlight replaces its builds | Check the versions this page was tested on, at the top, against your build |
| Claude Desktop's own logs | Claude Desktop keeps MCP logs in `~/Library/Logs/Claude`. On 7.37095.0 they held neither the question nor the results, but another version can log more | Never paste them whole into an issue. [SUPPORT.md](../SUPPORT.md) says what a report needs |

## Whose problem is it

| What's wrong | Where to report it |
|---|---|
| `hayfind mcp` or `connect` fails, a tool answers wrongly, or a search through an app misses | hayfind, as [SUPPORT.md](../SUPPORT.md) says. Never paste the app's chat: it holds your results |
| Osaurus doesn't connect the server, a model of its own won't load, pairing fails, the iPhone app, the Privacy Filter, an agent setting | Osaurus: [its issues](https://github.com/osaurus-ai/osaurus/issues) or [Discord](https://discord.gg/osaurus) |
| A model in Ollama won't load, runs out of memory or calls no tools | Ollama: [its issues](https://github.com/ollama/ollama/issues) |
| Claude Desktop doesn't start the server, or Remote Control doesn't connect | Anthropic: [Claude's help center](https://support.claude.com), or for Claude Code [its issues](https://github.com/anthropics/claude-code/issues) |

## Taking it out again

Uninstalling hayfind as the [README](../README.md#uninstall) says leaves both apps' settings alone, so take them out first:

- **Claude Desktop:** remove the hayfind extension under Settings, Plugins, and delete the `hayfind.mcpb` file step 4 wrote. An entry you added to `claude_desktop_config.json` by hand, for the search tools or for the setup server: delete it there, then quit Claude Desktop and open it again.
- **Osaurus:** delete the agent (Settings, Agents, hayfind, the ⋯ menu, Delete Agent…) and the hayfind service under Settings, Tools & MCP, Services. The Ollama provider step 12 added and the model defaults step 7 or 12 set stay: change them in Settings if you don't want them any more. The model you fetched stays too: delete it under Settings, Local Models, or one in Ollama with `ollama rm`. A `hayfind-osaurus.yaml` file you made with an earlier version can go too.
