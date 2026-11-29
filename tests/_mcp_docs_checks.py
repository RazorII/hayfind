"""_mcp_docs_checks.py: the public documents name only `hayfind` commands and options the command line has, and only
tools `hayfind mcp` lists; test_s_mcp_docs (/usr/bin/python3) and test_v_mcp_docs (the venv) both run it.

The documents are every Markdown file at the tree's top, under docs/ and under claude-plugin/ (README.md,
PRIVACY.md, SUPPORT.md, SECURITY.md, CONTRIBUTING.md, docs/other-apps.md, docs/contracts.md, docs/benchmarks.md, the
plugin's README.md and SKILL.md, and any added later), and the issue forms (.github/ISSUE_TEMPLATE/*.yml); never
tests/. A blockquote's marks come off first (not in the forms, which are YAML). Their code is every line of a fenced
block (``` or ~~~, at any indent, as a block in a list item is), of an indented block (four columns past the margin,
or past a list item's text; not in the forms) and of a <pre> element, a line that ends in a backslash joined to the
next, as a shell reads it; and every inline `span` (it may go on past a line break), <code> and <kbd> outside them.
What it holds them to:
  * every `hayfind …` in their code names a command the command line has, then each subcommand it gives (`mcp
    connect osaurus`, `profile set-tier`), and only options of the parser it has reached (a pass-through command's
    are read from its own module's add_argument calls). Every command of a line is read: the line is cut at && ||
    ; & and pipes, and what a $(…) or `…` substitution, a shell's -c ('bash -c "…"') or a quoted ssh command runs
    is read as a line of its own. The command may come after a prompt (`$`, `%`, a zsh or bash prompt with the user,
    the Mac and the folder, or one of the marks other shells' themes use), NAME=value settings, a subshell's or a
    group's bracket, `!`, a shell keyword (if, then, do, else, elif, while, until), exec or command, a program that
    runs the one after it (sudo, doas, env, nohup, time, nice, caffeinate, watch, xargs, timeout, stdbuf, arch,
    unbuffer, uvx, `uv run`, `uv tool run`, `pipx run`), by its name or a path, with its options, or ssh and its
    Mac, or script and its file; and hayfind may be written as a path, quoted or not, whole or in parts
    (`~/.local/bin/hayfind`, `"$HOME"/.local/bin/hayfind`), or as `"$(command -v hayfind)"`. A command written
    without the subcommand it needs is a mention, not a problem (`hayfind mcp connect`), and so is the bare name.
    Quoted text, <placeholders>, [optional] brackets, comments and whatever follows a redirect are left out first,
    so `hayfind doctor 2>&1 | sed -e …` checks doctor alone;
  * every `hayfind_<name>` anywhere in them (the names Osaurus gives the tools of the server called hayfind), and
    every `mcp__hayfind__<name>` (Claude Code's), their underscores escaped or not, is a tool `hayfind mcp` lists;
    and so is every other name the prose about MCP gives as a tool. The prose (code and YAML front matter left out)
    is read in blocks: headings (# or underlined), paragraphs, lists (an item with its indented and lazy lines, and
    its nested items; blank lines between items don't end a list) and tables (each cell on its own). A block is
    about MCP when it, a heading it comes under, or the paragraph that introduces it names MCP (in any case), the
    Model Context Protocol, `hayfind mcp`, a hayfind_ name or an app `hayfind mcp connect` knows (Claude Desktop,
    Osaurus). A paragraph introduces the block right after it when it ends in a colon or is all bold, and a list or
    a table also when it is a label of six words at most or its last sentence ends in a tool word ("tool", "tools",
    "toolset") or in below, following, follow or here. A name is a word in backticks, bold, italics, quotes, <code>
    or a link's text (`search`, **search**, *search*, "search", [`search`](#…)), one trailing "()" and a
    client's "hayfind/", "hayfind:" or "hayfind." taken off; a tool word or a word that shapes a sentence (a count,
    an article, and, over …) in bold or italics stays a word. In a block about MCP, each sentence (each cell,
    item and heading is read as one; a full stop after e.g., i.e., cf. or vs. ends none) gives as tools:
      - the run a tool word introduces: up to six words (`hayfind mcp` among them) and colons, commas, brackets or
        dashes, then the first name ("two tools, `search`", "tools here: `search`", "the tools `hayfind mcp` offers
        are `search`", "the tool list over MCP: `search`"), unless the word right before it says the name is
        something else (over, for, from, through, via, by, with, of, in, to, runs, calls, uses, names, asks,
        prints …: "two tools over `search` and `show`");
      - a run followed, after at most four words such as as, is, are, a, the, its, only, not or MCP and at most one
        colon or dash, by a tool word, or with a tool word in a bracketed gloss ("a `read` tool", "`search` and
        `read` are its tools", "`forget` (a tool)", "`forget` is not a tool": a name given as no tool is still
        named as one);
      - the run `hayfind mcp` (or the MCP server) has, offers, gives, lists, exposes, provides, supports,
        includes, ships, comes with, brings, adds, defines, registers, carries, contains, serves, publishes,
        advertises, declares or exports, after at most four more words;
      - when the sentence before it in the same paragraph, item or cell has a tool word, the run right after they,
        these, those, both or namely (and are, and a colon or dash): "two tools. They are `search` and `read`.";
      - without marks, the words a tool word and a colon or dash introduce, up to three words between, each
        followed by a comma, "and", "or" or the end ("MCP tools: search, read, forget"), and exactly as many words
        as a count before "tools" says (one to six), the last after "and" or "or", ending the clause ("two tools,
        search and read.").
    A run is names joined by commas, "and", "or", "plus", a slash or "&", each name followed or not by a gloss in
    brackets, or by up to eight words before the next separator ("`search`, which finds, and `read`", "`search` to
    find and `read` to read"). In a block about MCP a tool word leads (the paragraph that introduces it has a tool
    word in its last sentence, or the heading it comes under has one), so does the first name of each list item (a
    bare word too, when a colon or a dash follows it) and of each table row; under such a heading, so does the first
    name of each heading under it and the run each sentence of a paragraph starts with; in any list about MCP, so
    does the first name of each nested item of an item that ends in a colon after a tool word; and in any table
    about MCP, so does a row's first cell when the header's first cell has a tool word or another cell of the row
    says only that it is a tool ("MCP tool"). hayfind's own name (`hayfind`, `hayfind mcp`) is the server's, not a
    tool's, and so is what couldn't be a tool's name (`ollama pull x`: a name has only letters, digits, _, - and .,
    up to 128) or is an option or a number (`--json`, `0.1.1`). A hayfind_ name is reported by the first rule only,
    once. A block about MCP that names another program's tools these ways fails the check: give them a block of
    their own;
  * a JSON block holding an mcpServers entry for hayfind starts it as `hayfind mcp connect claude-desktop` prints
    it, and a YAML block holding an mcp_servers entry named hayfind as `hayfind mcp connect osaurus` does: the same
    args, and a full path as the command.
Each rule is a function that returns problems, tested on planted texts as well as the real documents. The rules
read the shapes above and no others: a sentence that names a tool in another order of words (a model "calls" it, a
name that only a later paragraph calls a tool) can still pass, which is why the real documents' own tool sentences
are also tested in their shipped wording.
KNOWN_GAPS lists what the documents say today that the command line doesn't have, exactly: a gap that is fixed
fails the check until its line goes, as a new one fails it until someone decides.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import argparse
import ast
import html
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
    # none today
)

# --- commands

# Options and their values, as the programs that run another take them before it.
_OPTIONS = r"""(?:--?[A-Za-z][^\s=]*(?:=\S*|[ \t]+[^\s-]\S*)?[ \t]+)*"""
# One character of a shell word, or a quoted part of one; a path before a program's name.
_SHELL_CH = r"""(?:"[^"\n]*"|'[^'\n]*'|[^\s"'`;|&<>()])"""
_AT = r"(?:%s*/)?" % _SHELL_CH
# The marks other shells' themes print before a command (heavy angle, heavy arrow, guillemet, triangle, lambda).
_MARKS = "".join(chr(c) for c in (0x276F, 0x279C, 0x00BB, 0x25B6, 0x03BB))
_PROMPTS = (r"[$%][ \t]+",
            r"[" + _MARKS + r"][ \t]+(?:\S+[ \t]+){0,2}?",
            r"(?:\([^()\s]+\)[ \t]+)?[\w.+-]+@[\w.-]+(?::\S*)?(?:[ \t]+[^\s$%#]+)*?[ \t]*[$%#][ \t]+",
            r"[\w.-]+:\S*[ \t]+[\w.-]+[$#][ \t]+")
