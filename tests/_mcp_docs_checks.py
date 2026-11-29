"""_mcp_docs_checks.py: the public documents name only `hayfind` commands and options the command line has, and only
tools `hayfind mcp` lists; test_s_mcp_docs (/usr/bin/python3) and test_v_mcp_docs (the venv) both run it.

The documents are README.md, PRIVACY.md, SUPPORT.md, docs/other-apps.md, docs/contracts.md and the issue forms
(.github/ISSUE_TEMPLATE/*.yml), whichever of them the tree holds. What it holds them to:
  * every `hayfind …` in their code (each line of a fenced block, each inline `span`) names a command the command
    line has, then each subcommand it gives (`mcp connect osaurus`, `profile set-tier`), and only options of the
    parser it has reached (a pass-through command's are read from its own module's add_argument calls). A
    command written without the subcommand it needs is a mention, not a problem (`hayfind mcp connect`), and so is
    the bare name. Quoted text, <placeholders>, [optional] brackets, comments and whatever follows a pipe or a
    redirect are left out first, so `hayfind doctor 2>&1 | sed -e …` checks doctor alone;
  * every `hayfind_<name>` in their code (the names Osaurus gives the tools of the server called hayfind) and
    every name in backticks right after the word "tool" or "tools" in a sentence about MCP or `hayfind mcp`
    ("two tools, `search` and `read`") is a tool `hayfind mcp` lists;
  * a JSON block holding an mcpServers entry for hayfind starts it as `hayfind mcp connect claude-desktop` prints it.
Each rule is a function that returns problems, tested on planted texts as well as the real documents.
KNOWN_GAPS lists what the documents say today that the command line doesn't have, exactly: a gap that is fixed
fails the check until its line goes, as a new one fails it until someone decides.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
from pathlib import Path

from _harness import PKG, ROOT, WORK_TREE  # noqa: E402

from hayfind import cli                    # noqa: E402
from hayfind import cmd_mcp as MCP         # noqa: E402

DOCS = ("README.md", "PRIVACY.md", "SUPPORT.md", "docs/other-apps.md", "docs/contracts.md")
FORMS = ".github/ISSUE_TEMPLATE"
# The commands cli.main hands to their own module's parser, and that module.
PASS_THROUGH = {"collect": "collect.py", "pages": "fetch.py", "report": "report.py", "embed": "embed.py",
                "replay": "replay.py"}
# What the documents name today that the command line doesn't have, as (file, problem).
KNOWN_GAPS = (
    ("docs/contracts.md", "`hayfind profile`: no subcommand edit"),
)
INVOCATION = re.compile(r"^\s*(?:\$\s+)?(?:~/\.local/bin/|/[^\s`]*/)?hayfind(\s.*)?$")
WORD = re.compile(r"[a-z][a-z0-9-]*\Z")
OPTION = re.compile(r"--?[A-Za-z][A-Za-z0-9-]*\Z")
TOOL_PREFIXED = re.compile(r"(?<![A-Za-z0-9_])hayfind_([A-Za-z0-9_]+)")
TOOL_RUN = re.compile(r"\btools?\b,?\s+((?:`[^`\n]+`(?:\s*,\s*(?:and\s+|or\s+)?|\s+(?:and|or)\s+)?)+)", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n\s*\n")
FENCE = re.compile(r"^```([^\n]*)\n(.*?)^```", re.S | re.M)


def doc_files(root=ROOT):
    """[(relative name, path)] of the documents the tree holds, in DOCS order, then the issue forms."""
    out = [(n, root / n) for n in DOCS if (root / n).is_file()]
    forms = root / FORMS
    if forms.is_dir():
        out += [("%s/%s" % (FORMS, p.name), p) for p in sorted(forms.glob("*.yml"))]
    return out


def code_bits(text):
    """The text's code: every line of a fenced block and every inline `span` outside one."""
    out = []
    for _, block in FENCE.findall(text):
        out += block.splitlines()
    prose = FENCE.sub(" ", text)
    return out + re.findall(r"`([^`\n]+)`", prose)


def _subparsers(parser):
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            return a
    return None


def _option(parser, opt):
    """The parser's action for option string `opt`, else None."""
    for a in parser._actions:
        if opt in a.option_strings:
            return a
    return None


