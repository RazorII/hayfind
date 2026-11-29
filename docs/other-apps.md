# Using hayfind from other apps

`hayfind mcp` lets apps on your Mac search hayfind: Claude Desktop, and Osaurus with a model that runs on the Mac, including from Osaurus's iPhone app. This page sets each one up and says what each one hands over. The steps are numbered through the whole page, so a report can name the step that went wrong.

Tested on a clean macOS account with hayfind 0.1.1, Claude Desktop X.Y.Z, Osaurus X.Y.Z, Ollama X.Y.Z and the Osaurus iPhone app's TestFlight build N, on macOS X.Y, on YYYY-MM-DD. These apps ship often, so a menu can have moved since: where a step links to an app's docs, those docs win where they differ.

## Pick a route

The index and every search stay on the Mac on every route. What differs is which model reads the results, and where they go from there.

| Route | Where you ask | Who reads the results | Where the results go |
|---|---|---|---|
| The terminal | the Mac | you | nowhere |
| Claude Code, with the plugin | the Mac, or the iPhone through Remote Control | Claude | to Anthropic, like the rest of the conversation |
| Claude Desktop's chat, with `hayfind mcp` | the Mac | Claude | to Anthropic, like the rest of the conversation |
| Osaurus with a model in Ollama, with `hayfind mcp` | the Mac, or the iPhone in Osaurus's app | that model, on the Mac | nowhere off the Mac; asked from the iPhone, to the phone too: directly on the same network, or through Osaurus's servers, end-to-end encrypted, with Anywhere (Beta) on |

Know what that hands over: an app connected to `hayfind mcp` can search and read everything hayfind indexes. Connect only apps you trust with all of it, keep an Osaurus agent that has these tools on a model that runs on the Mac, and don't share that agent with anyone.

`hayfind mcp` has two tools, `search` and `read`, and nothing that changes or forgets anything. The app starts it as you, and it asks hayfind's search server over the same unix socket the `hayfind` command uses, which only your account can reach, so it opens no network port. It also handles a few things models do: it strips the quotes, backticks and stray line breaks a model leaves around an id it copies, and it turns hayfind's errors into a sentence the model can act on.

## Before you start