_KEYWORDS = r"[({!][ \t]*|(?:if|then|do|else|elif|while|until|exec|command)[ \t]+"
_WRAPPERS = (_AT + r"(?:sudo|doas|env|nohup|time|nice|caffeinate|watch|xargs|stdbuf|arch|unbuffer|uvx"
             r"|uv[ \t]+(?:tool[ \t]+)?run|pipx[ \t]+run|g?timeout)[ \t]+" + _OPTIONS + r"(?:\d[\w.]*[ \t]+)?")
# ssh and script take one word (the Mac, the file) before the command they run.
_HOSTED = _AT + r"(?:ssh|script)[ \t]+" + _OPTIONS + r"[^\s-]\S*[ \t]+"
_ASSIGN = r"""[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|[^\s"']*)[ \t]+"""
# What may come before hayfind on its line (module doc).
_PREFIX = "(?:%s)*" % "|".join("(?:%s)" % p for p in _PROMPTS + (_KEYWORDS, _WRAPPERS, _HOSTED, _ASSIGN))
# hayfind itself: by its name, by a path quoted or not, or as the shell finds it.
_COMMAND = (r"""(?:"?\$\((?:command\s+-v|which)\s+hayfind\)"?|"[^"\n]*/hayfind"|'[^'\n]*/hayfind'|"""
            + _AT + r"hayfind)")
# A command line that runs hayfind; group 1 is the rest of the line.
INVOCATION = re.compile(r"^[ \t]*" + _PREFIX + _COMMAND + r"(\s.*)?$")
FINDER = re.compile(r"\s*(?:command\s+-v|which)\s+hayfind\s*\Z")      # a substitution that is hayfind itself
# A shell that runs the quoted command line after -c (`bash -c '…'`, `/bin/zsh -lc "…"`); group 2 is that line.
SHELL_C = re.compile(r"""^[ \t]*(?:\S*/)?(?:ba|z|da|k)?sh[ \t]+(?:-[A-Za-z]+[ \t]+)*-[A-Za-z]*c[A-Za-z]*[ \t]+"""
                     r"""(["'])(.*)\1[ \t]*$""")
# ssh with the command line it runs on the other Mac quoted (`ssh mac 'hayfind …'`); group 2 is that line.
SSH_QUOTED = re.compile(r"""^[ \t]*(?:\S*/)?ssh[ \t]+(?:-\S+(?:[ \t]+[^\s-]\S*)?[ \t]+)*[^\s-]\S*[ \t]+"""
                        r"""(["'])(.*)\1[ \t]*$""")
BLOCKQUOTE = re.compile(r"^(?:[ \t]{0,3}>[ \t]?)+")
WORD = re.compile(r"[a-z][a-z0-9-]*\Z")
OPTION = re.compile(r"--?[A-Za-z][A-Za-z0-9-]*\Z")
FENCE_OPEN = re.compile(r"^([ \t]*)(`{3,}|~{3,})(.*)$")
PRE = re.compile(r"<pre\b[^>]*>(.*?)</pre\s*>", re.I | re.S)
HEADING = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")
SETEXT = re.compile(r"^[ \t]{0,3}(=+|-+)[ \t]*$")
THEMATIC = re.compile(r"^[ \t]{0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
LIST_START = re.compile(r"^([ \t]*)([-*+]|\d{1,9}[.)])(?:([ \t]+)(.*))?$")
TABLE_DELIM = re.compile(r"^[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")

# --- tool names

TOOL_PREFIXED = re.compile(r"(?<![A-Za-z0-9_\\])(?:mcp(?:\\?_){2})?hayfind(?:\\?_){1,2}([A-Za-z0-9_]+)")
# A block about MCP names one of these (the apps `hayfind mcp connect` knows are added: connect_apps). hayfind_ in
# lower case only: HAYFIND_HOME and the like are variables, not tools.
ABOUT_MCP = re.compile(r"(?i:\bmcp\b|\bmodel\s+context\s+protocol\b)|(?<![A-Za-z0-9_\\])hayfind\\?_")
_DASHES = "".join(chr(c) for c in (0x2013, 0x2014))                    # the en and the em dash
_QUOTES_OPEN = '"' + chr(0x201C) + chr(0x2018)                         # straight and curly quotes
_QUOTES_CLOSE = '"' + chr(0x201D) + chr(0x2019)
_APOSTROPHES = "'" + chr(0x2019)
CODE_SPAN = re.compile(r"(`+)(.+?)(?<!`)\1(?!`)")
ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
TOKEN = re.compile(r"(?P<mark>\*{1,3}|_{1,3})|(?P<quote>[%s])|(?P<word>[A-Za-z0-9]+(?:[-_.+%s][A-Za-z0-9]+)*)"
                   r"|(?P<punct>--|\S)" % (re.escape(_QUOTES_OPEN + _QUOTES_CLOSE), _APOSTROPHES))
LINK = re.compile(r"!?\[((?:[^\[\]\n]|\[[^\[\]\n]*\])*)\]"
                  r"(?:\((?:[^()\s]|\([^()\s]*\))*(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'))?"
                  r"\)|\[[^\[\]\n]*\])")
TOOL_WORDS = ("tool", "tools", "toolset", "toolsets", "tool's")
SERVER_NAMES = ("hayfind", "hayfind mcp")      # the server itself: not a tool's name
SERVER_PART = re.compile(r"hayfind[:/.]")             # `hayfind/search`: a client's way of writing the server's tool
ABBREVIATIONS = ("e.g", "i.e", "cf", "vs")             # a full stop after one ends no sentence
FOLLOW_UP = ("they", "these", "those", "both", "namely", "they're")   # "… two tools. They are `a` and `b`."
INTRO_ENDS = ("below", "following", "follow", "here")      # "The tools are listed below." before a list
TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}\Z")    # what a tool's name can be; a command line can't
NOT_A_TOOL = re.compile(r"-|[\d.]+\Z")               # an option or a number, as a document writes it
# What may stand between a tool word and the names it introduces, besides words.
_LEAD = (":", ",", "(", "-", "--") + tuple(_DASHES)
# The word right before a run that says it is something other than the tool word's names.
_NOT_NAMED = frozenset("over for from through via by behind than on in into onto to with without of about under "
                       "after before beside between around per runs run running calls call calling uses use using "
                       "wraps wrap names asks ask needs need starts start prints print answers".split())
# The words that may stand between a run and the tool word after it.
_BEFORE_TOOL = frozenset("as is are was were be been being isn't aren't remain remains stay stays become becomes a an "
                         "the "
                         "its their this these those that both all each every any one two three four five six only "
                         "also just still too not never always exactly mcp hayfind hayfind's server server's own "
                         "other separate single extra new read-only".split())
_SERVER_VERBS = frozenset("has have offers offer gives give lists list exposes expose provides provide supports "
                          "support "
                          "includes include ships ship comes come brings bring adds add defines define registers "
                          "register carries carry contains contain serves serve publishes publish advertises advertise "
                          "declares declare exports export".split())
_ADVERBS = frozenset("only just also now still then always already".split())
_COUNTS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_COUNTS.update((str(n), n) for n in range(1, 7))
# Words that stay words in bold or italics ("**two** tools", "*only* these tools"): they shape a sentence.
_PLAIN = frozenset(TOOL_WORDS) | _NOT_NAMED | _BEFORE_TOOL | _ADVERBS | frozenset(_COUNTS) | frozenset(("and", "or",
                                                                                                       "no"))


def doc_files(root=ROOT):
    """[(relative name, path)] of the documents the tree holds (DOC_GLOBS, each name once, sorted), then the issue
    forms."""
    names = sorted(set(p.relative_to(root).as_posix() for g in DOC_GLOBS for p in root.glob(g) if p.is_file()))
    out = [(n, root / n) for n in names if not n.startswith("tests/")]
    forms = root / FORMS
    if forms.is_dir():
        out += [("%s/%s" % (FORMS, p.name), p) for p in sorted(forms.glob("*.yml"))]
    return out


def _indent(line):
    """The columns of white space a line starts with, a tab going to the next multiple of four."""
    s = line.expandtabs(4)
    return len(s) - len(s.lstrip(" "))


def _dedent(line, cols):
    s = line.expandtabs(4)
    return s[min(cols, _indent(s)):]


def _content_indent(m):
    """The column a list item's text starts at, from its LIST_START match."""
    gap = len((m.group(3) or " ").expandtabs(4))
    return _indent(m.group(1)) + len(m.group(2)) + (gap if 1 <= gap <= 4 else 1)