def module_options(path):
    """Every option string a module's add_argument calls name (a pass-through command's own parser)."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    out = set(("-h", "--help"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"):
            for a in node.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith("-"):
                    out.add(a.value)
    return out


def _tokens(rest):
    """The words of a command line after `hayfind`, with what isn't hayfind's left out (module doc)."""
    s = re.sub(r"\s#.*$", "", rest)
    s = re.sub(r'"[^"]*"|\'[^\']*\'', " ARG ", s)
    s = re.sub(r"<[^<>]*>", " ARG ", s)
    s = re.sub(r"\[([^\[\]]*)\]", lambda m: " " + m.group(1).replace("|", " ") + " ", s)
    s = re.split(r"\|\||&&|[|;<>]", s)[0]
    return s.split()


def invocation_problems(line, parser, pass_through=None):
    """Problems with one code line, when it runs `hayfind`: no such command, subcommand or option."""
    m = INVOCATION.match(line)
    if not m:
        return []
    toks = _tokens(m.group(1) or "")
    sub = _subparsers(parser)
    problems = []
    while toks and toks[0].startswith("-"):                  # the top level's own options (--version)
        opt = toks.pop(0).split("=", 1)[0]
        if OPTION.match(opt) and _option(parser, opt) is None:
            problems.append("`hayfind`: no option %s" % opt)
    if not toks or not WORD.match(toks[0]):
        return problems                                       # the bare name, or prose (`hayfind X.Y.Z or newer`)
    cmd, rest = toks[0], toks[1:]
    if cmd in (pass_through or {}):
        known = pass_through[cmd]
        for t in rest:
            opt = t.split("=", 1)[0]
            if t.startswith("-") and OPTION.match(opt) and opt not in known:
                problems.append("`hayfind %s`: no option %s" % (cmd, opt))
        return problems
    if cmd not in sub.choices:
        return problems + ["`hayfind %s`: no such command" % cmd]
    p, path, skip = sub.choices[cmd], [cmd], False
    for t in rest:
        if skip:                                              # an option's value
            skip = False
            continue
        if t.startswith("-"):
            opt = t.split("=", 1)[0]
            if not OPTION.match(opt):
                continue
            act = _option(p, opt)
            if act is None:
                problems.append("`hayfind %s`: no option %s" % (" ".join(path), opt))
            elif act.nargs != 0 and "=" not in t:
                skip = True
            continue
        sp = _subparsers(p)
        if sp is None or not WORD.match(t):
            continue                                          # a positional argument, a placeholder, `…`
        if t not in sp.choices:
            problems.append("`hayfind %s`: no subcommand %s" % (" ".join(path), t))
            break
        p = sp.choices[t]
        path.append(t)
    return problems


def command_problems(text, parser, pass_through=None):
    """Every problem invocation_problems finds in the text's code, each once, in order."""
    out = []
    for bit in code_bits(text):
        for p in invocation_problems(bit, parser, pass_through):
            if p not in out:
                out.append(p)
    return out


def tool_problems(text, tools):
    """A tool named in the text that `hayfind mcp` doesn't list: as `hayfind_<name>` in its code, or in backticks
    right after "tool" or "tools" in a sentence about MCP."""
    out = []
    for bit in code_bits(text):
        for m in TOOL_PREFIXED.finditer(bit):
            if m.group(1) not in tools:
                p = "`hayfind_%s`: hayfind mcp has no tool %s" % (m.group(1), m.group(1))
                if p not in out:
                    out.append(p)
    for sentence in SENTENCE.split(text):
        if "MCP" not in sentence and "hayfind mcp" not in sentence:
            continue
        for m in TOOL_RUN.finditer(sentence):
            for name in re.findall(r"`([^`\n]+)`", m.group(1)):
                bare = name[len("hayfind_"):] if name.startswith("hayfind_") else name
                if bare not in tools:
                    p = "`%s` is named as a tool of hayfind mcp, which lists only %s" % (name, ", ".join(tools))
                    if p not in out:
                        out.append(p)
    return out