1. Install and set up hayfind as the [README](../README.md#install) says, with the jobs loaded: `hayfind setup --root <folder> --venv --load all`. `hayfind mcp` never starts the search server itself: when its job isn't loaded, the tools answer with an error that names `hayfind setup --load server`. Without `--venv`, every search is exact.

## Claude

2. **Claude Code.** Install the plugin as the README's [Use it with Claude](../README.md#use-it-with-claude) says. It runs the `hayfind` command and needs no `hayfind mcp`.
3. **Claude Code from the iPhone.** In a Terminal on the Mac, run `claude remote-control`, press the space bar to show a QR code, and scan it with the Claude app; in a session that's already running, type `/remote-control` ([Claude Code's Remote Control docs](https://code.claude.com/docs/en/remote-control)). The plugin works in that session as it does at the Mac. Remote Control needs a Pro, Max, Ultra, Team or Enterprise plan (on Team and Enterprise an Owner switches it on first), and API keys aren't supported. The session stops answering while the Mac sleeps and picks up again when it wakes. The Claude app's own chats on the iPhone can't reach hayfind: hayfind listens on nothing but a socket on the Mac.
4. **Claude Desktop's chat.** Run `hayfind mcp connect claude-desktop`. It prints a block like this one, with the full path of your `hayfind` command:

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

   In Claude Desktop, open the Claude menu in the menu bar, then Settings…, Developer, Edit Config ([MCP's guide to local servers](https://modelcontextprotocol.io/docs/develop/connect-local-servers)). That makes `~/Library/Application Support/Claude/claude_desktop_config.json` if it isn't there and shows it in the Finder; open it in a text editor. Put the `hayfind` entry inside its `mcpServers`, beside any servers already there with a comma between them (in an empty file, the whole block is the file), save it, then quit Claude Desktop with Command-Q and open it again. To check: click the button at the bottom left of the message box ("Add files, connectors, and more"), then Connectors, Manage connectors, and hayfind should list `search` and `read`.

## Osaurus, with a model in Ollama

[Osaurus](https://osaurus.ai) is a Mac app that runs AI agents with the tools you give them. Here its agent runs a model from [Ollama](https://ollama.com) on the same Mac, and searches with `hayfind mcp`.

5. **Ollama.** Install it with `brew install --cask ollama-app`, or from [ollama.com/download](https://ollama.com/download) (macOS 14 or later). Open it and raise the context length (how much text the model takes in at once) in its settings to 64k ([Ollama's docs](https://docs.ollama.com/context-length)). Ollama's default depends on the memory the GPU can use: below 24 GiB it is 4k, too small for an agent with tools, and Osaurus can't raise it per request. Then fetch a model that can call tools: `ollama pull qwen3.5:4b` (3.3 to 4.0 GB).
6. **Osaurus.** Install it with `brew install --cask osaurus`, or from [osaurus.ai/download](https://osaurus.ai/download) (Apple silicon, macOS 15.5 or later; [Osaurus's install docs](https://docs.osaurus.ai/installation)). Homebrew also puts the `osaurus` command on your PATH, which step 8 needs; after the download, add it under Settings, Server, Command Line Tool, Install CLI. Read each screen of its first launch before you press anything: on earlier 1.0 builds, "Get started" switched on anonymous usage data and "Skip setup" picked a cloud model. Afterwards, make sure usage data is off under Settings, Privacy & Security, Data Collection ([Osaurus's telemetry docs](https://docs.osaurus.ai/telemetry)). Then check Settings, Models, Model Defaults: the core and compaction models read your chats too, so keep both on models that run on the Mac.
7. **Ollama in Osaurus.** In Osaurus, open Settings (Command-comma), then Providers, Add Provider and the Ollama preset (localhost, port 11434, base path /v1, no auth), and click Save ([Osaurus's provider docs](https://docs.osaurus.ai/remote-providers)).
8. **hayfind's settings.** Write them for this Mac to a file, read Osaurus's plan for it, then apply it ([Osaurus's configuration docs](https://docs.osaurus.ai/configuration)):

   ```
   hayfind mcp connect osaurus --model Ollama/qwen3.5:4b > hayfind-osaurus.yaml
   osaurus config plan hayfind-osaurus.yaml
   osaurus config apply hayfind-osaurus.yaml --yes
   ```

   `--model` names the model the way Osaurus does: the provider's name as step 7 saved it (`Ollama` in the example), a slash, and the model's name in Ollama. The file holds two entries, both named `hayfind`. One is the MCP server, run on the Mac itself with the full path of your `hayfind` command. The other is an agent with that model and the two hayfind tools, nothing else: no web search, knowledge, browser, computer use, AppleScript, sandbox or subagents. Osaurus creates it outside the Orchestrator's subagents (the Orchestrator is Osaurus's default agent, which can hand work to other agents). The file changes no other setting, adds no provider and switches on no relay, so the plan should show just those two entries. The plan lists the new command, which runs outside Osaurus's sandbox, as a high-risk change, and apply refuses such a change until you pass `--yes`, so read the plan before you apply: the command is hayfind's own. Running it again updates the same two entries. Apply it before you pair a phone.
9. **Check it.** In Settings, Tools & MCP, Services, the hayfind row should say it's connected, with two tools, each marked read-only, and Test Connections, in the ⋯ menu of the Services header, checks every service again ([Osaurus's MCP docs](https://docs.osaurus.ai/remote-mcp-providers)). Tools & MCP, All Tools lists them as `hayfind_search` and `hayfind_read`, and Settings, Agents, hayfind, Abilities, Tools should list exactly those two ([Osaurus's agent docs](https://docs.osaurus.ai/agents)). If hayfind isn't connected, quit Osaurus and open it again. Then ask the hayfind agent something only your files know: a card for `hayfind_search` shows in the chat while it runs.
10. **Thinking off.** In a chat with the hayfind agent, switch thinking (the model reasoning to itself before it answers) off for its model: a small model answers faster and more reliably without it, and hayfind's settings file can't switch it for you.
11. **The Privacy Filter**, only if you turned it on (it's off by default): switch it off for the Ollama provider alone, under Settings, Privacy & Security, Privacy Filter, Per-Provider ([Osaurus's Privacy Filter docs](https://docs.osaurus.ai/privacy-filter)). It treats Ollama as a cloud provider even on this Mac, so it holds back tool results with an email address, a phone number or a link for your review and hands the model placeholders. Keep it on for every other provider.

## From the iPhone

12. Join [Osaurus's iPhone beta](https://testflight.apple.com/join/yTF86bVb) in TestFlight (iOS 26 or later).
13. **Pair it** ([Osaurus's Devices docs](https://docs.osaurus.ai/devices)). On the Mac, open Settings, then Sharing, Devices, Add a Device and Show Code, and confirm with Touch ID or your password. Scan the code with the Osaurus app. Both screens then show six digits: choose Numbers Match only if they're the same. Same Network is the default, and the phone then reaches the Mac only on the same network. For use away from home, choose Anywhere (Beta) when the Mac asks, which carries the traffic through Osaurus's servers, end-to-end encrypted; every device needs the same setting. An older app without Add a Device pairs with the 6-digit code under Devices, Mobile, as the docs say.
14. **Keep the Mac awake.** On the Devices page, under iPhone, switch on Keep Mac Awake for iPhone. A closed MacBook lid still puts the Mac to sleep, and then the phone can't reach it. Leave Run Agents for My Other Devices on, as it is by default.
15. On the phone, pick the hayfind agent, listed under your Mac's name. Leave its model as it is: choosing a model on the phone changes the agent's default model, not just that chat.
16. Ask a question on Wi-Fi. If you chose Anywhere (Beta), ask once more with Wi-Fi off.

## Check it works

17. On the Mac, `hayfind history` lists each search with the app that asked: `via claude-desktop` or `via osaurus`. Ask one question at a time: `hayfind mcp` answers one call at a time.

These searches are logged as `unknown`, not as yours, unless you add the app's asker (`claude-desktop` or `osaurus`) to `log.owner_askers` in your profile, `~/.config/hayfind/profile.json` (for example `["cli", "claude-desktop"]`; [docs/contracts.md](contracts.md) 4.1 has the key).

## Traps

| What you see | Why | What to do |
|---|---|---|
| A search through Osaurus stops after 45 seconds | Osaurus ends a tool call that shows no progress for 45 s. `hayfind mcp` reports progress only when the app asks for it, and ends a call itself after about 110 s with a note to ask in fast mode | Ask again. If it keeps happening, raise Tool Call Timeout to 120 s in the hayfind service's settings |
| The tools answer that the search server isn't running | Its job isn't loaded, and `hayfind mcp` never starts it | `hayfind setup --load server` |
| The tools stop working after you reinstall hayfind somewhere else | The app runs the full path `connect` printed, which no longer leads to `hayfind` | Run `hayfind mcp connect` again, then replace the Claude Desktop entry (step 4) or apply the Osaurus file again (step 8) |
| Results reach the model as placeholders, or wait for your review (on the iPhone as Needs You items) | The Privacy Filter | Step 11. With a model on your Mac, your results stay on the Mac without it. Osaurus's own on-device models skip it |
| The agent runs a cloud model | An Osaurus agent without a model of its own takes the Orchestrator's, which can be a cloud model | `connect` always names the model. Don't clear it, and don't pick another one on the phone (step 15) |
| Slow, rambling or empty answers from a small model | Thinking is on, or Ollama's context is too small for the tools | Steps 5 and 10 |
| Usage data on, or a cloud model chosen, after the first launch | Osaurus's first-launch screens | Step 6 |
| The phone can't reach the Mac | The Mac is asleep (a closed lid too), Osaurus isn't open on it, or the phone is away from home on Same Network | Steps 13 and 14, with Osaurus left open |
| The phone lost the agent after one was removed | Seen with the older pairing, when an agent was removed away from home | Remove agents only while the phone is on the same network as the Mac |
| Someone else's chats with your agent | A shared agent, a guest link or a Workspace all run on your Mac, with its tools | Never share the hayfind agent in any of these ways. A template made from it runs on the other person's Mac, but with "Include how to connect my MCP servers" on it carries your `hayfind` command's full path, so don't publish one |
| A cloud Orchestrator gets your results | An Orchestrator on a cloud model that hands work to the hayfind agent gets its answers, and sends them to its provider | `connect` creates the agent outside the Orchestrator's subagents; Osaurus applies that only when it creates the agent, not to a `hayfind` agent you already have. Don't add it under Settings, Agents, Delegation |
| Osaurus's iPhone page says there's no cloud relay | That page says the phone talks to the Mac directly; Osaurus's Devices docs say Anywhere (Beta) goes through Osaurus's servers, end-to-end encrypted | This page follows the Devices docs |
| A step looks different on the phone | The iPhone app is a beta, and TestFlight replaces its builds | Check the versions this page was tested on, at the top, against your build |
| Claude Desktop's own logs | Claude Desktop keeps MCP logs in `~/Library/Logs/Claude`, and they can hold what passed between Claude and hayfind | Never paste them whole into an issue. [SUPPORT.md](../SUPPORT.md) says what a report needs |

## Whose problem is it

| What's wrong | Where to report it |
|---|---|
| `hayfind mcp` or `connect` fails, a tool answers wrongly, or a search through an app misses | hayfind, as [SUPPORT.md](../SUPPORT.md) says. Never paste the app's chat: it holds your results |
| Osaurus doesn't connect the server, pairing fails, the iPhone app, the Privacy Filter, an agent setting | Osaurus: [its issues](https://github.com/osaurus-ai/osaurus/issues) or [Discord](https://discord.gg/osaurus) |
| A model in Ollama won't load, runs out of memory or calls no tools | Ollama: [its issues](https://github.com/ollama/ollama/issues) |
| Claude Desktop doesn't start the server, or Remote Control doesn't connect | Anthropic: [Claude's help center](https://support.claude.com), or for Claude Code [its issues](https://github.com/anthropics/claude-code/issues) |

## Taking it out again

Uninstalling hayfind as the [README](../README.md#uninstall) says leaves both apps' settings alone, so take them out first:

- **Claude Desktop:** delete the `hayfind` entry from `claude_desktop_config.json`, then quit Claude Desktop and open it again.
- **Osaurus:** delete the agent (Settings, Agents, hayfind, the ⋯ menu, Delete Agent…) and the hayfind service under Settings, Tools & MCP, Services, and delete the `hayfind-osaurus.yaml` file step 8 wrote.