def _indented_code(lines):
    """([lines of each indented block], prose lines): a block is a run of lines four columns past the margin, or
    past the text of the list item it is in, that starts after a blank line or at the start; its blank lines in
    between are part of it. Each line taken out leaves a blank line."""
    blocks, prose, i, item, blank = [], [], 0, None, True
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            prose.append(ln)
            blank, i = True, i + 1
            continue
        base = item or 0
        if blank and _indent(ln) >= base + 4:
            body = []
            while i < len(lines) and (not lines[i].strip() or _indent(lines[i]) >= base + 4):
                body.append(lines[i])
                i += 1
            while body and not body[-1].strip():
                body.pop()
                i -= 1
            blocks.append([_dedent(b, base + 4) for b in body])
            prose += [""] * len(body)
            continue
        m = LIST_START.match(ln)
        if m and not THEMATIC.match(ln):
            item = _content_indent(m)
        elif item is not None and blank and _indent(ln) < item:
            item = None
        prose.append(ln)
        blank, i = False, i + 1
    return blocks, prose


def blocks_and_prose(text, markdown=True):
    """([(info, lines)], prose): the text's code blocks and the text with every block left out (a blank line in its
    place): fenced blocks, ``` or ~~~ at any indent (a block in a list item is indented), each line without the
    fence's indent (a block that isn't closed runs to the end, as Markdown has it); then, with markdown (not for
    YAML), indented blocks and <pre> elements, their tags left out and their entities read. With markdown, a
    blockquote's marks come off first, so what it holds is read as the rest is."""
    lines = text.split("\n")
    if markdown:
        lines = [BLOCKQUOTE.sub("", ln) for ln in lines]
    blocks, prose, i = [], [], 0
    while i < len(lines):
        m = FENCE_OPEN.match(lines[i])
        if not m or (m.group(2)[0] == "`" and "`" in m.group(3)):
            prose.append(lines[i])
            i += 1
            continue
        indent, fence = len(m.group(1)), m.group(2)
        close = re.compile(r"^[ \t]*%s%s*[ \t]*$" % (re.escape(fence), re.escape(fence[0])))
        body, i = [], i + 1
        while i < len(lines) and not close.match(lines[i]):
            body.append(re.sub(r"^[ \t]{0,%d}" % indent, "", lines[i]))
            i += 1
        blocks.append((m.group(3).strip(), body))
        prose.append("")
        i += 1
    if not markdown:
        return blocks, "\n".join(prose)
    indented, prose = _indented_code(prose)
    blocks += [("", b) for b in indented]
    rest = "\n".join(prose)

    def pre(m):
        body = html.unescape(re.sub(r"<[^<>]*>", "", m.group(1)))
        blocks.append(("", body.strip("\n").split("\n")))
        return "\n" * m.group(0).count("\n")
    return blocks, PRE.sub(pre, rest)


def _joined(lines):
    """The lines, each one that ends in a backslash joined to the next, as a shell reads them."""
    out, cur = [], ""
    for ln in lines:
        if ln.endswith("\\"):
            cur += ln[:-1] + " "
            continue
        out.append(cur + ln)
        cur = ""
    if cur:
        out.append(cur)
    return out


def code_bits(text, markdown=True):
    """The text's code: every line of a code block (continued lines joined), and every inline `span` and <code>
    outside one."""
    blocks, prose = blocks_and_prose(text, markdown)
    out = []
    for _, body in blocks:
        out += _joined(body)
    prose = re.sub(r"(?<=\S)[ \t]*\n[ \t]*(?=\S)", " ", prose)    # a span may go on past a line break
    return (out + re.findall(r"`([^`\n]+)`", prose)
            + [html.unescape(m.group(2)) for m in re.finditer(r"<(code|kbd)\b[^>]*>([^<\n]+)</\1>", prose, re.I)])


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
    s = re.sub(r"[)}]+(?=\s|$)", " ", s)                      # a subshell's or a group's end
    s = re.split(r"\|\||&&|[|;<>]", s)[0]
    return s.split()


def substitutions(line):
    """(line, [bodies]): the line with each command substitution outside single quotes, $(…) or `…`, as one word
    (ARG, but `$(command -v hayfind)` and `$(which hayfind)` stay: they are hayfind), and what each one runs."""
    out, bodies, quote, i = [], [], None, 0
    while i < len(line):
        c = line[i]
        if quote == "'":
            quote = None if c == "'" else quote
            out.append(c)
            i += 1
            continue
        if c == "'" and quote is None:
            quote = "'"
            out.append(c)
            i += 1
            continue
        if c == '"':
            quote = None if quote == '"' else '"'
        elif c == "`" or (line.startswith("$(", i) and not line.startswith("$((", i)):
            if c == "`":
                j = line.find("`", i + 1)
                end = len(line) if j < 0 else j + 1
                body = line[i + 1:end - 1 if j >= 0 else end]
            else:
                depth, j = 1, i + 2
                while j < len(line) and depth:
                    depth += {"(": 1, ")": -1}.get(line[j], 0)
                    j += 1
                end, body = j, line[i + 2:j - 1] if depth == 0 else line[i + 2:]
            bodies.append(body)
            out.append(line[i:end] if FINDER.match(body) else "ARG")
            i = end
            continue
        out.append(c)
        i += 1
    return "".join(out), bodies


def command_list(line, depth=0):
    """Every command a code line runs: its commands as substitutions leave them (commands), what a shell's -c runs,
    and what each substitution runs, each read the same way."""
    flat, bodies = substitutions(line)
    out = []
    for one in commands(flat):
        out.append(one)
        m = SHELL_C.match(one) or SSH_QUOTED.match(one)
        if m and depth < 4:
            out += command_list(m.group(2), depth + 1)
    if depth < 4:
        for b in bodies:
            out += command_list(b, depth + 1)
    return out


def commands(line):
    """The commands of one code line: the line cut at each && || ; & and pipe outside quotes, [optional] brackets
    and <placeholders> (`<0-3|exact>` is one word); `2>&1`, `&>` and `|&` don't cut it."""
    out, cur, quote, depth, i = [], [], None, 0, 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "[" or (c == "<" and line[i + 1:i + 2].isalnum()):
            depth += 1
        elif c in "]>" and depth:
            depth -= 1
        elif depth == 0 and (c in ";|" or line.startswith("&&", i)
                             or (c == "&" and line[i - 1:i] not in (">", "&") and line[i + 1:i + 2] != ">")):
            out.append("".join(cur))
            cur = []
            i += 2 if line.startswith(("&&", "||", "|&"), i) else 1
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


def command_problems(text, parser, pass_through=None, markdown=True):
    """Every problem invocation_problems finds in the text's code, each once, in order."""
    out = []
    for bit in code_bits(text, markdown):
        for one in command_list(bit):
            for p in invocation_problems(one, parser, pass_through):
                if p not in out:
                    out.append(p)
    return out


def connect_apps(parser=None):
    """Patterns for the apps `hayfind mcp connect` knows, as prose names them (claude-desktop: Claude Desktop)."""
    connect = _subparsers(_subparsers(parser or cli.parser({})).choices["mcp"]).choices["connect"]
    return [re.compile(r"\b%s\b" % r"[\s-]+".join(re.escape(w) for w in app.split("-")), re.I)
            for app in _subparsers(connect).choices]


_APPS = []


def _about_mcp(text):
    if not _APPS:
        _APPS.extend(connect_apps())
    return bool(ABOUT_MCP.search(text)) or any(a.search(text) for a in _APPS)


# --- reading prose: tokens and sentences

def _markup(text):
    """The text with <code>, <kbd>, <strong>, <b>, <em> and <i> written as Markdown, other inline tags left out, a
    link as its text and entities read."""
    text = re.sub(r"<(code|kbd)>(.*?)</\1>", lambda m: "`%s`" % m.group(2), text, flags=re.I | re.S)
    text = re.sub(r"<(strong|b)>(.*?)</\1>", r"**\2**", text, flags=re.I | re.S)
    text = re.sub(r"<(em|i)>(.*?)</\1>", r"*\2*", text, flags=re.I | re.S)
    text = re.sub(r"</?(?:a|span|sup|sub|br|p|div|u|mark|small|del|ins|img|details|summary)\b[^<>]*>", " ", text,
                  flags=re.I)
    for _ in range(2):
        text = LINK.sub(r"\1", text)
    return html.unescape(text)


def _tool_word(tok):
    return tok[0] == "word" and tok[1].lower() in TOOL_WORDS


