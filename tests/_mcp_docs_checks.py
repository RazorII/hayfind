"""_mcp_docs_checks.py: the public documents name only `hayfind` commands and options the command line has, and only
tools `hayfind mcp` lists; test_s_mcp_docs (/usr/bin/python3) and test_v_mcp_docs (the venv) both run it.

The documents are every Markdown file at the tree's top, under docs/ and under claude-plugin/ (README.md,
PRIVACY.md, SUPPORT.md, SECURITY.md, CONTRIBUTING.md, docs/other-apps.md, docs/contracts.md, docs/benchmarks.md, the
plugin's README.md and SKILL.md, and any added later), and the issue forms (.github/ISSUE_TEMPLATE/*.yml); never
tests/. Their code is every line of a fenced block (``` or ~~~, at any indent, as a block in a list item is; a line
that ends in a backslash joined to the next, as a shell reads it), every inline `span` and every <code> outside
one. What it holds them to:
  * every `hayfind …` in their code (each command of a line that chains several with && || ; or a pipe) names a
    command the command line has, then each subcommand it gives (`mcp connect osaurus`, `profile set-tier`), and
    only options of the parser it has reached (a pass-through command's are read from its own module's
    add_argument calls). The command may come after a `$` or `%` prompt, NAME=value settings, a subshell's or a
    group's bracket, `!`, a shell keyword (if, then, do, else, elif, while, until), time, nohup, exec, command,
    sudo or env with their options, and uvx, `uv run` or `uv tool run` with theirs, and be written as a path,
    quoted or not (`~/.local/bin/hayfind`, `"$HOME/.local/bin/hayfind"`), or as `"$(command -v hayfind)"`. A
    command written without the subcommand it needs is a mention, not a problem (`hayfind mcp connect`), and so
    is the bare name. Quoted text, <placeholders>, [optional] brackets, comments and whatever follows a redirect
    are left out first, so `hayfind doctor 2>&1 | sed -e …` checks doctor alone;
  * every `hayfind_<name>` anywhere in them, its underscore escaped or not (the names Osaurus gives the tools of
    the server called hayfind), is a tool `hayfind mcp` lists; and so is every name the prose of a paragraph about
    MCP gives as a tool. A paragraph (text between blank lines, fenced blocks left out) is about MCP when it, or a
    heading it comes under, names MCP (in any case), `hayfind mcp`, a hayfind_ name or an app `hayfind mcp
    connect` knows (Claude Desktop, Osaurus). In such a paragraph a name is given as a tool when it is in
    backticks or bold and the word "tool" or "tools" introduces it ("two tools, `search` and `read`", "tools:",
    "tools (", "tools —", "the tools called", "its tools are", "the tools of `hayfind mcp` are"), together with
    the names joined to it by commas, "and", "or", a slash or a short clause between commas ("`search`, which
    finds, and `read`"); when the word follows it ("a `read` tool", "the `search` and `read` tools"); when
    `hayfind mcp` has, offers, gives, lists, exposes or provides it; when it starts an item of a list after
    "tools …:", or a row of a table whose first column is headed Tool; and, without backticks, when "two tools"
    (any count up to six) is followed by exactly that many names, the last after "and" or "or", ending the
    clause ("two tools, search and read."). hayfind's own name before "tools" (`hayfind mcp` tools) is the
    server's, not a tool's, and so is what couldn't be a tool's name (`ollama pull x`: a name has only letters,
    digits, _, - and .). A paragraph about MCP that names another program's tools that way fails the check: give
    them a paragraph of their own;
  * a JSON block holding an mcpServers entry for hayfind starts it as `hayfind mcp connect claude-desktop` prints
    it, and a YAML block holding an mcp_servers entry named hayfind as `hayfind mcp connect osaurus` does: the same
    args, and a full path as the command.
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
    # none today
)
# Options and their values, as uvx, `uv run`, sudo and env take them before the command they run.
_OPTIONS = r"""(?:--?[A-Za-z][\w-]*(?:[ =][^\s-]\S*)?\s+)*"""
# What may come before hayfind on its line (module doc).
_PREFIX = (r"""(?:[$%]\s+|[({!]\s*|(?:if|then|do|else|elif|while|until|time|nohup|exec|command)\s+"""
           r"""|(?:sudo|env|uvx|uv\s+(?:tool\s+)?run)\s+""" + _OPTIONS +
           r"""|[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|[^\s"']*)\s+)*""")
# hayfind itself: by its name, by a path quoted or not, or as the shell finds it.
_COMMAND = (r"""(?:"?\$\((?:command\s+-v|which)\s+hayfind\)"?|"[^"\n]*/hayfind"|'[^'\n]*/hayfind'"""
            r"""|(?:~|\$HOME|\$\{HOME\}|\.\.?)?(?:/[^\s`"'/]*)*/hayfind|hayfind)""")
# A command line that runs hayfind; group 1 is the rest of the line.
INVOCATION = re.compile(r"^\s*" + _PREFIX + _COMMAND + r"(\s.*)?$")
WORD = re.compile(r"[a-z][a-z0-9-]*\Z")
OPTION = re.compile(r"--?[A-Za-z][A-Za-z0-9-]*\Z")
FENCE_OPEN = re.compile(r"^([ \t]*)(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")
TOOL_PREFIXED = re.compile(r"(?<![A-Za-z0-9_])hayfind\\?_([A-Za-z0-9_]+)")
# A paragraph about MCP names one of these (the apps `hayfind mcp connect` knows are added: connect_apps).
ABOUT_MCP = re.compile(r"\bmcp\b|hayfind\\?_", re.I)
_DASHES = "".join(chr(c) for c in (0x2013, 0x2014))                    # the en and the em dash
# A name: in backticks (bold or italic around them, or not), or bold; then what it takes in brackets, if it says.
_NAME = (r"(?:[*_]{0,2}`[^`\n]+`[*_]{0,2}|\*\*[A-Za-z_][\w-]*\*\*|__[A-Za-z_][\w-]*__)"
         r"(?:\s*\([^()`\n]{1,80}\))?")
NAME_IN = re.compile(r"`([^`\n]+)`|\*\*([A-Za-z_][\w-]*)\*\*|__([A-Za-z_][\w-]*)__")
# What joins names into a run: a comma, "and", "or", a slash, or a short clause between commas.
_SEP = (r"(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+|\s*/\s*"
        r"|\s*,[^`\n.;:!?]{1,80}?,\s*(?:(?:and|or)\s+)?)")
_RUN = r"(%s(?:%s%s)*)" % (_NAME, _SEP, _NAME)
# What may stand between "tools" and its names: a colon, a comma, a bracket or a dash.
_LEAD = r"(?:\s*[:,(]|\s*(?:--?|[%s]))?\s*" % _DASHES
# "tools" and the run it introduces: "tools `a`", "tools, `a`", "tools called `a`", "the tools of `x` are `a`".
TOOL_RUN = re.compile(r"\btools?\b(?:\s+of\s+(?:`[^`\n]+`|[\w-]+(?:\s+[\w-]+)?))?"
                      r"(?:\s+(?:called|named|such\s+as|like|including|are|is))?" + _LEAD + _RUN, re.I)
# The run before "tool" or "tools": "a `read` tool", "the `search` and `read` MCP tools".
RUN_TOOL = re.compile(_RUN + r"\s+(?:MCP\s+)?tools?\b", re.I)
# The run `hayfind mcp` has, offers, gives, lists, exposes or provides.
SERVER_RUN = re.compile(r"`?hayfind mcp`?\s+(?:(?:only|just|also)\s+)?(?:has|offers|gives|lists|exposes|provides)\b"
                        r"(?:\s+(?:a\s+model|the\s+model|an?\s+app|apps|only|just|exactly))*" + _LEAD + _RUN, re.I)
# A list introduced by "tools …:" at the end of its line; each item's first name, in backticks or bold.
TOOL_LIST = re.compile(r"\btools?\b[^\n`]*:[ \t]*\n((?:[ \t]*(?:[-*+]|\d+[.)])[ \t]+[^\n]*(?:\n|\Z))+)", re.I)
LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?:[*_]{0,2}`([^`\n]+)`|\*\*([A-Za-z_][\w-]*)\*\*"
                       r"|__([A-Za-z_][\w-]*)__)", re.M)
# A table whose first column is headed Tool (or Tools, MCP tool, Tool name), and its rows.
TOOL_TABLE = re.compile(r"^[ \t]*\|[ \t]*[*_]{0,2}(?:MCP[ \t]+)?tools?(?:[ \t]+name)?[*_]{0,2}[ \t]*\|[^\n]*\n"
                        r"[ \t]*\|[ \t]*:?-{3,}[^\n]*(?:\n|\Z)((?:[ \t]*\|[^\n]*(?:\n|\Z))*)", re.I | re.M)
ROW_FIRST = re.compile(r"^[ \t]*\|[ \t]*([^|\n]*?)[ \t]*\|", re.M)
CELL_NAME = re.compile(r"[*_]{0,2}`?([A-Za-z_][\w-]*)`?[*_]{0,2}\Z")
# "two tools" and the like, for names given without backticks: the count, then what may stand before the names.
COUNT_HEAD = re.compile(r"\b(one|two|three|four|five|six|[1-6])\s+(?:[\w-]+\s+)?tools?\b" + _LEAD, re.I)
_COUNTS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
BARE_WORD = re.compile(r"[A-Za-z_][\w-]*")
BARE_SEP = re.compile(r"\s*,\s*(?:(and|or)\s+)?|\s+(and|or)\s+")
CLAUSE_END = re.compile(r"\s*(?:[.,;:)]|\Z)")
SERVER_NAMES = ("hayfind", "hayfind mcp")      # the server itself, before "tools": not a tool's name
TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}\Z")    # what a tool's name can be; a command line can't


def doc_files(root=ROOT):
    """[(relative name, path)] of the documents the tree holds (DOC_GLOBS, each name once, sorted), then the issue
    forms."""
    names = sorted(set(p.relative_to(root).as_posix() for g in DOC_GLOBS for p in root.glob(g) if p.is_file()))
    out = [(n, root / n) for n in names if not n.startswith("tests/")]
    forms = root / FORMS
    if forms.is_dir():
        out += [("%s/%s" % (FORMS, p.name), p) for p in sorted(forms.glob("*.yml"))]
    return out


def blocks_and_prose(text):
    """([(info, lines)], prose): the text's fenced blocks, ``` or ~~~ at any indent (a block in a list item is
    indented), each line without the fence's indent, and the text with every block left out (a blank line in its
    place). A block that isn't closed runs to the end, as Markdown has it."""
    lines = text.split("\n")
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
    return blocks, "\n".join(prose)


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


def code_bits(text):
    """The text's code: every line of a fenced block (continued lines joined), and every inline `span` and
    <code> outside one."""
    blocks, prose = blocks_and_prose(text)
    out = []
    for _, body in blocks:
        out += _joined(body)
    return out + re.findall(r"`([^`\n]+)`", prose) + re.findall(r"<code>([^<\n]+)</code>", prose)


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


def commands(line):
    """The commands of one code line: the line cut at each && || ; and pipe outside quotes, [optional] brackets
    and <placeholders> (`<0-3|exact>` is one word)."""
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
        elif depth == 0 and (c in ";|" or line.startswith("&&", i)):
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


def command_problems(text, parser, pass_through=None):
    """Every problem invocation_problems finds in the text's code, each once, in order."""
    out = []
    for bit in code_bits(text):
        for one in commands(bit):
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


def mcp_paragraphs(text):
    """The text's paragraphs about MCP (module doc): blank lines part them, fenced blocks are left out, and a
    paragraph is about MCP when it, or a heading it comes under, names MCP, `hayfind mcp`, a hayfind_ name or an
    app `hayfind mcp connect` knows."""
    _, prose = blocks_and_prose(text)
    out, headings = [], []
    for par in re.split(r"\n[ \t]*\n", prose):
        for ln in par.split("\n"):
            h = HEADING.match(ln)
            if h:
                while headings and headings[-1][0] >= len(h.group(1)):
                    headings.pop()
                headings.append((len(h.group(1)), h.group(2)))
        if _about_mcp(par) or any(_about_mcp(t) for _, t in headings):
            out.append(par)
    return out


def _names(run, start):
    """[(position, name)] of the names in backticks or bold in a run that starts at `start`."""
    return [(start + n.start(), next(g for g in n.groups() if g)) for n in NAME_IN.finditer(run)]


def counted_names(par):
    """[(position, name)] of names given without backticks after "<count> tools": exactly that many, joined by
    commas, "and" or "or", the last after "and" or "or" (unless there is one), ending the clause."""
    found = []
    for m in COUNT_HEAD.finditer(par):
        want = _COUNTS.get(m.group(1).lower()) or int(m.group(1))
        pos, items, last_and = m.end(), [], False
        while True:
            w = BARE_WORD.match(par, pos)
            if not w:
                break
            items.append((w.start(), w.group(0)))
            pos = w.end()
            if len(items) == want:
                break
            s = BARE_SEP.match(par, pos)
            if not s:
                break
            last_and = bool(s.group(1) or s.group(2))
            pos = s.end()
        if len(items) == want and (want == 1 or last_and) and CLAUSE_END.match(par, pos):
            found += items
    return found


def tool_names(par):
    """[(position, name)] of the names a paragraph gives as tools (module doc), in the order they come."""
    found = []
    for rx in (TOOL_RUN, RUN_TOOL, SERVER_RUN):
        for m in rx.finditer(par):
            found += _names(m.group(1), m.start(1))
    for m in TOOL_LIST.finditer(par):
        for n in LIST_ITEM.finditer(m.group(1)):
            found.append((m.start(1) + n.start(), next(g for g in n.groups() if g)))
    for m in TOOL_TABLE.finditer(par):
        for r in ROW_FIRST.finditer(m.group(1)):
            c = CELL_NAME.match(r.group(1))
            if c:
                found.append((m.start(1) + r.start(1), c.group(1)))
    found += counted_names(par)
    return sorted(set(found))


def tool_problems(text, tools):
    """A tool named in the text that `hayfind mcp` doesn't list: as `hayfind_<name>` anywhere, or as a name a
    paragraph about MCP gives as a tool (tool_names) that could be a tool's name (TOOL_NAME)."""
    out = []
    for m in TOOL_PREFIXED.finditer(text):
        if m.group(1) not in tools:
            p = "`hayfind_%s`: hayfind mcp has no tool %s" % (m.group(1), m.group(1))
            if p not in out:
                out.append(p)
    for par in mcp_paragraphs(text):
        for _, name in tool_names(par):
            if name in SERVER_NAMES or not TOOL_NAME.match(name):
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
    """[(file, problem)] over the tree's documents."""
    parser = cli.parser({})
    pt = pass_through_options()
    tools = list(MCP.TOOL_NAMES)
    out = []
    for name, path in doc_files(root):
        text = path.read_text(encoding="utf-8")
        for p in (command_problems(text, parser, pt) + tool_problems(text, tools) + connect_block_problems(text)
                  + osaurus_block_problems(text)):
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
                     "## MCP tools\n\n| Name | What it does |\n|---|---|\n| `search` | finds |\n| `forget` | forgets |\n",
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
                     "| What's wrong | Where |\n|---|---|\n| `hayfind mcp` or `connect` fails, a tool answers wrongly | "
                     "hayfind |\n",
                     "## MCP tools\n\n1. Open Settings.\n2. Pick **Tools**.\n\nRun `hayfind mcp connect osaurus` first.\n",
                     "## MCP tools\n\n| What you see | Why |\n|---|---|\n| The tools stop | The app runs `connect` |\n",
                     "Over MCP the agent has the tools, nothing else: no web search, knowledge or browser.",
                     "Over MCP, fetch a model that can call tools: `ollama pull some-model:4b`."):
            with self.subTest(text=text):
                self.assertEqual(self._forget(text), [])

    def test_commands_in_more_shapes(self):
        for text in ("`result=$(hayfind serch x --json)`", "`echo \"$(hayfind serch)\"`", "`/usr/bin/env hayfind serch`",
                     "```console\nuser@mac ~ % hayfind serch\n```\n", "```\n(venv) someone@mac ~/Notes % hayfind serch\n```\n",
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