def connect_block_problems(text):
    """A JSON block that holds an mcpServers entry for hayfind must start it as connect prints it."""
    want = json.loads(MCP.claude_desktop_block("/x/hayfind"))["mcpServers"]["hayfind"]["args"]
    out = []
    for lang, block in FENCE.findall(text):
        if "mcpServers" not in block:
            continue
        try:
            d = json.loads(block)
        except ValueError:
            out.append("a block with mcpServers that isn't JSON")
            continue
        entry = (d.get("mcpServers") or {}).get("hayfind") if isinstance(d, dict) else None
        if entry is None:
            continue
        if entry.get("args") != want:
            out.append("the mcpServers block's args aren't %s" % json.dumps(want))
        if not (isinstance(entry.get("command"), str) and entry["command"].startswith("/")):
            out.append("the mcpServers block's command isn't a full path")
    return out


def pass_through_options():
    return {cmd: module_options(PKG / f) for cmd, f in PASS_THROUGH.items()}


def all_problems(root=ROOT):
    """[(file, problem)] over the tree's documents."""
    parser = cli.parser({})
    pt = pass_through_options()
    tools = list(MCP.TOOL_NAMES)
    out = []
    for name, path in doc_files(root):
        text = path.read_text(encoding="utf-8")
        for p in command_problems(text, parser, pt) + tool_problems(text, tools) + connect_block_problems(text):
            out.append((name, p))
    return out