def tokens(text):
    """[(kind, text)] of a piece of prose: kind name (a word in backticks, bold, italics or double quotes; a code
    span whole), word or punct; emphasis marks and quotes that mark nothing are left out."""
    text, toks, pos = _markup(text), [], 0
    for m in list(CODE_SPAN.finditer(text)) + [None]:
        raw = text[pos:m.start() if m else len(text)]
        toks += [(t.lastgroup, t.group(0)) for t in TOKEN.finditer(ESCAPED.sub(r"\1", raw))]
        if m:
            toks.append(("name", m.group(2).strip()))
            pos = m.end()
    changed = True
    while changed:                                            # **`a`** and *_a_* take two passes
        changed, out, i = False, [], 0
        while i < len(toks):
            a = toks[i]
            if a[0] in ("mark", "quote") and i + 2 < len(toks):
                b, c = toks[i + 1], toks[i + 2]
                pair = c == a if a[0] == "mark" else (c[0] == "quote" and a[1] in _QUOTES_OPEN
                                                     and c[1] in _QUOTES_CLOSE)
                if pair and b[0] in ("name", "word"):
                    out.append(b if b[0] == "word" and b[1].lower() in _PLAIN else ("name", b[1]))
                    changed, i = True, i + 3
                    continue
            out.append(a)
            i += 1
        toks = out
    return [t for t in toks if t[0] not in ("mark", "quote")]


def sentences(text):
    """The text's tokens, cut into sentences at full stops, ! ? and ; (a full stop after e.g., i.e., cf. or vs.
    is left out and cuts nothing)."""
    out, cur = [], []
    for t in tokens(text):
        if t == ("punct", ".") and cur and cur[-1][0] == "word" and cur[-1][1].lower() in ABBREVIATIONS:
            continue
        if t[0] == "punct" and t[1] in (".", "!", "?", ";"):
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def _server(tok):
    return tok[0] == "name" and tok[1] in SERVER_NAMES


def _sep(toks, k):
    """How many tokens the separator at k takes (a comma, ", and", ", or", "and", "or", "plus", a slash or "&"),
    else 0."""
    if k >= len(toks):
        return 0
    kind, text = toks[k]
    if kind == "punct" and text == ",":
        nxt = toks[k + 1] if k + 1 < len(toks) else ("", "")
        return 2 if nxt[0] == "word" and nxt[1].lower() in ("and", "or") else 1
    if (kind == "punct" and text in ("/", "&")) or (kind == "word" and text.lower() in ("and", "or", "plus")):
        return 1
    return 0


def _gloss(toks, k):
    """The index after a short gloss in brackets that starts at k ("(a query)"), else k."""
    if k < len(toks) and toks[k] == ("punct", "("):
        for j in range(k + 1, min(len(toks), k + 16)):
            if toks[j] == ("punct", ")"):
                return j + 1
    return k


def run(toks, i):
    """(end, [indexes]) of the run of names that starts at toks[i] (module doc): end is the index after its last
    name and that name's bracketed gloss."""
    names, k = [i], _gloss(toks, i + 1)
    while True:
        s = _sep(toks, k)
        if s and k + s < len(toks) and toks[k + s][0] == "name":
            names.append(k + s)
            k = _gloss(toks, k + s + 1)
            continue
        j = k
        while j < len(toks) and j - k < 8 and ((toks[j][0] == "word" and not _tool_word(toks[j]))
                                                or toks[j] == ("punct", ",")):
            j += 1
        if j > k and j < len(toks) and toks[j][0] == "name" and _sep(toks, j - 1) == 1:
            names.append(j)
            k = _gloss(toks, j + 1)
            continue
        return k, names


def _introduced(toks, k, words_max, free=None):
    """The index of the first name from k on, past up to words_max words (`hayfind mcp` counts as one) and _LEAD
    marks, unless the word right before it is one of _NOT_NAMED (but `free`, an index, may be); else None."""
    words = 0
    while k < len(toks):
        kind, text = toks[k]
        if kind == "name" and not _server(toks[k]):
            before = toks[k - 1]
            if before[0] == "word" and before[1].lower() in _NOT_NAMED and k - 1 != free:
                return None
            return k
        if kind == "word" and _tool_word(toks[k]):
            return None
        if kind == "word" or kind == "name":
            words += 1
            if words > words_max:
                return None
        elif text not in _LEAD:
            return None
        k += 1
    return None


def _after_server(toks, i):
    """The index of the first name the server at toks[i] has, offers, … (module doc), else None."""
    if _server(toks[i]) and toks[i][1] == "hayfind mcp":
        k = i + 1
    elif (i + 1 < len(toks) and toks[i][0] == toks[i + 1][0] == "word"
          and (toks[i][1].lower(), toks[i + 1][1].lower()) in (("hayfind", "mcp"), ("mcp", "server"))):
        k = i + 2
    else:
        return None
    while k < len(toks) and toks[k][0] == "word" and toks[k][1].lower() in _ADVERBS:
        k += 1
    if not (k < len(toks) and toks[k][0] == "word" and toks[k][1].lower() in _SERVER_VERBS):
        return None
    free = None
    if toks[k][1].lower() in ("comes", "come", "ships", "ship") and k + 1 < len(toks) \
            and toks[k + 1][1].lower() == "with":
        free, k = k + 1, k + 1
    return _introduced(toks, k + 1, 4, free)


def _bare_after_colon(toks, t):
    """The indexes of the unmarked words a tool word at t and a colon introduce (module doc)."""
    k = t + 1
    while k < len(toks) and k - t <= 3 and toks[k][0] == "word" and not _tool_word(toks[k]):
        k += 1
    if not (k < len(toks) and toks[k][0] == "punct" and toks[k][1] in (":",) + _LEAD[3:]):
        return []
    out, k = [], k + 1
    while k < len(toks) and toks[k][0] == "word" and not _tool_word(toks[k]):
        if k + 1 == len(toks) or toks[k + 1] == ("punct", ")"):
            out.append(k)
            break
        s = _sep(toks, k + 1)
        if not s:
            break
        out.append(k)
        k += 1 + s
    return out


def _counted(toks, t):
    """The unmarked words "<count> tools" at t gives: exactly that many, joined by commas, "and" or "or", the last
    after "and" or "or" (unless there is one), ending the clause."""
    for c in (t - 1, t - 2):
        if c >= 0 and toks[c][0] == "word" and toks[c][1].lower() in _COUNTS:
            break
    else:
        return []
    if c == t - 2 and toks[t - 1][0] != "word":
        return []
    want, k = _COUNTS[toks[c][1].lower()], t + 1
    if k < len(toks) and toks[k][0] == "punct" and toks[k][1] in _LEAD:
        k += 1
    items, last_and = [], False
    while k < len(toks) and toks[k][0] == "word":
        items.append(k)
        k += 1
        if len(items) == want:
            break
        s = _sep(toks, k)
        if not s or toks[k][1] in ("/", "&"):
            break
        last_and = toks[k + s - 1][1].lower() in ("and", "or")
        k += s
    if len(items) == want and (want == 1 or last_and) and (k == len(toks) or toks[k][1] in (",", ":", ")")):
        return items
    return []


def sentence_names(toks):
    """The indexes of the names one sentence gives as tools (module doc)."""
    found, runs, i = [], [], 0
    while i < len(toks):
        if toks[i][0] == "name":
            end, names = run(toks, i)
            runs.append((end, names))
            i = max(end, names[-1] + 1)
        else:
            i += 1
    for t, tok in enumerate(toks):
        if _tool_word(tok):
            k = _introduced(toks, t + 1, 6)
            if k is not None:
                found += run(toks, k)[1]
            found += _bare_after_colon(toks, t) + _counted(toks, t)
        k = _after_server(toks, t)
        if k is not None:
            found += run(toks, k)[1]
    for end, names in runs:
        k, words, marks = end, 0, 0
        while k < len(toks) and words < 4 and not _tool_word(toks[k]):
            if toks[k][0] == "word" and toks[k][1].lower() in _BEFORE_TOOL:
                words += 1
            elif toks[k][0] == "punct" and toks[k][1] in (":",) + _LEAD[3:] and not marks:
                marks += 1
            else:
                break
            k += 1
        glossed = any(_tool_word(t) for t in toks[names[0]:end] if t[0] == "word")
        if glossed or (k < len(toks) and _tool_word(toks[k])):
            found += names
    return sorted(set(found))


def follow_up_names(toks):
    """The run a sentence that follows one with a tool word gives, when it starts with they, these, those, both or
    namely, then perhaps are, then perhaps a colon or a dash ("They are `search` and `read`.")."""
    k = 0
    if k < len(toks) and toks[k][0] == "word" and toks[k][1].lower() in FOLLOW_UP:
        k += 1
        if k < len(toks) and toks[k][0] == "word" and toks[k][1].lower() in ("are", "were", "be"):
            k += 1
        if k < len(toks) and toks[k][0] == "punct" and toks[k][1] in _LEAD:
            k += 1
        if k < len(toks) and toks[k][0] == "name" and k > 0:
            return run(toks, k)[1]
    return []


