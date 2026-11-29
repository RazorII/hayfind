"""_mcp_docs_checks.py: the public documents name only `hayfind` commands and options the command line has, and only
tools `hayfind mcp` lists; test_s_mcp_docs (/usr/bin/python3) and test_v_mcp_docs (the venv) both run it.

The documents are every Markdown file at the tree's top, under docs/ and under claude-plugin/ (README.md,
PRIVACY.md, SUPPORT.md, SECURITY.md, CONTRIBUTING.md, docs/other-apps.md, docs/contracts.md, docs/benchmarks.md, the
plugin's README.md and SKILL.md, and any added later), and the issue forms (.github/ISSUE_TEMPLATE/*.yml); never
tests/. What it holds them to:
  * every `hayfind …` in their code (each line of a fenced block, each inline `span`, and each command of a line
    that chains several with && || or ;) names a command the command line has, then each subcommand it gives
    (`mcp connect osaurus`, `profile set-tier`), and only options of the parser it has reached (a pass-through
    command's are read from its own module's add_argument calls). The command may come after a `$` or `%`
    prompt, NAME=value settings or `uvx`, and be written as a path, quoted or not (`~/.local/bin/hayfind`,
    `"$HOME/.local/bin/hayfind"`). A command written without the subcommand it needs is a mention, not a problem
    (`hayfind mcp connect`), and so is the bare name. Quoted text, <placeholders>, [optional] brackets, comments and
    whatever follows a pipe or a redirect are left out first, so `hayfind doctor 2>&1 | sed -e …` checks doctor
    alone;
  * every `hayfind_<name>` anywhere in them (the names Osaurus gives the tools of the server called hayfind), and,
    in a sentence about MCP or `hayfind mcp`, every name in backticks (bold or not) that the word "tool" or
    "tools" introduces ("two tools, `search` and `read`", "tools: `search`", "the tools called `search`", "its
    tools are `search`", a list after "tools:") or follows ("a `read` tool", "the `search` and `read` tools"), is a
    tool `hayfind mcp` lists; hayfind's own name before "tools" (`hayfind mcp` tools) is the server's, not a tool's;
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

DOC_GLOBS = ("*.md", "docs/**/*.md", "claude-plugin/**/*.md")
FORMS = ".github/ISSUE_TEMPLATE"
# The commands cli.main hands to their own module's parser, and that module.
PASS_THROUGH = {"collect": "collect.py", "pages": "fetch.py", "report": "report.py", "embed": "embed.py",
                "replay": "replay.py"}
# What the documents name today that the command line doesn't have, as (file, problem).
KNOWN_GAPS = (
    ("docs/contracts.md", "`hayfind profile`: no subcommand edit"),
)
# A command line that runs hayfind: after a prompt, settings and uvx (with its options), the command by its name
# or by a path, the path quoted or not; group 1 is the rest of the line.
INVOCATION = re.compile(r"""^\s*(?:[$%]\s+)?(?:[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|[^\s"']*)\s+)*"""
                        r"""(?:uvx\s+(?:--?[A-Za-z][\w-]*(?:[ =][^\s-]\S*)?\s+)*)?"""
                        r"""(?:"[^"\n]*/hayfind"|'[^'\n]*/hayfind'"""
                        r"""|(?:~|\$HOME|\$\{HOME\}|\.\.?)?(?:/[^\s`"'/]*)*/hayfind|hayfind)(\s.*)?$""")
WORD = re.compile(r"[a-z][a-z0-9-]*\Z")
OPTION = re.compile(r"--?[A-Za-z][A-Za-z0-9-]*\Z")
TOOL_PREFIXED = re.compile(r"(?<![A-Za-z0-9_])hayfind_([A-Za-z0-9_]+)")
# A name in backticks, bold or italic or not; a run of them joined by commas, "and", "or" or a slash.
_NAME = r"[*_]{0,2}`[^`\n]+`[*_]{0,2}"
_SEP = r"(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+|\s*/\s*)"
_RUN = r"(%s(?:%s%s)*)" % (_NAME, _SEP, _NAME)
# "tools" and the run it introduces: "tools `a`", "tools, `a`", "tools: `a`", "tools called `a`", "tools are `a`".
TOOL_RUN = re.compile(r"\btools?\b(?:\s+(?:called|named|such\s+as|like|including|are|is))?(?:\s*[:,])?\s+" + _RUN,
                      re.I)
# The run before "tool" or "tools": "a `read` tool", "the `search` and `read` MCP tools".
RUN_TOOL = re.compile(_RUN + r"\s+(?:MCP\s+)?tools?\b", re.I)
# A list introduced by "tools …:" at the end of its line; each item's first name in backticks.
TOOL_LIST = re.compile(r"\btools?\b[^\n`]*:[ \t]*\n((?:[ \t]*(?:[-*+]|\d+[.)])[ \t]+[^\n]*(?:\n|\Z))+)", re.I)
LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+[*_]{0,2}`([^`\n]+)`", re.M)
SERVER_NAMES = ("hayfind", "hayfind mcp")      # the server itself, before "tools": not a tool's name
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n\s*\n")
FENCE = re.compile(r"^```([^\n]*)\n(.*?)^```", re.S | re.M)


def doc_files(root=ROOT):
    """[(relative name, path)] of the documents the tree holds (DOC_GLOBS, each name once, sorted), then the issue
    forms."""
    names = sorted(set(p.relative_to(root).as_posix() for g in DOC_GLOBS for p in root.glob(g) if p.is_file()))
    out = [(n, root / n) for n in names if not n.startswith("tests/")]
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


def commands(line):
    """The commands of one code line: the line cut at each && || and ; outside quotes."""
    out, cur, quote, i = [], [], None, 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif line.startswith("&&", i) or line.startswith("||", i) or c == ";":
            out.append("".join(cur))
            cur = []
            i += 1 if c == ";" else 2
            continue
        cur.append(c)
        i += 1
    out.append("".join(cur))
    return out


def invocation_problems(line, parser, pass_through=None):
    """Problems with one command, when it runs `hayfind`: no such command, subcommand or option."""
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
        for one in commands(bit):
            for p in invocation_problems(one, parser, pass_through):
                if p not in out:
                    out.append(p)
    return out


def tool_names(sentence):
    """[(position, name)] of the names the sentence gives as tools (module doc), in the order they come."""
    found = []
    for rx in (TOOL_RUN, RUN_TOOL):
        for m in rx.finditer(sentence):
            for n in re.finditer(r"`([^`\n]+)`", m.group(1)):
                found.append((m.start(1) + n.start(), n.group(1)))
    for m in TOOL_LIST.finditer(sentence):
        for n in LIST_ITEM.finditer(m.group(1)):
            found.append((m.start(1) + n.start(1), n.group(1)))
    return sorted(set(found))


def tool_problems(text, tools):
    """A tool named in the text that `hayfind mcp` doesn't list: as `hayfind_<name>` anywhere, or as a name the
    word "tool" or "tools" introduces or follows in a sentence about MCP (tool_names)."""
    out = []
    for m in TOOL_PREFIXED.finditer(text):
        if m.group(1) not in tools:
            p = "`hayfind_%s`: hayfind mcp has no tool %s" % (m.group(1), m.group(1))
            if p not in out:
                out.append(p)
    for sentence in SENTENCE.split(text):
        if "MCP" not in sentence and "hayfind mcp" not in sentence:
            continue
        for _, name in tool_names(sentence):
            if name in SERVER_NAMES:
                continue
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
              "An MCP server gives a model tools.\n\nThe tools `jq` and `sed` are other programs.")
        for text in ok:
            with self.subTest(text=text):
                self.assertEqual(tool_problems(text, self.tools), [])
        self.assertEqual(tool_problems("An MCP server gives a model tools. The tools `jq` and `sed` are other "
                                       "programs.", self.tools),
                         ["`jq` is named as a tool of hayfind mcp, which lists only search, read",
                          "`sed` is named as a tool of hayfind mcp, which lists only search, read"])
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

    def test_commands_in_other_blocks_and_after_other_words(self):
        for text in ("1. Run it:\n\n   ```\n   hayfind serch x\n   ```\n", "- a\n\n      ```sh\n      hayfind serch\n"
                     "      ```\n", "~~~\nhayfind serch x\n~~~\n", "~~~~sh\nhayfind serch x\n~~~~\n",
                     "`sudo hayfind serch`", "`sudo -u someone hayfind serch`", "`env A=1 hayfind serch`",
                     "`env -i hayfind serch`", "`exec hayfind serch`", "`time hayfind serch`", "`nohup hayfind serch`",
                     '`"$(command -v hayfind)" serch`', "`$(which hayfind) serch`", "`uv run hayfind serch`",
                     "`uv run --python 3.14 hayfind serch`", "`uv tool run hayfind serch`", "`(hayfind serch)`",
                     "`if hayfind serch; then :; fi`", "`for x in a; do hayfind serch; done`",
                     "`echo x | hayfind serch`", "`! hayfind serch`", "<code>hayfind serch</code>"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), ["`hayfind serch`: no such command"])
        self.assertEqual(self.cmd("```\nhayfind search x \\\n  --frob y\n```\n"), ["`hayfind search`: no option --frob"])
        self.assertEqual(self.cmd("```\nhayfind search x \\\n  -k 3 \\\n  --json\n```\n"), [])
        for text in ("`command -v hayfind`", "`$hayfind serch`", "```\nsome-tool --a \\\n  --b\n```\n",
                     "`hayfind profile set-tier <0-3|exact> [--embedder NAME]`", "~~~\n```\n~~~\n"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), [])

    def _docs_with(self, rel, old, new):
        """A temp copy of the tree's documents with `old` in `rel` changed to `new`, once; `old` must be there, so
        the test holds the wording the documents ship."""
        import shutil
        import tempfile
        d = Path(tempfile.mkdtemp(prefix="hf-md-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(d), True)
        for name, path in doc_files():
            (d / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(path), str(d / name))
        t = (d / rel).read_text(encoding="utf-8")
        self.assertEqual(t.count(old), 1, old)
        (d / rel).write_text(t.replace(old, new), encoding="utf-8")
        return d

    def test_the_documents_own_tool_sentences_are_held(self):
        forget = "`forget` is named as a tool of hayfind mcp, which lists only search, read"
        for rel, old, new in (
                ("README.md", "It has two tools, `search` and `read`,", "It has two tools, `search` and `forget`,"),
                ("README.md", "It has two tools, `search` and `read`,", "It has two tools, search and forget,"),
                ("README.md", "It has two tools, `search` and `read`,", "It has two tools (`search` and `forget`),"),
                ("docs/other-apps.md", "`hayfind mcp` has two tools, `search` and `read`,",
                 "`hayfind mcp` has two tools, `search` and `forget`,"),
                ("docs/other-apps.md", "`hayfind mcp` has two tools, `search` and `read`,",
                 "`hayfind mcp` has two tools: `search`, which finds, and `forget`, which forgets,")):
            with self.subTest(rel=rel, new=new):
                got = [p for p in all_problems(self._docs_with(rel, old, new)) if p not in KNOWN_GAPS]
                self.assertEqual(got, [(rel, forget)])

    def test_the_documents_blocks_in_a_list_are_read(self):
        d = self._docs_with("docs/other-apps.md", '"args": ["mcp", "--asker", "claude-desktop"]', '"args": ["mcp"]')
        self.assertEqual([p for p in all_problems(d) if p not in KNOWN_GAPS],
                         [("docs/other-apps.md", 'the mcpServers block\'s args aren\'t ["mcp", "--asker", '
                                                 '"claude-desktop"]')])
        d = self._docs_with("docs/other-apps.md", "   hayfind mcp connect osaurus --model ",
                            "   hayfind mcp connect osaurus --modle ")
        self.assertEqual([p for p in all_problems(d) if p not in KNOWN_GAPS],
                         [("docs/other-apps.md", "`hayfind mcp connect osaurus`: no option --modle")])

    def test_tool_names_in_a_paragraph_about_mcp(self):
        em, en = chr(0x2014), chr(0x2013)
        bad = {
            "`hayfind mcp` is the MCP server. It has two tools, `search` and `forget`, and no other.": ["forget"],
            "`hayfind mcp` has two tools (`search` and `forget`).": ["forget"],
            "`hayfind mcp` has two tools %s `search` and `forget`." % em: ["forget"],
            "`hayfind mcp` has two tools %s `search` and `forget`." % en: ["forget"],
            "`hayfind mcp` has two tools -- `search` and `forget`.": ["forget"],
            "The tools of `hayfind mcp` are `search` and `forget`.": ["forget"],
            "The tools of hayfind mcp are `history` and `read`.": ["history"],
            "`hayfind mcp` gives a model two tools: `search`, which finds, and `forget`, which forgets.": ["forget"],
            "Its two tools, `search` (a query) and `forget` (an id), over MCP.": ["forget"],
            "Over mcp, its tools: `forget`.": ["forget"],
            "`hayfind mcp` offers `search`, `read` and `forget`.": ["forget"],
            "`hayfind mcp` has two tools, search and forget.": ["forget"],
            "Over MCP it has three tools: search, read and forget, all read-only.": ["forget"],
            "`hayfind mcp` tools:\n- **forget**: forgets\n- __mark__: marks\n": ["forget", "mark"],
            "## The tools of hayfind mcp\n\n| Tool | What it does |\n|---|---|\n| `search` | finds |\n"
            "| **forget** | forgets |\n": ["forget"],
            "In Claude Desktop, hayfind has two tools: `search` and `forget`.": ["forget"],
            "Osaurus lists the tools `search` and `history`.": ["history"],
        }
        for text, names in bad.items():
            with self.subTest(text=text):
                self.assertEqual(tool_problems(text, self.tools),
                                 ["`%s` is named as a tool of hayfind mcp, which lists only search, read" % n
                                  for n in names])
        self.assertEqual(tool_problems("Over MCP, use hayfind\\_forget.", self.tools),
                         ["`hayfind_forget`: hayfind mcp has no tool forget"])
        for text in ("`hayfind mcp` has two tools, `search` and `read`, and nothing that changes or forgets anything.",
                     "With `hayfind mcp` connected, the hayfind row shows two tools, each marked read-only.",
                     "`hayfind mcp`, with 0.1.1: two read-only tools over `search` and `show`, no port.",
                     "`hayfind mcp` asks the search server for `search` and `show` only.",
                     "`hayfind mcp` has two tools, one to find and one to read.",
                     "Over MCP it has one tool, which reads.",
                     "Over MCP, `hayfind\\_search` and `hayfind\\_read`.",
                     "The intake tools work on a copy in `staging`.\n\nOver MCP it has two tools, `search` and `read`.",
                     "The shell's tools `jq` and `sed`.\n\n`hayfind mcp` has two tools, `search` and `read`.",
                     "| Tool | What |\n|---|---|\n| `jq` | another program |\n",
                     "## Tools\n\n| Tool | What |\n|---|---|\n| `jq` | another program |\n\nOver MCP, `search` and `read`.",
                     "```\nMCP tools: `forget`\n```\n"):
            with self.subTest(text=text):
                self.assertEqual(tool_problems(text, self.tools), [])

    def test_the_osaurus_block(self):
        good = "```yaml\n" + MCP.osaurus_document("/Users/example/.local/bin/hayfind", "Local/m:1b") + "```\n"
        want = 'the mcp_servers entry\'s args aren\'t ["mcp", "--asker", "osaurus"]'
        self.assertEqual(osaurus_block_problems(good), [])
        self.assertEqual(osaurus_block_problems(good.replace('"--asker", "osaurus"', '"--frob"')), [want])
        block = "   ```yaml\n   mcp_servers:\n     - name: hayfind\n       command: %s\n%s   ```\n"
        self.assertEqual(osaurus_block_problems(block % ("/x/hayfind", "       args: [mcp, --frob]\n")), [want])
        self.assertEqual(osaurus_block_problems(block % ("/x/hayfind", "       args:\n         - mcp\n         - "
                                                                       "--asker\n         - osaurus\n")), [])
        self.assertEqual(osaurus_block_problems(block % ("hayfind", "       args: [mcp, --asker, osaurus]\n")),
                         ["the mcp_servers entry's command isn't a full path"])
        self.assertEqual(osaurus_block_problems("```yaml\nmcp_servers:\n  - name: other\n    args: [x]\n```\n"), [])
        d = Path(self._docs_with("README.md", "## Tiers", "```yaml\nmcp_servers:\n  - name: hayfind\n    command: "
                                 "/x/hayfind\n    args: [mcp]\n```\n\n## Tiers"))
        self.assertEqual([p for p in all_problems(d) if p not in KNOWN_GAPS], [("README.md", want)])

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