class DocsChecks(object):
    def setUp(self):
        if not WORK_TREE:
            self.skipTest("a deploy carries no documents")
        self.parser = cli.parser({})
        self.pt = pass_through_options()
        self.tools = list(MCP.TOOL_NAMES)

    def cmd(self, text):
        return command_problems(text, self.parser, self.pt)

    # --- the real documents

    def test_the_documents_name_only_what_the_command_line_and_the_tools_have(self):
        names = [n for n, _ in doc_files()]
        for n in ("README.md", "PRIVACY.md", "SUPPORT.md", "docs/contracts.md"):
            self.assertIn(n, names)
        self.assertTrue(any(n.startswith(FORMS + "/") for n in names))
        self.assertEqual(all_problems(), list(KNOWN_GAPS))

    def test_the_documents_are_read_for_commands(self):
        n = sum(len([b for b in code_bits(p.read_text(encoding="utf-8")) if INVOCATION.match(b)])
                for _, p in doc_files())
        self.assertGreater(n, 30)                              # the documents give dozens of commands

    def test_pass_through_commands_have_their_modules_options(self):
        self.assertTrue({"--source", "--allow-deletes", "--all"} <= self.pt["collect"])
        self.assertTrue({"--json", "--min-found"} <= self.pt["report"])
        for cmd in PASS_THROUGH:
            self.assertIn(cmd, _subparsers(self.parser).choices)

    # --- the rules, on planted texts

    def test_commands_subcommands_and_options(self):
        self.assertEqual(self.cmd("run `hayfind search \"x --nope\" --json -k 3` then `hayfind report --json`"), [])
        self.assertEqual(self.cmd("`hayfind serch x` and `hayfind history --since 2026-01-01`"),
                         ["`hayfind serch`: no such command", "`hayfind history`: no option --since"])
        self.assertEqual(self.cmd("text\n\n```\n$ hayfind show x --chunkk 2\n~/.local/bin/hayfind gc\n```\n"),
                         ["`hayfind show`: no option --chunkk"])
        self.assertEqual(self.cmd("`hayfind profile set-tier <0-3|exact> [--embedder NAME] [--dry-run]`"), [])
        self.assertEqual(self.cmd("`hayfind profile rename x`"), ["`hayfind profile`: no subcommand rename"])
        self.assertEqual(self.cmd("`hayfind doctor 2>&1 | sed -e \"s|$HOME|~|g\" -e 's|a|b|g'`"), [])
        self.assertEqual(self.cmd("`hayfind collect --source <it> --allow-deletes --wipe`"),
                         ["`hayfind collect`: no option --wipe"])
        self.assertEqual(self.cmd("`hayfind --version`, `hayfind --frob`"), ["`hayfind`: no option --frob"])
        self.assertEqual(self.cmd("`hayfind`, `hayfind X.Y.Z or newer`, `hayfind: refused`, `hayfind.readers`"), [])
        self.assertEqual(self.cmd("`hayfind setup --load all --root ~/a folder`, `/opt/x/bin/hayfind status --json`"),
                         [])

    def test_the_mcp_commands(self):
        ok = ("`hayfind mcp`", "`hayfind mcp --asker claude-desktop`", "`hayfind mcp --no-log`",
              "`hayfind mcp connect claude-desktop`", "`hayfind mcp connect osaurus --model <id>`",
              "Run `hayfind mcp connect` again", "`hayfind mcp connect …`",
              "```\nhayfind mcp connect osaurus --model Some/model:4b > hayfind-osaurus.yaml\n```\n")
        for text in ok:
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), [])
        self.assertEqual(self.cmd("`hayfind mcp connect cursor`"), ["`hayfind mcp connect`: no subcommand cursor"])
        self.assertEqual(self.cmd("`hayfind mcp connect osaurus --modle x`"),
                         ["`hayfind mcp connect osaurus`: no option --modle"])
        self.assertEqual(self.cmd("`hayfind mcp connect claude-desktop --model x`"),
                         ["`hayfind mcp connect claude-desktop`: no option --model"])
        self.assertEqual(self.cmd("`hayfind mcp connect claude-desktop --asker x`"),
                         ["`hayfind mcp connect claude-desktop`: no option --asker"])
        self.assertEqual(self.cmd("`hayfind mcp --port 8080`"), ["`hayfind mcp`: no option --port"])

    def test_tool_names(self):
        ok = ("`hayfind mcp` has two tools, `search` and `read`, and nothing that changes anything.",
              "It offers only `search` and `show`, as its tools `search` and `read`, over MCP.",
              "MCP lists them as `hayfind_search` and `hayfind_read`; a card for `hayfind_search` shows.",
              "```\nenabled: [hayfind_search, hayfind_read]\n```\n",
              "The intake tools work on a copy in `staging`.",
              "An MCP server gives a model tools. The tools `jq` and `sed` are other programs.")
        for text in ok:
            with self.subTest(text=text):
                self.assertEqual(tool_problems(text, self.tools), [])
        self.assertEqual(tool_problems("`hayfind mcp` has two tools, `search` and `forget`.", self.tools),
                         ["`forget` is named as a tool of hayfind mcp, which lists only search, read"])
        self.assertEqual(tool_problems("Over MCP its tools `search`, `read` or `history` answer.", self.tools),
                         ["`history` is named as a tool of hayfind mcp, which lists only search, read"])
        self.assertEqual(tool_problems("All Tools lists `hayfind_write`.", self.tools),
                         ["`hayfind_write`: hayfind mcp has no tool write"])
        self.assertEqual(tool_problems("MCP tool `hayfind_mark` is never offered.", self.tools),
                         ["`hayfind_mark`: hayfind mcp has no tool mark",
                          "`hayfind_mark` is named as a tool of hayfind mcp, which lists only search, read"])

    def test_tool_names_in_other_phrasings(self):
        bad = {
            "`hayfind mcp` has two tools: `search` and `forget`.": ["forget"],
            "Over MCP, `hayfind mcp` has a `forget` tool.": ["forget"],
            "The `history` and `mark` tools of hayfind mcp are not offered.": ["history", "mark"],
            "It lists exactly two tools, **`search`** and **`forget`**, over MCP.": ["forget"],
            "Over MCP it has the tools called `search` and `forget`.": ["forget"],
            "`hayfind mcp` has these tools:\n- `search`: finds things\n- **`forget`**: forgets them\n": ["forget"],
            "Its MCP tools are `search`, `read` and `shutdown`.": ["shutdown"],
            "Use the `history` MCP tool.": ["history"],
        }
        for text, names in bad.items():
            with self.subTest(text=text):
                self.assertEqual(tool_problems(text, self.tools),
                                 ["`%s` is named as a tool of hayfind mcp, which lists only search, read" % n
                                  for n in names])
        for text in ("MCP tool hayfind_forget, unquoted.", "In Osaurus the tool is hayfind_history."):
            with self.subTest(text=text):
                self.assertEqual(len(tool_problems(text, self.tools)), 1)
                self.assertIn("hayfind mcp has no tool", tool_problems(text, self.tools)[0])
        for text in ("The `hayfind mcp` tools are search and read.", "Over MCP the `hayfind` tools answer.",
                     "Over MCP, two read-only tools over `search` and `show`.",
                     "It offers only `search` and `show`, as its tools `search` and `read`, over MCP.",
                     "MCP tools:\n- `search`: finds\n- `read`: reads\n\nThe `jq` tool is another program.",
                     "Tools & MCP, All Tools lists them as `hayfind_search` and `hayfind_read`."):
            with self.subTest(text=text):
                self.assertEqual(tool_problems(text, self.tools), [])

    def test_commands_after_a_prompt_uvx_a_quoted_path_or_another_command(self):
        for text in ("```\n% hayfind serch x\n```\n", "`uvx hayfind serch`", "`uvx --python 3.14 hayfind serch`",
                     '`"$HOME/.local/bin/hayfind" serch x`', "`'/opt/a folder/hayfind' serch`",
                     "`cd /tmp && hayfind serch x`", "```\nhayfind status; hayfind serch x\n```\n",
                     "`HAYFIND_PROFILE=/tmp/p.json hayfind serch x`", "`$HOME/.local/bin/hayfind serch`",
                     "`./hayfind serch`"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), ["`hayfind serch`: no such command"])
        for text in ("`uv tool install hayfind`", "`which hayfind`", "`hayfind-run server`",
                     "`echo 'a; hayfind serch'`", "`hayfind doctor 2>&1 | sed -e 's;a;b;'`"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), [])

    def test_every_public_document_is_read(self):
        names = [n for n, _ in doc_files()]
        for n in ("README.md", "PRIVACY.md", "SUPPORT.md", "SECURITY.md", "CONTRIBUTING.md", "docs/other-apps.md",
                  "docs/contracts.md", "docs/benchmarks.md", "claude-plugin/README.md",
                  "claude-plugin/skills/hayfind/SKILL.md"):
            self.assertIn(n, names)
        import shutil
        import tempfile
        d = Path(tempfile.mkdtemp(prefix="hf-md-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(d), True)
        for rel in ("CONTRIBUTING.md", "docs/benchmarks.md", "claude-plugin/skills/other/SKILL.md",
                    "docs/guides/deeper.md"):
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text("Run `hayfind serch x`.\n", encoding="utf-8")
        (d / "tests").mkdir()
        (d / "tests" / "fixture.md").write_text("`hayfind serch x`\n", encoding="utf-8")
        self.assertEqual(sorted(n for n, _ in all_problems(d)),
                         ["CONTRIBUTING.md", "claude-plugin/skills/other/SKILL.md", "docs/benchmarks.md",
                          "docs/guides/deeper.md"])

    def test_the_mcp_servers_block(self):
        good = "```json\n" + MCP.claude_desktop_block("/Users/example/.local/bin/hayfind") + "```\n"
        self.assertEqual(connect_block_problems(good), [])
        self.assertEqual(connect_block_problems(good.replace('"--asker", ', "")),
                         ['the mcpServers block\'s args aren\'t ["mcp", "--asker", "claude-desktop"]'])
        self.assertEqual(connect_block_problems(good.replace("/Users/example/.local/bin/hayfind", "hayfind")),
                         ["the mcpServers block's command isn't a full path"])
        self.assertEqual(connect_block_problems("```json\n{\"mcpServers\": {\"other\": {}}}\n```\n"), [])
        self.assertEqual(connect_block_problems("```json\n{\"mcpServers\": oops}\n```\n"),
                         ["a block with mcpServers that isn't JSON"])

    def test_a_gap_that_is_fixed_or_a_new_one_fails(self):
        import shutil
        import tempfile
        d = Path(tempfile.mkdtemp(prefix="hf-md-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(d), True)
        (d / "docs").mkdir()
        (d / "README.md").write_text("Run `hayfind search x`.\n", encoding="utf-8")
        (d / "docs" / "contracts.md").write_text("`hayfind profile edit` checks it.\n", encoding="utf-8")
        self.assertEqual(all_problems(d), list(KNOWN_GAPS))
        (d / "docs" / "contracts.md").write_text("The profile is checked.\n", encoding="utf-8")
        self.assertNotEqual(all_problems(d), list(KNOWN_GAPS))
        (d / "docs" / "other-apps.md").write_text("Then `hayfind mcp serve`.\n", encoding="utf-8")
        self.assertEqual(all_problems(d), [("docs/other-apps.md", "`hayfind mcp`: no subcommand serve")])