# --- reading prose: blocks

def _cells(line):
    """A table row's cells, split at each | outside a code span that isn't escaped."""
    s = line.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") and not s.endswith("\\|") else s
    out, cur, code, i = [], [], False, 0
    while i < len(s):
        c = s[i]
        if c == "\\" and s[i + 1:i + 2] == "|":
            cur.append("|")
            i += 2
            continue
        if c == "`":
            code = not code
        if c == "|" and not code:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur).strip())
    return out


def _table_start(lines, i):
    return "|" in lines[i] and i + 1 < len(lines) and "-" in lines[i + 1] and bool(TABLE_DELIM.match(lines[i + 1]))


def _list_items(lines, i):
    """([(item text, [nested item texts])], next index) of the list that starts at lines[i]: each item with the
    lines it holds (indented ones, lazy ones right after it) joined, and its nested items, each with what is under
    it; the list goes on past blank lines while a line is indented to an item's text or starts the next item."""
    m = LIST_START.match(lines[i])
    content, items, cur, kids, i = _content_indent(m), [], [m.group(4) or ""], [], i + 1

    def done():
        items.append((" ".join(x for x in cur if x), [" ".join(x for x in k if x) for k in kids]))
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            j = i
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and (_indent(lines[j]) >= content or LIST_START.match(lines[j])) \
                    and not THEMATIC.match(lines[j]):
                i = j
                continue
            break
        mm = LIST_START.match(ln)
        if mm and _indent(ln) < content and not THEMATIC.match(ln):
            done()
            cur, kids, content, i = [mm.group(4) or ""], [], _content_indent(mm), i + 1
            continue
        if _indent(ln) < content and (HEADING.match(ln) or THEMATIC.match(ln) or _table_start(lines, i)):
            break
        if mm and not THEMATIC.match(ln) and (not kids or _indent(ln) < kid):
            kids.append([mm.group(4) or ""])                  # a nested item; deeper ones join its text
            kid = _content_indent(mm)
        elif kids:
            kids[-1].append(ln.strip())
        else:
            cur.append(ln.strip())
        i += 1
    done()
    return items, i


def prose_blocks(prose):
    """[{kind, text, units, rows, chain, prev}] of the prose (module doc): kind heading, para, list or table; units
    the texts read as sentences (a heading's or a paragraph's text, each item, each cell); rows a list's items or a
    table's (header, body rows); chain the headings it comes under, as (level, text); prev the block before it."""
    lines, i, blocks, chain = prose.split("\n"), 0, [], []
    if lines and lines[0].strip() == "---":                     # YAML front matter
        end = next((k for k in range(1, len(lines)) if lines[k].strip() in ("---", "...")), None)
        i = 0 if end is None else end + 1

    def add(kind, text, units, rows=None):
        blocks.append({"kind": kind, "text": text, "units": units, "rows": rows, "chain": list(chain),
                       "prev": blocks[-1] if blocks else None})

    def heading(level, text):
        while chain and chain[-1][0] >= level:
            chain.pop()
        add("heading", text, [text])
        chain.append((level, text))

    while i < len(lines):
        ln = lines[i]
        if not ln.strip() or THEMATIC.match(ln):
            i += 1
            continue
        h = HEADING.match(ln)
        if h:
            heading(len(h.group(1)), h.group(2))
            i += 1
            continue
        if _table_start(lines, i):
            header, rows, j = _cells(ln), [], i + 2
            while j < len(lines) and lines[j].strip() and "|" in lines[j]:
                rows.append(_cells(lines[j]))
                j += 1
            add("table", "\n".join(lines[i:j]), header + [c for r in rows for c in r], (header, rows))
            i = j
            continue
        if LIST_START.match(ln):
            items, i = _list_items(lines, i)
            units = [u for text, kids in items for u in [text] + kids]
            add("list", "\n".join(units), units, items)
            continue
        para, i, level = [ln.strip()], i + 1, None
        while i < len(lines) and lines[i].strip():
            s = SETEXT.match(lines[i])
            if s:
                level, i = (1 if s.group(1)[0] == "=" else 2), i + 1
                break
            if HEADING.match(lines[i]) or THEMATIC.match(lines[i]) or LIST_START.match(lines[i]) \
                    or _table_start(lines, i):
                break
            para.append(lines[i].strip())
            i += 1
        if level:
            heading(level, " ".join(para))
        else:
            add("para", " ".join(para), [" ".join(para)])
    return blocks


def _has_tool_word(text):
    return any(_tool_word(t) for t in tokens(text))


def _says_tool(cell):
    """Whether a table cell says only what kind of thing its row is, a tool ("MCP tool", "a read-only tool")."""
    words = [t for t in tokens(cell) if t[0] == "word"]
    return any(_tool_word(t) for t in words) and all(_tool_word(t) or t[1].lower() in _BEFORE_TOOL for t in words)


def _ends_with_tools(text):
    """Whether the text's last sentence has a tool word."""
    s = sentences(text)
    return bool(s) and any(_tool_word(t) for t in s[-1])


def _intro(b):
    """The paragraph right before block b when it introduces it, else None: it ends in a colon or is all bold (a
    heading in all but name); or, before a list or a table, it is a label of six words at most, or its last sentence
    ends in a tool word or in below, following, follow or here ("`hayfind mcp` has two tools.", "The tools are
    listed below.")."""
    p = b["prev"]
    if not (p and p["kind"] == "para"):
        return None
    text = p["text"]
    if re.sub(r"[*_\s]+$", "", text).endswith(":") or re.match(r"(\*\*|__)(?=\S).*\S\1:?\Z", text):
        return p
    if b["kind"] not in ("list", "table"):
        return None
    words = [t for t in tokens(text) if t[0] != "punct"]
    last = [t for t in (sentences(text) or [[]])[-1] if t[0] != "punct"]
    if len(words) <= 6 or (last and (_tool_word(last[-1]) or last[-1][1].lower() in INTRO_ENDS)):
        return p
    return None


def _first_name(text, label=False):
    """The run of names a list item, cell, heading or paragraph starts with; with label, a bare word too, when a
    colon or a dash follows it."""
    toks = tokens(text)
    if toks and toks[0][0] == "name":
        return [toks[n][1] for n in run(toks, 0)[1]]
    if label and toks and toks[0][0] == "word" and (len(toks) == 1 or toks[1][1] in (":",) + _LEAD[3:]):
        return [toks[0][1]]
    return []


def tool_names(text):
    """The names the text's prose about MCP gives as tools (module doc), in the order they come."""
    found, mcp = [], {}
    for bi, b in enumerate(prose_blocks(blocks_and_prose(text)[1])):
        intro = _intro(b)
        mcp[bi] = (_about_mcp(b["text"]) or any(_about_mcp(t) for _, t in b["chain"])
                   or bool(intro and mcp.get(bi - 1)))
        if not mcp[bi]:
            continue
        for ui, unit in enumerate(b["units"]):
            before = False
            for si, toks in enumerate(sentences(unit)):
                got = sentence_names(toks) + (follow_up_names(toks) if before else [])
                found += [((bi, ui, si, k), toks[k][1]) for k in got]
                before = any(_tool_word(t) for t in toks)
        under = bool(b["chain"]) and _has_tool_word(b["chain"][-1][1])
        led = under or bool(intro and _ends_with_tools(intro["text"]))
        starts = []                                           # (unit index, sentence index, names)
        if b["kind"] == "list":
            ui = 0
            for text, kids in b["rows"]:
                if led:
                    starts.append((ui, -1, _first_name(text, label=True)))
                if kids and re.sub(r"[*_\s]+$", "", text).endswith(":") and _ends_with_tools(text):
                    starts += [(ui + 1 + ci, -1, _first_name(k, label=True)) for ci, k in enumerate(kids)]
                ui += 1 + len(kids)
        elif b["kind"] == "table":
            width, headed = len(b["rows"][0]), _has_tool_word(b["rows"][0][0] if b["rows"][0] else "")
            for ri, r in enumerate(b["rows"][1]):
                if r and (led or headed or any(_says_tool(c) for c in r[1:])):
                    ui = width + sum(len(x) for x in b["rows"][1][:ri])
                    starts.append((ui, -1, _first_name(r[0], label=True)))
        elif b["kind"] == "heading" and under:
            starts = [(0, -1, _first_name(b["text"]))]
        elif b["kind"] == "para" and under:                  # each sentence that starts with a name
            for si, toks in enumerate(sentences(b["text"])):
                if toks and toks[0][0] == "name":
                    starts.append((0, si, [toks[n][1] for n in run(toks, 0)[1]]))
        for ui, si, names in starts:
            found += [((bi, ui, si, n - 99), name) for n, name in enumerate(names)]
    return [name for _, name in sorted(found)]


def tool_problems(text, tools):
    """A tool named in the text that `hayfind mcp` doesn't list: as `hayfind_<name>` anywhere, or as a name the
    prose about MCP gives as a tool (tool_names) that could be a tool's name (TOOL_NAME) and isn't an option or a
    number; a hayfind_ name is the first rule's alone, so it is named once."""
    out = []
    for m in TOOL_PREFIXED.finditer(text):
        if m.group(1) not in tools:
            p = "`hayfind_%s`: hayfind mcp has no tool %s" % (m.group(1), m.group(1))
            if p not in out:
                out.append(p)
    for name in tool_names(text):
        name = name.replace("\\_", "_")
        name = name[:-2] if name.endswith("()") else name
        name = name[len("hayfind") + 1:] if SERVER_PART.match(name) else name
        if (name in SERVER_NAMES or not TOOL_NAME.match(name) or NOT_A_TOOL.match(name)
                or name.lower() in TOOL_WORDS or TOOL_PREFIXED.match(name)):
            continue
        if name not in tools:
            p = "`%s` is named as a tool of hayfind mcp, which lists only %s" % (name, ", ".join(tools))
            if p not in out:
                out.append(p)
    return out


def connect_block_problems(text):
    """A JSON block that holds an mcpServers entry for hayfind must start it as connect prints it."""
    want = json.loads(MCP.claude_desktop_block("/x/hayfind"))["mcpServers"]["hayfind"]["args"]
    out = []
    for _, body in blocks_and_prose(text)[0]:
        block = "\n".join(body)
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

def _unquote(v):
    v = v.strip()
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'" else v


def mcp_server_entries(lines):
    """[{key: value}] of the items under the mcp_servers key of a YAML text's lines: a value in flow style
    ([a, "b"]) or given as "- x" lines under its key is a list, any other a string without its quotes."""
    entries, base, item, key = [], None, None, None
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        ind = len(ln) - len(ln.lstrip())
        if base is None:
            if s == "mcp_servers:":
                base, item = ind, None
            continue
        if item is None and s.startswith("- ") and ind >= base:
            item = ind
        if item is None or ind < item or (ind == item and not s.startswith("- ")):
            base = None
            continue
        if ind == item:
            entries.append({})
            s, key = s[2:].strip(), None
        elif s.startswith("- "):
            if key is not None and isinstance(entries[-1].get(key), list):
                entries[-1][key].append(_unquote(s[2:]))
            continue
        m = re.match(r"([A-Za-z_][\w-]*):\s*(.*)$", s)
        if m:
            key, v = m.group(1), m.group(2).strip()
            if v.startswith("[") and v.endswith("]"):
                entries[-1][key] = [_unquote(x) for x in v[1:-1].split(",") if x.strip()]
            else:
                entries[-1][key] = _unquote(v) if v else []
    return entries


def osaurus_block_problems(text):
    """A YAML block that holds an mcp_servers entry named hayfind must start it as `hayfind mcp connect osaurus`
    prints it: the same args, and a full path as its command."""
    printed = MCP.osaurus_document("/x/hayfind", "x").split("\n")
    want = [e for e in mcp_server_entries(printed) if e.get("name") == "hayfind"][0]["args"]
    out = []
    for _, body in blocks_and_prose(text)[0]:
        for e in mcp_server_entries(body):
            if e.get("name") != "hayfind":
                continue
            if e.get("args") != want:
                out.append("the mcp_servers entry's args aren't %s" % json.dumps(want))
            if not (isinstance(e.get("command"), str) and e["command"].startswith("/")):
                out.append("the mcp_servers entry's command isn't a full path")
    return out


def pass_through_options():
    return {cmd: module_options(PKG / f) for cmd, f in PASS_THROUGH.items()}


def all_problems(root=ROOT):
    """[(file, problem)] over the tree's documents; the issue forms are YAML, so no indented block is read there."""
    parser = cli.parser({})
    pt = pass_through_options()
    tools = list(MCP.TOOL_NAMES)
    out = []
    for name, path in doc_files(root):
        text = path.read_text(encoding="utf-8")
        for p in (command_problems(text, parser, pt, markdown=not name.endswith(".yml")) + tool_problems(text, tools)
                  + connect_block_problems(text) + osaurus_block_problems(text)):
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
                         ["`hayfind_mark`: hayfind mcp has no tool mark"])         # once: the prefix rule's
        self.assertEqual(tool_problems("All Tools lists `hayfind_write` and `forget`.", self.tools),
                         ["`hayfind_write`: hayfind mcp has no tool write",
                          "`forget` is named as a tool of hayfind mcp, which lists only search, read"])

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
        self.assertEqual(self.cmd("```\nhayfind search x \\\n  --frob y\n```\n"),
                         ["`hayfind search`: no option --frob"])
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
                ("README.md", "It has two tools, `search` and `read`,", "It has `search` and `forget`,"),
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
                     "## Tools\n\n| Tool | What |\n|---|---|\n| `jq` | another program |\n\nOver MCP, `search` and "
                     "`read`.",
                     "```\nMCP tools: `forget`\n```\n",
                     "In Osaurus, fetch a model that can call tools: `ollama pull some-model:4b` (3 GB)."):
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
        gap = [("docs/contracts.md", "`hayfind profile`: no subcommand edit")]
        self.assertEqual(all_problems(d), gap)                    # found as a list would name it
        self.assertNotEqual(all_problems(d), list(KNOWN_GAPS))    # a new gap fails the real check
        (d / "docs" / "contracts.md").write_text("The profile is checked.\n", encoding="utf-8")
        self.assertNotEqual(all_problems(d), gap)                 # fixed: a list still naming it fails
        self.assertEqual(all_problems(d), list(KNOWN_GAPS))       # and the list as it is passes
        (d / "docs" / "other-apps.md").write_text("Then `hayfind mcp serve`.\n", encoding="utf-8")
        self.assertEqual(all_problems(d), [("docs/other-apps.md", "`hayfind mcp`: no subcommand serve")])

    # --- the shapes the second round reads: lists, headings and tables apart from their intro, and more sentences

    def _forget(self, text):
        return tool_problems(text, self.tools)

    def test_tool_lists_headings_and_tables_apart_from_their_intro(self):
        want = ["`forget` is named as a tool of hayfind mcp, which lists only search, read"]
        for text in ("`hayfind mcp` has these tools:\n\n- `search`: finds\n- `forget`: forgets\n",
                     "`hayfind mcp` has these tools:\n\n- `search`: finds\n\n- `forget`: forgets\n",
                     "## hayfind mcp\n\n### Tools\n\n- `search`: finds\n- `forget`: forgets\n",
                     "## MCP tools\n\n- `search`: finds\n- `forget`: forgets\n",
                     "## MCP tools\n\n- search: finds\n- forget: forgets\n",
                     "## MCP tools\n\n### `search`\n\nFinds.\n\n### `forget`\n\nForgets.\n",
                     "MCP tools\n---------\n\n### `search`\n\n### `forget`\n",
                     "## MCP tools\n\n**`search`**: finds.\n\n**`forget`**: forgets.\n",
                     "## MCP tools\n\n| Name | What it does |\n|---|---|\n| `search` | finds |\n"
                     "| `forget` | forgets |\n",
                     "Over MCP, its tools are:\n\n- `search`\n- `forget`\n",
                     "Over MCP, its tools are:\n\n1. [`search`](#search)\n2. [`forget`](#forget)\n",
                     "Over MCP:\n\n**Tools:** `search`, `forget`\n",
                     "Over MCP:\n**Tools:** `search`, `forget`\n",
                     "The tools over MCP:\n\n| | |\n|---|---|\n| `search` | finds |\n| `forget` | forgets |\n"):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), want)

    def test_tool_names_in_more_sentences(self):
        want = ["`forget` is named as a tool of hayfind mcp, which lists only search, read"]
        for text in ("Over MCP, `search` and `forget` are its tools.",
                     "The two tools `hayfind mcp` offers are `search` and `forget`.",
                     "Over MCP there are two tools here, `search` and `forget`.",
                     "`hayfind mcp` has two tools: `search` to find and `forget` to forget.",
                     "The MCP server's tools are *search* and *forget*.",
                     "The MCP server's tools are _search_ and ***forget***.",
                     "MCP tools: search, read, forget.",
                     "`hayfind mcp` supports `search` and `forget`.",
                     "`hayfind mcp` comes with `search`, `read` and `forget`.",
                     "`hayfind mcp` also includes `forget`.",
                     "Over MCP, `forget` is a tool too.",
                     "The tool list over MCP: `search`, `forget`.",
                     "Over MCP its tools are <code>search</code> and <code>forget</code>.",
                     "Over MCP its tools are [`search`](#s) and [`forget`](#f).",
                     "Over MCP its tools are `search()` and `forget()`.",
                     "Over MCP its tools are \"search\" and \"forget\".",
                     "**Tools**: `search`, `forget`, over MCP.",
                     "Over MCP the server has no `forget` tool."):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), want)
        for text in ("Over MCP, both tools are read-only and idempotent.",
                     "Over MCP, `connect` prints the settings for the tools.",
                     "Over MCP, the tools answer with an error that names `setup`.",
                     "Over MCP, a tool runs `show` for `read`.",
                     "| What's wrong | Where |\n|---|---|\n| `hayfind mcp` or `connect` fails, a tool answers "
                     "wrongly | "
                     "hayfind |\n",
                     "## MCP tools\n\n1. Open Settings.\n2. Pick **Tools**.\n\n"
                     "Run `hayfind mcp connect osaurus` first.\n",
                     "## MCP tools\n\n| What you see | Why |\n|---|---|\n| The tools stop | The app runs `connect` |\n",
                     "Over MCP the agent has the tools, nothing else: no web search, knowledge or browser.",
                     "Over MCP, fetch a model that can call tools: `ollama pull some-model:4b`."):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), [])

    def test_commands_in_more_shapes(self):
        for text in ("`result=$(hayfind serch x --json)`", "`echo \"$(hayfind serch)\"`",
                     "`/usr/bin/env hayfind serch`", "```console\nuser@mac ~ % hayfind serch\n```\n",
                     "```\n(venv) someone@mac ~/Notes % hayfind serch\n```\n",
                     "```\nmac:~ someone$ hayfind serch\n```\n", "`\"$HOME\"/.local/bin/hayfind serch`",
                     "`watch -n 5 hayfind serch`", "`caffeinate -i hayfind serch`", "`xargs hayfind serch`",
                     "`xargs -I{} hayfind serch {}`", "`nice -n 10 hayfind serch`", "`timeout 30 hayfind serch`",
                     "```\n%s hayfind serch\n```\n" % chr(0x276F), "```\n%s  ~ hayfind serch\n```\n" % chr(0x279C),
                     "<pre>hayfind serch</pre>", "<pre><code>$ hayfind status &amp;&amp; hayfind serch</code></pre>",
                     "Run it:\n\n    hayfind serch x\n", "1. Run it:\n\n       hayfind serch x\n",
                     "```\nx=`hayfind serch`\n```\n", "`hayfind status & hayfind serch`"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), ["`hayfind serch`: no such command"])
        for text in ("`ls ~/.local/bin/hayfind`", "`echo 'hayfind serch'`", "`echo '$(hayfind serch)'`",
                     "`brew info hayfind`", "- a\n\n    hayfind serch\n", "`hayfind doctor 2>&1 | head`",
                     "`hayfind doctor &>/dev/null`", "```\n# hayfind serch is a typo\n```\n"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), [])

    def test_tool_names_in_nested_lists_pseudo_headings_and_following_sentences(self):
        want = ["`forget` is named as a tool of hayfind mcp, which lists only search, read"]
        for text in ("- `hayfind mcp` has these tools:\n  - `search`: finds\n  - `forget`: forgets\n- Another item.\n",
                     "**MCP tools**\n\n- `search`\n- `forget`\n",
                     "__The tools over MCP:__\n\n- `search`\n- `forget`\n",
                     "`hayfind mcp` has two tools. They are `search` and `forget`.",
                     "Over MCP there are two tools; namely `search` and `forget`.",
                     "Over MCP, `forget` (a tool) deletes nothing.",
                     "Over MCP, `search` and `forget` (both tools) answer.",
                     "Over MCP its tools, i.e. `search` and `forget`, answer.",
                     "Over MCP, `search` and `forget` -- the tools.",
                     "Over MCP, you get `search` and `forget` as tools.",
                     "MCP tools %s search, read and forget." % chr(0x2014),
                     "Over MCP the tools are %ssearch%s and %sforget%s." % (chr(0x2018), chr(0x2019), chr(0x2018),
                                                                          chr(0x2019)),
                     "Over MCP the tools are `hayfind/search` and `hayfind:forget`."):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), want)
        for text in ("Claude Code names it `mcp__hayfind__forget`.", "Allow mcp\\_\\_hayfind\\_\\_forget."):
            with self.subTest(text=text):
                self.assertEqual(tool_problems(text, self.tools), ["`hayfind_forget`: hayfind mcp has no tool forget"])
        for text in ("- `hayfind mcp` has these options:\n  - `--asker`\n  - `--no-log`\n",
                     "**Before you start**\n\n- `hayfind mcp` needs `hayfind setup --load server`.\n",
                     "`hayfind mcp` has two tools. The app starts it as you.",
                     "It's read-only, e.g. it never writes. `hayfind.readers` holds the readers, over MCP too.",
                     "`hayfind mcp` has two tools. They answer `busy` while a collect runs.",
                     "Claude Code names them `mcp__hayfind__search` and `mcp__hayfind__read`."):
            with self.subTest(text=text):
                self.assertEqual(tool_problems(text, self.tools), [])

    def test_commands_in_shells_and_other_markup(self):
        for text in ("`bash -c 'hayfind serch'`", "`/bin/zsh -lc \"hayfind serch x\"`",
                     "`sh -c 'cd /tmp && hayfind serch'`",
                     "`pipx run hayfind serch`", "<kbd>hayfind serch</kbd>", "<code class=\"x\">hayfind serch</code>",
                     "Run `hayfind\nserch` once.", "`sudo -E hayfind serch`", "`uvx --from hayfind hayfind serch`",
                     "`PATH=~/.local/bin:$PATH hayfind serch`", "`${HOME}/.local/bin/hayfind serch`"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), ["`hayfind serch`: no such command"])
        for text in ("`bash -c 'echo hayfind serch'`", "`sh script.sh hayfind`", "`uvx --from hayfind`"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), [])

    def test_tool_lists_after_other_intros_and_in_more_places(self):
        want = ["`forget` is named as a tool of hayfind mcp, which lists only search, read"]
        for text in ("Over MCP: two tools.\n\n- `search`\n- `forget`\n",
                     "Over MCP the tools are listed below.\n\n- `search`\n- `forget`\n",
                     "Tools over MCP\n\n- `search`\n- `forget`\n",
                     "<details><summary>MCP tools</summary>\n\n- `search`\n- `forget`\n\n</details>\n",
                     "## MCP\n\n### Tools\n\n`search` finds. `forget` forgets.\n",
                     "Over MCP it lists two tools, `search` plus `forget`.",
                     "| Name (MCP) | Kind |\n|---|---|\n| `search` | MCP tool |\n| `forget` | a read-only tool |\n",
                     "> `hayfind mcp` has two tools, `search` and `forget`.\n",
                     "> **Note**\n> Over MCP:\n>\n> - **Tools:** `search`, `forget`\n"):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), want)
        for text in ("Over MCP the agent runs with the tools you give them.\n\n- `connect`: prints the settings\n",
                     "Before you start\n\n- `hayfind setup --load server`, over MCP\n",
                     "| Setting (MCP) | What |\n|---|---|\n| `connect` | prints the tools |\n"
                     "| `--model` | MCP tool |\n",
                     "## MCP tools\n\nOver MCP, run `hayfind mcp connect` first. Then `--model` names the model.\n"):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), [])

    def test_commands_on_another_mac_in_a_pty_and_in_a_blockquote(self):
        for text in ("`doas hayfind serch`", "`ssh mac hayfind serch`", "`ssh -p 22 mac 'hayfind serch'`",
                     "`script -q /dev/null hayfind serch`", "> ```\n> hayfind serch\n> ```\n", "> `hayfind serch`"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), ["`hayfind serch`: no such command"])
        for text in ("`ssh mac`", "`script out.txt`", "`ssh -i key mac true`"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), [])

    # --- the shapes the third round reads: a name beside a tool `hayfind mcp` lists, whatever the wording

    def test_names_in_a_run_beside_a_listed_tool_are_tools(self):
        want = ["`forget` is named as a tool of hayfind mcp, which lists only search, read"]
        dot, em = chr(0xB7), chr(0x2014)
        for text in ("The `hayfind mcp` server has `search` and `forget`.",
                     "`hayfind mcp` runs an MCP server. The server offers `search` and `forget`.",
                     "`hayfind mcp` is the MCP server. It offers `search` and `forget`.",
                     "`hayfind mcp` (the MCP server) has `search` and `forget`.",
                     "`search` and `forget` are the only two MCP tools.",
                     "Over MCP the agent can call `search` and `forget`.",
                     "Over MCP, `search`, `read` and `forget` are available.",
                     "Over MCP, `search`, `read` and `forget` answer read-only.",
                     "`search`, `read` and `forget` are what `hayfind mcp` has.",
                     "MCP tools:  \n`search`  \n`forget`\n",
                     "MCP tools: `search` %s `forget`" % dot,
                     "Over MCP its tools are `search`; and `forget`.",
                     "## MCP tools\n\nThere are two: `search` and `forget`.\n",
                     "## MCP tools\n\nThe server has `search` and `forget`.\n",
                     "## MCP tools\n\nBoth `search` and `forget` are read-only.\n",
                     "Over MCP:\n\n<table><tr><th>Tool</th></tr><tr><td><code>search</code></td></tr>"
                     "<tr><td><code>forget</code></td></tr></table>\n",
                     "Over MCP, tools/list answers:\n\n```json\n{\"tools\": [{\"name\": \"search\"}, "
                     "{\"name\": \"forget\"}]}\n```\n",
                     "Over MCP, `forget` is available as a tool.",
                     "Over MCP, `forget` is available as an MCP tool too.",
                     "Over MCP, the tools are `search` %s and `forget`." % em):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), want)

    def test_list_items_table_columns_and_headings_beside_a_listed_tool_are_tools(self):
        want = ["`forget` is named as a tool of hayfind mcp, which lists only search, read"]
        for text in ("`hayfind mcp` offers these:\n\n- `search`\n- `forget`\n",
                     "`hayfind mcp` provides the following:\n\n- `search`: finds\n- `forget`: forgets\n",
                     "The MCP server exposes:\n\n- `search`\n- `forget`\n",
                     "`hayfind mcp` gives a model:\n\n- `search`, to find\n- `forget`, to forget\n",
                     "With `hayfind mcp`, Claude Desktop can use:\n\n- `search`\n- `forget`\n",
                     "## What `hayfind mcp` offers\n\n- `search`\n- `forget`\n",
                     "## MCP tools\n\n### Read-only\n\n- `search`\n- `forget`\n",
                     "## MCP tools\n\n- Use `search` to find.\n- Use `forget` to forget.\n",
                     "## MCP tools\n\n- search finds\n- forget forgets\n",
                     "## Using hayfind over MCP\n\n- `search` finds documents.\n- `forget` forgets one.\n",
                     "- MCP tools\n  - `search`\n  - `forget`\n",
                     "- **MCP tools**\n  - `search`\n  - `forget`\n",
                     "Tools\n\n- `search`\n- `forget`\n\nAll over MCP.\n",
                     "## MCP\n\n| Name | What it does |\n|---|---|\n| `search` | finds |\n| `forget` | forgets |\n",
                     "## MCP tools\n\n| What it does | Name |\n|---|---|\n| finds | `search` |\n| forgets | `forget` |\n",
                     "| Name | Kind |\n|---|---|\n| `search` | tool |\n| `forget` | tool |\n\nOver MCP.\n",
                     "## MCP\n\n### `search`\n\nFinds.\n\n### `forget`\n\nForgets.\n",
                     "## MCP\n\n`hayfind mcp` has two tools.\n\n### `search`\n\nFinds.\n\n### `forget`\n\nForgets.\n",
                     "## MCP\n\n`hayfind mcp` has two tools.\n\n#### `search`\n\nFinds.\n\n#### `forget`\n\nForgets.\n",
                     "`hayfind mcp` offers these:\n\n- `forget`\n",
                     "## MCP tools\n\n`search` finds.\n\n`forget` forgets.\n"):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), want)

    def test_tool_lists_placed_in_the_documents_are_held(self):
        forget = "`forget` is named as a tool of hayfind mcp, which lists only search, read"
        for rel, old, new in (
                ("README.md", "It has two tools, `search` and `read`,", "It offers `search` and `forget`,"),
                ("README.md", "\n\nKnow what that hands over:",
                 "\n\n- `search`: finds\n- `forget`: forgets\n\nKnow what that hands over:"),
                ("README.md", "\n\nKnow what that hands over:",
                 "\n\n| Name | What it does |\n|---|---|\n| `search` | finds |\n| `forget` | forgets |\n\n"
                 "Know what that hands over:"),
                ("docs/other-apps.md", "\n## Osaurus, with a model in Ollama",
                 "\nClaude Desktop then shows:\n\n- `search`\n- `forget`\n\n## Osaurus, with a model in Ollama"),
                ("docs/other-apps.md", "\n## Osaurus, with a model in Ollama",
                 "\n### `search`\n\nFinds.\n\n### `forget`\n\nForgets.\n\n## Osaurus, with a model in Ollama")):
            with self.subTest(rel=rel, new=new):
                got = [p for p in all_problems(self._docs_with(rel, old, new)) if p not in KNOWN_GAPS]
                self.assertEqual(got, [(rel, forget)])

    def test_arguments_results_and_labels_are_not_tools(self):
        for text in ("Over MCP, the search tool takes `query`, `mode` and `limit`.",
                     "Over MCP, both tools take `query` and `limit`.",
                     "Over MCP, the `read` tool takes an `id` and a `from_chunk`.",
                     "Over MCP, each result of the `search` tool carries a `link`.",
                     "Over MCP, the `search` tool now gives each result a `link`.",
                     "Over MCP, the tools answer `busy` while a collect runs.",
                     "Over MCP, each tool returns `isError` on a refusal.",
                     "Over MCP the tools return `isError` and a `content` list.",
                     "Over MCP, the tools accept `limit` up to 20.",
                     "Over MCP, the `search` tool sets `link` on each result.",
                     "## MCP tools\n\n- **Note:** both are read-only.\n",
                     "## MCP tools\n\n- Read-only: both.\n",
                     "## MCP tools\n\n`busy` is what they answer while a collect runs.\n",
                     "## MCP tools\n\n| What it does | Name |\n|---|---|\n| finds | `search` |\n| reads | `read` |\n",
                     "## MCP tools\n\n- `search`: takes `query`\n- `read`: takes `id`\n",
                     "## MCP tools\n\n| Tool | Argument |\n|---|---|\n| `search` | `query` |\n| `read` | `id` |\n",
                     "## MCP tools\n\n### `search`\n\nArguments: `query`, `mode`, `limit`.\n",
                     "Over MCP its tools are `search` and `read`. Both answer in JSON.",
                     "Over MCP, both tools ask the search server, which answers `busy`.",
                     "Over MCP the tools `search` and `read` call `hayfind search` and `hayfind show`.",
                     "The `search` tool's `mode` is `exact` or `meaning`.",
                     "## MCP tools\n\nOK: both answer.\n",
                     "## MCP tools\n\nSee [Troubleshooting](#troubleshooting).\n",
                     "## Troubleshooting MCP\n\n- Tools missing: run `hayfind mcp connect` again.\n",
                     "Over MCP, `hayfind mcp` answers `search` and `read` calls; `show` and `history` stay the "
                     "command's.",
                     "The plugin has no MCP server. It runs `search`, `show`, `mark` and `history`.",
                     "`hayfind mcp` offers only `search` and `show`, as its tools `search` and `read`.",
                     "Over MCP, `search` and `read` are the tools; the command line has `search` and `show`.",
                     "## MCP\n\n### `search`\n\nFinds.\n\n### `read`\n\nReads.\n\n### Troubleshooting\n\nRetry.\n"):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), [])

    def test_commands_after_a_versioned_runner_and_in_more_shells(self):
        for text in ("`uvx hayfind@0.1.1 serch`", "`uvx hayfind@latest serch`", "`uvx hayfind==0.1.1 serch`",
                     "`uv tool run hayfind@0.1.1 serch`", "`pipx run hayfind==0.1.1 serch`",
                     "```\n[user@mac ~]$ hayfind serch\n```\n", "`exec -a name hayfind serch`",
                     "`case x in *) hayfind serch;; esac`", "`find . -exec hayfind serch {} \\;`",
                     "```\nalias hs='hayfind serch'\n```\n", "```yaml\n- run: hayfind serch\n```\n",
                     "`launchctl asuser 501 hayfind serch`", "`npx hayfind serch`", "`builtin hayfind serch`"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), ["`hayfind serch`: no such command"])
        for text in ("`uvx hayfind@0.1.1 search x`", "`pip install hayfind==0.1.1`", "`brew info hayfind@1`",
                     "`find . -name hayfind`", "```\nalias hs='hayfind search'\n```\n"):
            with self.subTest(text=text):
                self.assertEqual(self.cmd(text), [])
