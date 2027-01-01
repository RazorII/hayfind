"""_plugin_checks.py: the Claude plugin folder, claude-plugin/, which test_s_claude_plugin (/usr/bin/python3) and
test_v_claude_plugin (the venv) both run.

What they hold it to (the Claude plugin directory's rules, as the other RazorII plugins keep them):
  * the folder holds one skill and nothing that runs on its own: no bin/ or hooks/, no MCP or hooks file, no
    package-manager config, and plugin.json declares no hooks, MCP or LSP servers;
  * only text and image files of the allowed types, each text file under 256 KiB, at most 512 files, and none
    names a ${CLAUDE_*} variable;
  * plugin.json has every field the directory shows: the name and displayName `hayfind`, the package's version,
    a description, RazorII as author, the repository's URLs, MIT, keywords and the privacy policy on main;
  * SKILL.md's frontmatter is name and description, and the two optional fields of the Agent Skills spec the skill
    gives, license and compatibility, and nothing else (name `hayfind`, description at most 1024 characters over all
    its lines, license MIT, compatibility 1 to 500 characters), all text, and grants no question tool, read so that
    no other key gets past in any spelling: the file is read as written and split only at a newline; between an
    opening and a closing line that are exactly `---`, every line is one of those keys at the line's start, an
    indented continuation of one, or blank, and any other line is refused, since a YAML parser can read one as a key
    (`"allowed-tools": Bash` is the key allowed-tools), as is a line holding `---` or another line break and a key
    given twice; each value is text on its key's line (plain, quoted, or a `|` or `>` block), never a flow
    collection, an anchor, alias or tag, a null, bool, number or date, an unclosed quote, or plain text a YAML
    parser stops at or can't read (a `: `, a ` #`, a leading `-`);
  * the README has at least 40 words outside code blocks, a `## Examples` list of at least three prompts, an
    `## Install` section with the in-chat form first, and names the hayfind the plugin needs ("hayfind X.Y.Z or
    newer"), this package's version;
  * the README allows each command the skill runs on its own, and only those, one rule per command in each of the
    two forms the skill writes it (`Bash(hayfind search:*)`, `Bash(~/.local/bin/hayfind search:*)`); the commands
    are read from SKILL.md, and every one it names is a decision: it runs on its own (RUNS_ALONE, each with why it
    changes neither the index nor the setup) or stays on ask (STAYS_ON_ASK), so a command the skill starts naming
    fails until someone decides, and stays on ask meanwhile; no file in the folder gives a blanket rule
    (`Bash(hayfind:*)`, a `*` before the subcommand, a bare Bash) or a rule for a command that stays on ask, but the
    one the README warns against in fixed words (WARNED_AGAINST); and the skill writes every hayfind command in one
    of those two forms, first in its part of the line (no variable or wrapper before it, which the rules may not
    match past);
  * the plugin installs nothing: no text file in the folder holds an install or download command, a
    release-download URL or a SHA-256 (the Claude plugin directory refuses a plugin folder that shows a
    download-and-run command), so the skill points to the README's Install section instead, and it names the
    version it needs ("hayfind X.Y.Z or newer") and the one doctor reports that is too old ("older than X.Y.Z"), so
    the package, plugin.json, the skill and the README stay on one version;
  * the README's Requirements name every tool whose absence doctor fails on, its list of what the plugin connects
    to names every host installing and setting up hayfind downloads from, and it names the exact Python setup's
    venv runs on;
  * the README holds the approved permission paragraph and its JSON block byte for byte (APPROVED_PERMISSIONS);
  * every command and option the skill and README tell Claude to run is one the command line has.
Each rule is a function that returns problems, tested on planted folders as well as the real one.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

from _harness import ROOT, WORK_TREE  # noqa: E402

import hayfind                        # noqa: E402
from hayfind import cli               # noqa: E402
from hayfind import doctor            # noqa: E402
from hayfind import setup             # noqa: E402

PLUGIN = ROOT / "claude-plugin"
SKILL = PLUGIN / "skills" / "hayfind" / "SKILL.md"
MANIFEST = PLUGIN / ".claude-plugin" / "plugin.json"
README = PLUGIN / "README.md"
REPO_URL = "https://github.com/RazorII/hayfind"

ALLOWED_SUFFIXES = {".md", ".json", ".png", ".txt"}
IMAGE_SUFFIXES = {".png"}
MAX_TEXT_BYTES = 256 * 1024
MAX_FILES = 512
# The keys SKILL.md may give: the Agent Skills spec's two required ones, and the two optional ones the skill gives,
# which Claude Code takes and doesn't act on. allowed-tools stays out: Claude Code would act on it.
FRONTMATTER_KEYS = {"name", "description", "license", "compatibility"}
PACKAGE_MANAGER_FILES = {
    ".npmrc", ".yarnrc", ".yarnrc.yml", ".pnpmfile.cjs", "package.json", "package-lock.json", "yarn.lock",
    "pnpm-lock.yaml", "bun.lockb", "bun.lock", "uv.toml", "uv.lock", "pyproject.toml", "setup.py", "setup.cfg",
    "requirements.txt", "Pipfile", "Pipfile.lock", "poetry.lock", "pip.conf", "pip.ini", ".python-version",
    "Gemfile", "Gemfile.lock", "Cargo.toml", "Cargo.lock", "go.mod", "go.sum", "Brewfile",
}
CLAUDE_VAR = re.compile(r"\$\{CLAUDE_[A-Za-z0-9_]*\}")
QUESTION_TOOLS = ("AskUserQuestion",)
MANIFEST_FIELDS = ("name", "displayName", "version", "description", "author", "homepage", "repository",
                   "documentationUrl", "license", "keywords", "privacyPolicyUrl")
COMMAND = re.compile(r"^\s*(?:~/\.local/bin/)?hayfind ([a-z][a-z-]*)(.*)$")
# The second way the repository's README gives to install hayfind, beside its lines that take it from PyPI by name
# (test_release.py holds the README to install_problems; the plugin installs nothing): the release's wheel, the tag's
# version (group 1) and the file's (group 2), which must be the same. The tag's source archive is refused: uv would build it on the Mac, with a build backend downloaded for it, where the
# wheel is the file the release was tested with.
WHEEL = re.compile(r"https://github\.com/RazorII/hayfind/releases/download/v([0-9][^/\s]*)/hayfind-([^/\s]*)"
                   r"-py3-none-any\.whl")
ARCHIVE = re.compile(r"https://github\.com/RazorII/hayfind/archive/refs/tags/v([0-9][^/\s]*)\.tar\.gz")
# The version the skill names: the one it needs ("hayfind X.Y.Z or newer", group 1) and the one doctor reports that
# is too old ("older than X.Y.Z", group 2).
NAMED_VERSION = re.compile(r"hayfind (\d+\.\d+\.\d+) or newer|older than (\d+\.\d+\.\d+)")
# What the plugin folder never shows, in any text file: a command that installs or downloads something, a release's
# download URL and a SHA-256. The Claude plugin directory refuses a plugin folder that shows a download-and-run
# command, even one pinned and checked, so the skill points to the README's Install section instead. Plain words
# ("install hayfind as its README says", `claude plugin install hayfind@razorii`) pass.
INSTALL_COMMANDS = re.compile(
    r"(?<![A-Za-z0-9_-])(?:curl|wget|uv\s+tool\s+install|uv\s+pip\s+install|pip3?\s+install|pipx|uvx|uv\s+run|"
    r"npx|brew\s+install|git\s+clone|certutil|Invoke-WebRequest|iwr)(?![A-Za-z0-9_-])", re.I)
RELEASE_DOWNLOAD = re.compile(r"releases/download/")
SHA256 = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])")
# Where hayfind's own file comes from: PyPI, which sends it from its file host, or, for whoever installs the GitHub
# release's file, GitHub and its file host. README.md, PRIVACY.md and the plugin's README name these four.
PYPI_HOSTS = ("pypi.org", "files.pythonhosted.org")
RELEASE_HOSTS = ("github.com", "release-assets.githubusercontent.com")
# Every host installing and setting up hayfind reaches (the README's "What the plugin runs and connects to"):
# hayfind itself from the four above; uv's Python from releases.astral.sh, else GitHub; setup --venv's packages from
# PyPI's two; the models from huggingface.co and hf.co; Betterleaks from Homebrew's hosts.
INSTALL_HOSTS = ("github.com", "pypi.org", "files.pythonhosted.org", "releases.astral.sh",
                 "release-assets.githubusercontent.com", "huggingface.co", "hf.co", "formulae.brew.sh", "ghcr.io",
                 "pkg-containers.githubusercontent.com")
# The README's permission paragraph and its JSON block as approved word for word: it must stay byte for byte,
# wherever in the README it sits. APPROVED_SHA256 pins this text itself, so neither can change alone.
APPROVED_PERMISSIONS = (
    "To let Claude search without asking each time, allow the five commands the skill runs, in both forms it uses, "
    "in your Claude Code permission settings (`permissions.allow` in `~/.claude/settings.json`):\n"
    "\n"
    "```json\n"
    "{\n"
    '  "permissions": {\n'
    '    "allow": [\n'
    '      "Bash(hayfind doctor:*)",\n'
    '      "Bash(hayfind search:*)",\n'
    '      "Bash(hayfind show:*)",\n'
    '      "Bash(hayfind mark:*)",\n'
    '      "Bash(hayfind history:*)",\n'
    '      "Bash(~/.local/bin/hayfind doctor:*)",\n'
    '      "Bash(~/.local/bin/hayfind search:*)",\n'
    '      "Bash(~/.local/bin/hayfind show:*)",\n'
    '      "Bash(~/.local/bin/hayfind mark:*)",\n'
    '      "Bash(~/.local/bin/hayfind history:*)"\n'
    "    ]\n"
    "  }\n"
    "}\n"
    "```\n"
    "\n"
    "Every other hayfind command stays on ask, so in Claude Code's default permission mode Claude asks you before it "
    "changes the index or sets anything up. Leave it that way for `hayfind config`: a rule such as "
    "`Bash(hayfind config:*)` would also allow `hayfind config apply` and `hayfind config undo`, which change your "
    "settings.\n")
APPROVED_SHA256 = "ddf20edf5a7485a1a0311c307b41508aaa3a3cce2eb82726223d2751d7289f77"
# The one rule the README names to warn against it, in these words and only there: rules_given() passes over it.
WARNED_AGAINST = "a rule such as `Bash(hayfind config:*)` would also allow `hayfind config apply`"
# The two ways the skill writes the command. Claude Code matches a Bash rule against the command's text as written
# (no path resolution), so a rule names the command in each form.
FORMS = ("hayfind", "~/.local/bin/hayfind")
# Every hayfind command the skill names is in one of these two, by a decision with its reason; a command in neither
# fails classify_problems, and no rule may allow it until it is decided. RUNS_ALONE: the commands Claude may run
# without asking, which the README allows in both forms. None of them changes the index or sets anything up
# (search, show, mark and history do reach the search server, which starts it when it isn't running).
RUNS_ALONE = {
    "doctor": "checks the install and says what is missing; it writes nothing",
    "search": "reads the index and logs the search in the user's own search log",
    "show": "reads one document from the index",
    "mark": "records in the search log which result answered, only what the user said",
    "history": "reads the search log back, when the user asks for it",
}
# The commands the skill names that stay on ask, so no rule in the plugin allows them.
STAYS_ON_ASK = {
    "report": "named for what the marks feed, never run; it can send mail and write a PDF",
    "profile": "named for how tier 3's reranker is switched off, never run; it writes the profile",
    "config": "the skill runs it to show settings, but a rule for it would also allow its apply and undo",
    "exclude": "named as the example of a change the user makes; with --apply it writes the profile",
}
RULE = re.compile(r"Bash\(([^()\n]*)\)")
BARE_BASH = re.compile(r"[\"'`]Bash[\"'`]")
# One command and anything after it: Claude Code reads `:*` at the end of a rule as ` *` (code.claude.com/docs,
# Configure permissions, Wildcard patterns), and both need the space, so `search:*` doesn't match `searchx`.
NARROW = re.compile(r"(%s) ([a-z][a-z-]*)(?::\*| \*)" % "|".join(re.escape(f) for f in FORMS))
# The separators Claude Code splits a command at before it matches each part (newlines too; a code bit is one line).
SEPARATORS = re.compile(r"&&|\|\||\|&|[;|&]")
HAYFIND_AT = re.compile(r"(?:^|\s)(\S*hayfind)(?= [a-z])")


def _files(plugin):
    return sorted(p for p in plugin.rglob("*") if p.is_file() and p.name != ".DS_Store")


def structure_problems(plugin):
    problems = []
    for p in sorted(plugin.rglob("*")):
        rel = p.relative_to(plugin).as_posix()
        if p.is_dir() and p.name in ("bin", "hooks"):
            problems.append("%s/: a plugin folder has no %s/" % (rel, p.name))
        if p.is_file():
            if p.name in PACKAGE_MANAGER_FILES or (p.name.startswith("requirements") and p.suffix == ".txt"):
                problems.append("%s: package-manager config" % rel)
            if p.name in (".mcp.json", "hooks.json"):
                problems.append("%s: no MCP servers or hooks" % rel)
    manifest = plugin / ".claude-plugin" / "plugin.json"
    if manifest.is_file():
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for key in ("hooks", "mcpServers", "lspServers"):
            if key in data:
                problems.append("plugin.json declares %s" % key)
    return problems


def file_problems(plugin):
    files = _files(plugin)
    problems = []
    if len(files) > MAX_FILES:
        problems.append("%d files, at most %d" % (len(files), MAX_FILES))
    for p in files:
        rel = p.relative_to(plugin).as_posix()
        suffix = p.suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            problems.append("%s: file type %s isn't allowed" % (rel, p.suffix or "(none)"))
            continue
        if suffix in IMAGE_SUFFIXES:
            continue
        if p.stat().st_size > MAX_TEXT_BYTES:
            problems.append("%s: %d bytes, over 256 KiB" % (rel, p.stat().st_size))
        if CLAUDE_VAR.search(p.read_text(encoding="utf-8", errors="replace")):
            problems.append("%s: names a ${CLAUDE_*} variable" % rel)
    return problems


def frontmatter_lines(text):
    """The lines between a SKILL.md's opening and closing `---`; None without a closed block. The text is split at a
    newline and nowhere else. str.splitlines() also ends a line at a carriage return, U+0085, U+2028, U+2029 and the
    C0 separators, where a reader that ends lines only at a newline (a line-anchored regex, a YAML 1.2 parser) reads
    on, so a `---` after one of them would end the block here but not there; frontmatter_read refuses a line holding
    one. Only a line that is exactly `---`, between two newlines, opens or closes the block. That is defence in depth,
    not a gap Claude Code had: its own reader ends the block at the first `---` anywhere, so its block is never longer
    than this one, and since frontmatter_read refuses a `---` inside the block, every line it parses is a whole line
    read here. A reader that ends the block only at a `---` line can read `   ---` under a key as more of its value
    and the next line as a key, so a line that only strips to `---` (`   ---`, `--- `) stays a line of the block,
    which frontmatter_read refuses."""
    lines = text.split("\n")
    if lines[0] != "---":
        return None
    for i, line in enumerate(lines[1:], start=1):
        if line == "---":
            return lines[1:i]
    return None


# A key as these checks read one: at the line's start, written plainly (letters, digits, `_` and `-`), the colon
# right after it, then a space or the line's end.
KEY_LINE = re.compile(r"([A-Za-z0-9_-]+):(?: (.*))?\Z")
BLANK_LINE = re.compile(r" *\Z")
# YAML indents with spaces only: a tab before a line's first other character makes it no continuation.
TAB_INDENT = re.compile(r" *\t")
FRONTMATTER_LINE = ("frontmatter line %d isn't a key (name:, description:, license:, compatibility:) at the line's "
                    "start, an indented continuation of one, or blank: %r")
FRONTMATTER_SPLIT = ("frontmatter line %d holds --- or a line break other than a newline, where a reader may end the "
                     "block or the line: %r")
FRONTMATTER_VALUE = "frontmatter %s on line %d isn't text on its key's line (plain, quoted, or a | or > block): %r"
FRONTMATTER_TWICE = "frontmatter key %r is given more than once"
# Lines naming the key allowed-tools that a plain `key:` match passes over: the key in double and in single quotes,
# a space before the colon, a flow mapping, a tab before the colon. The tests plant each one.
OTHER_KEY_SPELLINGS = ('"allowed-tools": Bash', "'allowed-tools': Bash", "allowed-tools : Bash",
                       "{allowed-tools: Bash}", "allowed-tools\t: Bash")
# What str.splitlines() ends a line at besides the newline, built with chr() so that no escape is typed: a carriage
# return, a vertical tab, a form feed, the file, group and record separators, next line, line and paragraph
# separators.
OTHER_LINE_BREAKS = frozenset(chr(c) for c in (0x0d, 0x0b, 0x0c, 0x1c, 0x1d, 0x1e, 0x85, 0x2028, 0x2029))
# A name or description is text written on its key's line: plain, in single or double quotes, or a block scalar
# header (`|` or `>`, with an optional chomping and indentation indicator) whose text follows on indented lines,
# each indented at least as far as the indicator or the first of them says, and no blank line before the first
# longer than that (YAML ends the block at a line indented less, and refuses a longer leading blank line).
BLOCK_HEADER = re.compile(r"[|>](?:[-+]?([1-9])?|([1-9])[-+])[ \t]*\Z")
# A quoted one is one quoted string and nothing after it: double quotes with no escape in them, or single quotes
# with a quote inside doubled. An unclosed quote is a parse error, which loses the whole frontmatter.
QUOTED = re.compile(r'"[^"\\]*"\Z' "|" r"'(?:[^']|'')*'\Z")
# A plain one can't start with what makes it something else or a parse error: a flow mapping or sequence or their
# ends, a comma, an anchor, an alias, a tag, a directive or reserved character, a comment (the value is then empty),
# or a list entry, complex key or value mark (`-`, `?`, `:` before a space or the line's end).
NOT_PLAIN_START = re.compile(r"[{}\[\],&*!%@`#]|[-?:](?:[ \t]|\Z)")
# Nor hold, on any of its lines, a colon before a space or the line's end (a mapping, which a plain value can't
# hold) or a `#` after a space (a comment, which cuts the value short).
PLAIN_STOP = re.compile(r":(?:[ \t]|\Z)|[ \t]#")
# Plain text a YAML reader resolves to something other than a string: null, a bool (with YAML 1.1's yes, no, on
# and off), a number in any base or with sexagesimal parts, infinity, not-a-number, or a date or time.
NOT_TEXT = re.compile(r"(?i:~|null|true|false|yes|no|on|off|[-+]?\.(?:inf|nan)|[-+]?0[box][0-9a-f_]+)\Z"
                      r"|[-+0-9.:_]+(?:[eE][-+]?[0-9]+)?\Z"
                      r"|[0-9]{4}-[0-9][0-9]?-[0-9][0-9]?(?:(?:[Tt]|[ \t]+)[0-9][0-9]?:[0-9][0-9]:[0-9][0-9].*)?\Z")


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def _is_text(first, more, value):
    """Whether a name or description, `first` on its key's line and `more` the lines after it in its entry, as
    written (blank ones too), with `value` the two joined, is text as written."""
    content = [line for line in more if line.strip()]
    if not first:
        return not content                 # empty, or begun on the next line, where a mapping or a list can start
    if first[0] in "|>":
        m = BLOCK_HEADER.match(first)
        if m is None or not content:
            return m is not None
        n = int(m.group(1) or m.group(2) or _indent(content[0]))
        lead = more[:more.index(content[0])]
        return all(_indent(line) >= n for line in content) and all(len(line) <= n for line in lead)
    if first[0] in ('"', "'"):
        return QUOTED.match(value) is not None
    return (NOT_PLAIN_START.match(first) is None and NOT_TEXT.match(value) is None
            and not any(PLAIN_STOP.search(" " + line) for line in [first] + content))


def frontmatter_read(lines):
    """(keys, problems) for a frontmatter block's lines, read so that it fails closed. Each line is a key (KEY_LINE:
    the key and the rest of its line), an indented continuation of the entry above it (it starts with a space and
    has no tab before its first other character), or blank (spaces only). Any other line is a problem: a quoted
    key, a space or a tab before the colon, a flow mapping, a sequence, a comment, a line indented with a tab or
    blank but for one, an indented line with no entry above it, a line that only looks like a `---`. So is a line
    holding `---` or a line break other than a newline (OTHER_LINE_BREAKS), a key given twice, and a value of
    one of FRONTMATTER_KEYS that isn't text on its key's line (_is_text). A key's value is its whole entry, the continuation
    lines stripped and joined by a space (a block header's own line left out), so a length is measured on all of
    it. These checks read no YAML, so a line they can't place is refused, not passed
    over. Keys other than FRONTMATTER_KEYS are left to skill_problems, which refuses each by name."""
    problems, entries, current, above = [], [], None, False
    for n, line in enumerate(lines, start=2):              # the file's line 1 is the opening `---`
        if BLANK_LINE.match(line):
            if current is not None:
                current[3].append(line)                    # kept for a block's indentation
            continue
        if line.startswith(" ") and above:
            placed = TAB_INDENT.match(line) is None
            if placed and current is not None:             # part of the entry above, refused already if it was
                current[3].append(line)
        else:
            m = KEY_LINE.match(line)
            placed = m is not None
            current = [m.group(1), n, (m.group(2) or "").strip(), []] if placed else None
            if placed:
                entries.append(current)
        above = True
        if not placed:
            problems.append(FRONTMATTER_LINE % (n, line[:60]))
        elif "---" in line or not OTHER_LINE_BREAKS.isdisjoint(line):
            problems.append(FRONTMATTER_SPLIT % (n, line[:60]))
    keys = {}
    for key, n, first, more in entries:
        if key in keys:
            problems.append(FRONTMATTER_TWICE % key)
        parts = [line.strip() for line in more if line.strip()]
        value = " ".join(parts if BLOCK_HEADER.match(first) else [first] + parts).strip()
        if key in FRONTMATTER_KEYS and not _is_text(first, more, value):
            problems.append(FRONTMATTER_VALUE % (key, n, first[:60]))
        keys[key] = value
    return keys, problems


def frontmatter(text):
    lines = frontmatter_lines(text)
    return None if lines is None else frontmatter_read(lines)[0]


def skill_problems(skill):
    text = skill.read_bytes().decode("utf-8")              # as written: a carriage return stays, to be refused
    lines = frontmatter_lines(text)
    if lines is None:
        return ["SKILL.md has no frontmatter block"]
    fm, unread = frontmatter_read(lines)
    problems = ["frontmatter key %r isn't allowed" % k for k in sorted(set(fm) - FRONTMATTER_KEYS)] + unread
    for k in ("name", "description"):
        if not fm.get(k, "").strip():
            problems.append("frontmatter has no %s" % k)
    block = "\n".join(lines)
    for tool in QUESTION_TOOLS:
        if re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % tool, block):
            problems.append("frontmatter grants %s; a search never asks" % tool)
    desc = fm.get("description", "").strip().strip('"')
    if len(desc) > 1024:
        problems.append("the description is %d characters, at most 1024" % len(desc))
    if "license" in fm and fm["license"].strip().strip('"') != "MIT":
        problems.append("the license is %r; the repository's is MIT" % fm["license"])
    compat = fm.get("compatibility", "").strip().strip('"')
    if "compatibility" in fm and not 1 <= len(compat) <= 500:
        problems.append("the compatibility is %d characters, 1 to 500" % len(compat))
    return problems


def manifest_problems(manifest, version):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    problems = ["plugin.json has no %s" % k for k in MANIFEST_FIELDS if not data.get(k)]
    if data.get("name") != "hayfind" or data.get("displayName") != "hayfind":
        problems.append("plugin.json's name and displayName must be 'hayfind'")
    if data.get("version") and data["version"] != version:
        problems.append("plugin.json's version must be the package's, %s" % version)
    author = data.get("author") if isinstance(data.get("author"), dict) else {}
    if author.get("name") != "RazorII" or author.get("url") != "https://github.com/RazorII":
        problems.append("plugin.json's author must be RazorII with its GitHub URL")
    if data.get("license") and data["license"] != "MIT":
        problems.append("plugin.json's license must be MIT")
    for k in ("homepage", "repository"):
        if data.get(k) and data[k] != REPO_URL:
            problems.append("plugin.json's %s must be %s" % (k, REPO_URL))
    if data.get("documentationUrl") and data["documentationUrl"] != REPO_URL + "#readme":
        problems.append("plugin.json's documentationUrl must be the README on GitHub")
    if data.get("privacyPolicyUrl") and data["privacyPolicyUrl"] != REPO_URL + "/blob/main/PRIVACY.md":
        problems.append("plugin.json's privacyPolicyUrl must link PRIVACY.md on main")
    if data.get("keywords") is not None and (not isinstance(data["keywords"], list)
                                             or not all(isinstance(k, str) and k for k in data["keywords"])):
        problems.append("plugin.json's keywords must be a list of words")
    return problems


def readme_problems(readme, version, cmds):
    """`cmds`: the commands the skill runs on its own (runs_alone), which the README must allow in both forms."""
    text = readme.read_text(encoding="utf-8")
    words = len(re.sub(r"```.*?```", " ", text, flags=re.S).split())
    problems = [] if words >= 40 else ["README has %d words outside code blocks, at least 40 needed" % words]
    ex = re.search(r"^## Examples\n(.*?)(?=^## |\Z)", text, flags=re.S | re.M)
    n = len(re.findall(r"^- ", ex.group(1), flags=re.M)) if ex else 0
    if n < 3:
        problems.append("README '## Examples' lists %d prompts, at least 3 needed" % n)
    install = re.search(r"^## Install\n(.*?)(?=^## |\Z)", text, flags=re.S | re.M)
    body = install.group(1) if install else ""
    chat, terminal = body.find("/plugin marketplace add"), body.find("claude plugin marketplace add")
    if chat < 0 or terminal < 0 or chat > terminal:
        problems.append("README '## Install' needs the in-chat form (/plugin …) first, then the terminal form")
    problems += allow_problems(text, cmds, "README")
    return problems + readme_version_problems(text, version, "README")


def readme_version_problems(text, version, name):
    """The README names the hayfind the plugin needs ("hayfind X.Y.Z or newer"): this package's version, no other."""
    needs = {v for v, _ in NAMED_VERSION.findall(text) if v}
    if not needs:
        return ["%s doesn't say which hayfind the plugin needs (\"hayfind X.Y.Z or newer\")" % name]
    return ["%s needs hayfind %s, not the package's %s" % (name, v, version) for v in sorted(needs - {version})]


def runs_alone(skill_text, alone=RUNS_ALONE):
    """The hayfind commands the skill runs on its own: the ones its code gives that are in RUNS_ALONE. A command
    in neither list isn't among them, so it stays on ask until it is decided (classify_problems)."""
    return sorted({c for c, _ in commands(skill_text)} & set(alone))


def classify_problems(skill_text, alone=RUNS_ALONE, ask=STAYS_ON_ASK):
    """Every hayfind command the skill names is decided: in RUNS_ALONE or in STAYS_ON_ASK, not in both."""
    named = sorted({c for c, _ in commands(skill_text)})
    problems = ["the skill names `hayfind %s`: decide whether Claude may run it on its own (RUNS_ALONE, only for a "
                "command that changes neither the index nor the setup) or must ask first (STAYS_ON_ASK)" % c
                for c in named if c not in alone and c not in ask]
    return problems + ["`hayfind %s` is in both RUNS_ALONE and STAYS_ON_ASK" % c for c in sorted(set(alone) & set(ask))]


def narrow_rules(cmds):
    """The rules that let Claude run these commands without asking: one per command in each form."""
    return ["Bash(%s %s:*)" % (form, c) for form in FORMS for c in cmds]


def rules_given(text):
    """The Bash rules the text gives, without the one it warns against."""
    return RULE.findall(text.replace(WARNED_AGAINST, "", 1))


def allow_problems(text, cmds, name):
    """The text gives the rule for each command in both forms."""
    given = set(rules_given(text))
    return ["%s doesn't allow `%s`, which the skill runs" % (name, r) for r in narrow_rules(cmds)
            if r[len("Bash("):-1] not in given]


def blanket(body):
    """A rule that names no subcommand before its first `*` (`hayfind:*`, `hayfind *`, `*`, `hayfind * --json`), so
    it matches every command of the program, or every program."""
    b = body[:-2] + " *" if body.endswith(":*") else body
    return "*" in b and len(b.split("*", 1)[0].split()) < 2


def rule_problems(plugin, cmds):
    """No file in the plugin folder gives a Bash rule but one for a command the skill runs on its own (`cmds`), in
    one of the two forms: no blanket rule, which lets Claude run every hayfind command without asking (`forget`,
    `setup --load`, `profile set-tier` …), no rule for a command that stays on ask, and no bare Bash."""
    problems = []
    for p in _files(plugin):
        if p.suffix.lower() in IMAGE_SUFFIXES:
            continue
        rel = p.relative_to(plugin).as_posix()
        text = p.read_text(encoding="utf-8", errors="replace")
        if rel == "README.md":
            text = text.replace(WARNED_AGAINST, "", 1)
        if BARE_BASH.search(text):
            problems.append("%s: a bare Bash rule lets Claude run any command without asking" % rel)
        bodies = RULE.findall(text)
        if text.count("Bash(") > len(bodies):
            problems.append("%s: a Bash rule these checks can't read (a bracket inside it, or no closing one)" % rel)
        for body in bodies:
            m = NARROW.fullmatch(body)
            if m and m.group(2) in cmds:
                continue
            if m:
                problems.append("%s: `Bash(%s)` allows `hayfind %s`, which stays on ask" % (rel, body, m.group(2)))
            elif blanket(body):
                problems.append("%s: `Bash(%s)` is a blanket rule: it lets Claude run every hayfind command "
                                "without asking" % (rel, body))
            else:
                problems.append("%s: `Bash(%s)` isn't a rule for one command the skill runs "
                                "(`Bash(hayfind <command>:*)`)" % (rel, body))
    return problems


def form_problems(text, name):
    """Every hayfind command in the text's code is written in one of the two forms the rules name, and starts its
    part of the line (the parts Claude Code splits a command into: code.claude.com/docs, Configure permissions,
    Compound commands). Claude Code strips only a few wrappers and known-safe variables before it matches a rule,
    so a variable or a wrapper before hayfind (`VAR=1 hayfind …`, `uvx --from hayfind hayfind …`) can leave the
    command matching no rule."""
    used, problems = set(), []
    for b in code_bits(text):
        for part in SEPARATORS.split(b):
            part = part.strip()
            found = list(HAYFIND_AT.finditer(part))
            used.update(m.group(1) for m in found)
            if found and found[0].start(1) > 0:
                problems.append("%s runs hayfind behind `%s`, where the rules may not match it: start the command "
                                "with `hayfind` or `~/.local/bin/hayfind`" % (name, part[:found[0].start(1)].strip()))
    return problems + ["%s runs hayfind as `%s`, which no rule names: write `hayfind` or `~/.local/bin/hayfind`"
                       % (name, p) for p in sorted(used - set(FORMS))]


def fenced_lines(text):
    out = []
    for block in re.findall(r"^```[^\n]*\n(.*?)^```", text, flags=re.S | re.M):
        out += block.splitlines()
    return out


def wheel_url(version):
    """This release's wheel, as the repository's README installs it."""
    return "https://github.com/RazorII/hayfind/releases/download/v%s/hayfind-%s-py3-none-any.whl" % (version, version)


# The lines that take hayfind from PyPI, each let through as this whole line and in no other form: README.md's for
# Install and Upgrade, and docs/upgrading.md's two for going back, which name another release on purpose.
BY_NAME = "uv tool install --python 3.14 hayfind"
MOVE_TO_PYPI = "uv tool install --force --python 3.14 hayfind"
UPGRADE = "uv tool upgrade hayfind"
GOING_BACK = "uv tool install --force --python 3.14 hayfind==0.1.6"
BACK_TO_017 = "uv tool install --force --python 3.14 hayfind==0.1.7"


def uv_lines(version):
    """Every `uv tool` line README.md and docs/upgrading.md give, the release's file named in full, and there is no
    other in any document."""
    return (BY_NAME, "uv tool install --python 3.14 " + wheel_url(version), MOVE_TO_PYPI, UPGRADE, GOING_BACK,
            BACK_TO_017, "uv tool update-shell", "uv tool uninstall hayfind")


def install_problems(text, version, name):
    """The document (the repository's README; the plugin folder installs nothing) installs hayfind from PyPI by name,
    in the three lines that may, or from this release's wheel: at least one address of the wheel (release.sh wants
    it), every one this version with the tag and the file naming the same one, every other `uv tool install` it
    gives to run on Python 3.14 and from the wheel, with nothing more on the line, and no other way in: not the
    tag's source archive, not the latest release (it moves), and no git+ install (it needs git, which a Mac without
    the developer tools lacks)."""
    problems = []
    pins = WHEEL.findall(text)
    if not pins:
        problems.append("%s has no pinned install" % name)
    for tag, file_version in pins:
        if file_version != tag:
            problems.append("%s's wheel URL names two versions, v%s and %s" % (name, tag, file_version))
        if tag != version:
            problems.append("%s pins the install to v%s, not the package's v%s" % (name, tag, version))
    for tag in ARCHIVE.findall(text):
        problems.append("%s installs v%s from the tag's source archive, not from the release's wheel" % (name, tag))
    if "/releases/latest" in text:
        problems.append("%s installs the latest release, not this one" % name)
    if "git+" in text:
        problems.append("%s has a git+ install" % name)
    lines = [ln.strip() for ln in fenced_lines(text)]
    for line in (GOING_BACK, BACK_TO_017):                # each in its own part, and nowhere else
        if lines.count(line) > 1:
            problems.append("%s gives more than once: %s" % (name, line))
    for line in lines:
        if line.startswith("uv tool install") and line not in (BY_NAME, MOVE_TO_PYPI, GOING_BACK, BACK_TO_017):
            if "--python 3.14" not in line:
                problems.append("%s: an install without --python 3.14: %s" % (name, line))
            if not WHEEL.search(line):
                problems.append("%s: an install that isn't the release's wheel: %s" % (name, line))
            elif WHEEL.sub("WHEEL", line) != "uv tool install --python 3.14 WHEEL":
                problems.append("%s: an install with more than the README's line: %s" % (name, line))
    return problems


def uv_tool_problems(text, version, name):
    """Every `uv tool` line the document gives is one of uv_lines, whole, in a code block, in a span or
    in plain words; the name of a command alone (`uv tool install`) passes."""
    lines = uv_lines(version)
    named = {" ".join(x.split()[:3]) for x in lines}
    given = [b for b in code_bits(text) if re.search(r"\buv\s+tool\s", b)]
    prose = re.sub(r"`[^`\n]+`", " ", re.sub(r"^```[^\n]*\n.*?^```", " ", text, flags=re.S | re.M))
    given += re.findall(r"\buv\s+tool\s+[a-z-]+\s+(?:-|https?:|git\+|\S*hayfind).*", prose)
    given = [re.sub(r"\s+#.*$", "", b).strip() for b in given]
    return ["%s gives a uv line the README doesn't: %s" % (name, b) for b in given if b not in lines and b not in named]


def hosts_between(text, start, end):
    """The hosts the text names in code between the words `start` and the next `end`; None where it hasn't both."""
    m = re.search(re.escape(start) + r"(.*?)" + re.escape(end), text, flags=re.S)
    return set(re.findall(r"`([a-z0-9.-]+\.[a-z]+)`", m.group(1))) if m else None


def skill_version_problems(skill, version):
    """The skill names this version as the one it needs and as the one an older doctor reports, and names no
    other."""
    text = skill.read_text(encoding="utf-8")
    problems = []
    found = NAMED_VERSION.findall(text)
    needs = {v for v, _ in found if v}
    too_old = {v for _, v in found if v}
    if not needs:
        problems.append("SKILL.md doesn't say which hayfind it needs (\"hayfind X.Y.Z or newer\")")
    if not too_old:
        problems.append("SKILL.md doesn't say which version doctor reports is too old (\"older than X.Y.Z\")")
    for v in sorted(needs - {version}):
        problems.append("SKILL.md needs hayfind %s, not the package's %s" % (v, version))
    for v in sorted(too_old - {version}):
        problems.append("SKILL.md calls a version older than %s too old, not the package's %s" % (v, version))
    return problems


def download_problems(plugin):
    """No text file in the plugin folder shows an install or download command, a release-download URL or a
    SHA-256, each named by its file and line."""
    problems = []
    for p in _files(plugin):
        if p.suffix.lower() in IMAGE_SUFFIXES:
            continue
        rel = p.relative_to(plugin).as_posix()
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for what, pattern in (("an install or download command", INSTALL_COMMANDS),
                                  ("a release-download URL", RELEASE_DOWNLOAD), ("a SHA-256", SHA256)):
                for m in pattern.finditer(line):
                    problems.append("%s:%d: %s (%r)" % (rel, n, what, m.group(0)))
    return problems


def approved_problems(text, name):
    """The approved permission paragraph and its JSON block are in the text once, byte for byte."""
    n = text.count(APPROVED_PERMISSIONS)
    if n == 1:
        return []
    return ["%s holds the approved permission paragraph and its JSON block %d times, not once byte for byte"
            % (name, n)]


def venv_python_problems(text, name):
    """The text names the exact Python setup makes the model environment on, as `a Python X.Y.Z that uv manages`."""
    want = "a Python %s that uv manages" % setup.VENV_PYTHON_VERSION
    return [] if want in text else ["%s doesn't say `%s`, the Python setup's venv runs on" % (name, want)]


def section(text, title):
    m = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(title), text, flags=re.S | re.M)
    return m.group(1) if m else ""


def requirement_problems(readme, tools):
    """Every tool doctor fails without is named in the README's Requirements. Installing it is the repository
    README's, since the plugin installs nothing."""
    req = section(readme.read_text(encoding="utf-8"), "Requirements")
    return ["README '## Requirements' doesn't name %s, which doctor fails without" % tool
            for tool in tools if tool not in req]


def host_problems(readme, hosts):
    """Every host installing and setting up hayfind reaches is named in the README's list of what it connects to."""
    body = section(readme.read_text(encoding="utf-8"), "What the plugin runs and connects to")
    named = set(re.findall(r"`([a-z0-9.-]+\.[a-z]+)`", body))
    return ["README doesn't list the host %s among what installing reaches" % h for h in hosts if h not in named]


def _subparsers(parser):
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            return a
    return None


PASS_THROUGH = {"report": ("--min-found", "--include-inferred", "--json", "--mail-once", "--pdf")}


def code_bits(text):
    """The text's code: every line of a fenced block and every inline `span`."""
    out = []
    for block in re.findall(r"^```[^\n]*\n(.*?)^```", text, flags=re.S | re.M):
        out += block.splitlines()
    prose = re.sub(r"^```[^\n]*\n.*?^```", " ", text, flags=re.S | re.M)
    return out + re.findall(r"`([^`\n]+)`", prose)


def commands(text):
    """[(command, the rest of the line)] for every hayfind command the text's code gives."""
    return [m.groups() for m in (COMMAND.match(b) for b in code_bits(text)) if m]


def command_problems(text, parser):
    """Every `hayfind <command> [options]` in the text's code names a command the parser has, and every option it
    gives is one of that command's (report's options are its own module's)."""
    sub = _subparsers(parser)
    problems = []
    for cmd, rest in commands(text):
        if cmd in PASS_THROUGH:
            known = set(PASS_THROUGH[cmd])
        elif cmd in sub.choices:
            known = {o for a in sub.choices[cmd]._actions for o in a.option_strings}
        else:
            problems.append("`hayfind %s`: no such command" % cmd)
            continue
        for opt in re.findall(r"(?<![\w-])(--?[a-z][a-z-]*)", rest):
            if opt not in known:
                problems.append("`hayfind %s`: no option %s" % (cmd, opt))
    return problems


def planted_plugin():
    p = Path(tempfile.mkdtemp(prefix="hf-pl-", dir="/tmp")) / "claude-plugin"
    (p / ".claude-plugin").mkdir(parents=True)
    (p / ".claude-plugin" / "plugin.json").write_text('{"name": "example"}', encoding="utf-8")
    (p / "skills" / "example").mkdir(parents=True)
    (p / "skills" / "example" / "SKILL.md").write_text("---\nname: example\ndescription: Does a thing.\n---\nBody.\n",
                                                       encoding="utf-8")
    return p


class PluginChecks(object):
    def setUp(self):
        if not WORK_TREE:
            self.skipTest("a deploy carries no plugin folder")

    def plant(self):
        p = planted_plugin()
        self.addCleanup(shutil.rmtree, str(p.parent), True)
        return p

    # --- the real plugin folder

    def test_the_folder_holds_only_what_the_directory_takes(self):
        self.assertEqual(structure_problems(PLUGIN), [])
        self.assertEqual(file_problems(PLUGIN), [])
        self.assertEqual(sorted(p.relative_to(PLUGIN).as_posix() for p in _files(PLUGIN) if p.suffix != ".png"),
                         [".claude-plugin/plugin.json", "README.md", "skills/hayfind/SKILL.md"])

    def test_the_manifest(self):
        self.assertEqual(manifest_problems(MANIFEST, hayfind.__version__), [])

    def test_the_skill_frontmatter(self):
        self.assertEqual(skill_problems(SKILL), [])
        fm = frontmatter(SKILL.read_text(encoding="utf-8"))
        self.assertEqual(fm["name"].strip(), "hayfind")
        self.assertEqual(fm["license"], "MIT")
        self.assertIn("Apple silicon", fm["compatibility"])
        self.assertNotIn("allowed-tools", fm)

    def test_the_readme(self):
        cmds = runs_alone(SKILL.read_text(encoding="utf-8"))
        self.assertEqual(readme_problems(README, hayfind.__version__, cmds), [])

    def test_the_plugin_allows_only_the_commands_the_skill_runs_on_its_own(self):
        skill, readme = SKILL.read_text(encoding="utf-8"), README.read_text(encoding="utf-8")
        cmds = runs_alone(skill)
        self.assertEqual(classify_problems(skill), [])                  # every command the skill names is decided
        named = {c for c, _ in commands(skill)}
        self.assertEqual(sorted(set(RUNS_ALONE) - named), [])           # nothing decided that the skill dropped
        self.assertEqual(sorted(set(STAYS_ON_ASK) - named), [])
        self.assertEqual(cmds, sorted(RUNS_ALONE))
        self.assertTrue({"doctor", "search", "show", "mark", "history"} <= set(cmds), cmds)
        self.assertEqual(rule_problems(PLUGIN, cmds), [])
        self.assertEqual(allow_problems(readme, cmds, "README"), [])
        self.assertEqual(sorted(set(rules_given(readme))), sorted(r[len("Bash("):-1] for r in narrow_rules(cmds)))
        self.assertIn("Every other hayfind command stays on ask, so in Claude Code's default permission mode", readme)
        self.assertEqual(form_problems(skill, "SKILL.md"), [])

    def test_putting_a_blanket_rule_back_fails(self):
        copy = Path(tempfile.mkdtemp(prefix="hf-pl-", dir="/tmp")) / "claude-plugin"
        self.addCleanup(shutil.rmtree, str(copy.parent), True)
        shutil.copytree(str(PLUGIN), str(copy))
        cmds = runs_alone(SKILL.read_text(encoding="utf-8"))
        readme = copy / "README.md"
        text = readme.read_text(encoding="utf-8")
        readme.write_text(text + "\nOr allow both forms, `Bash(hayfind:*)` and `Bash(~/.local/bin/hayfind:*)`.\n",
                          encoding="utf-8")
        self.assertEqual(rule_problems(copy, cmds), [
            "README.md: `Bash(hayfind:*)` is a blanket rule: it lets Claude run every hayfind command without asking",
            "README.md: `Bash(~/.local/bin/hayfind:*)` is a blanket rule: it lets Claude run every hayfind command "
            "without asking"])
        readme.write_text(re.sub(r"^\s*\"Bash\(.*\n", "", text, flags=re.M), encoding="utf-8")   # the rules gone
        missing = readme_problems(readme, hayfind.__version__, cmds)
        self.assertEqual(len(missing), 2 * len(cmds), missing)
        self.assertEqual(missing[0], "README doesn't allow `Bash(hayfind %s:*)`, which the skill runs" % cmds[0])

    def test_the_plugin_installs_nothing_and_names_this_release(self):
        self.assertEqual(download_problems(PLUGIN), [])
        self.assertEqual(skill_version_problems(SKILL, hayfind.__version__), [])
        skill = SKILL.read_text(encoding="utf-8")
        self.assertIn("hayfind %s or newer" % hayfind.__version__, skill)
        self.assertIn("the `version` in doctor's answer is older than %s" % hayfind.__version__, skill)
        # missing or too old: the skill points to the README's Install section and stops
        self.assertIn("This plugin doesn't install hayfind.", skill)
        self.assertIn("point them to the install instructions at %s#install, and stop." % REPO_URL, skill)
        self.assertEqual(fenced_lines(skill), ['hayfind search "<question>" --json --initiator <owner|claude>'])

    def test_the_skill_says_what_to_do_with_an_old_hayfind(self):
        skill = SKILL.read_text(encoding="utf-8")
        for word in ("invalid choice", "unrecognized arguments"):     # how an older hayfind refuses what it lacks
            self.assertIn(word, skill)

    def test_the_readme_names_what_doctor_needs_and_every_host(self):
        failing = [name for name, _, level, _ in doctor.TOOLS if level == "fail"]
        self.assertEqual(failing, ["betterleaks", "gitleaks"])              # one of them is enough (scanner.pick)
        failing.remove("gitleaks")
        self.assertEqual(requirement_problems(README, failing), [])
        self.assertEqual(host_problems(README, INSTALL_HOSTS), [])

    def test_the_readme_points_to_the_install_and_names_no_host_only_the_archive_needed(self):
        text = README.read_text(encoding="utf-8")
        self.assertEqual(readme_version_problems(text, hayfind.__version__, "README"), [])
        self.assertIn("hayfind %s or newer, installed and set up on that Mac as [its README says](%s#install). "
                      "The plugin doesn't install it." % (hayfind.__version__, REPO_URL), text)
        self.assertEqual([ln for ln in fenced_lines(text) if "hayfind" in ln and "plugin" not in ln
                          and "Bash(" not in ln], [])          # no hayfind command to paste, only the plugin's
        self.assertNotIn("codeload.github.com", text)          # the archive's download host
        self.assertNotIn("build backend", text)                # the archive's build, from PyPI

    def test_the_readme_names_the_exact_python_setups_venv_runs_on(self):
        self.assertEqual(venv_python_problems(README.read_text(encoding="utf-8"), "README"), [])
        self.assertEqual(setup.VENV_PYTHON_VERSION.count("."), 2)

    def test_the_readme_holds_the_approved_permission_paragraph_byte_for_byte(self):
        self.assertEqual(hashlib.sha256(APPROVED_PERMISSIONS.encode("utf-8")).hexdigest(), APPROVED_SHA256)
        self.assertEqual(approved_problems(README.read_text(encoding="utf-8"), "README"), [])
        self.assertEqual(sorted(set(rules_given(APPROVED_PERMISSIONS))),                # the rules it gives are the
                         sorted(r[len("Bash("):-1] for r in narrow_rules(sorted(RUNS_ALONE))))  # narrow ones

    def test_the_skill_asks_as_the_owner_by_a_fixed_word(self):
        skill = SKILL.read_text(encoding="utf-8")
        self.assertIn("`--initiator owner`", skill)
        self.assertNotIn("history --limit 1", skill)                    # it never reads the log to learn a name

    def test_every_command_the_plugin_names_is_one_the_command_line_has(self):
        parser = cli.parser({})
        for f in (SKILL, README):
            text = f.read_text(encoding="utf-8")
            self.assertEqual(command_problems(text, parser), [], f.name)
        named = {c for c, _ in commands(SKILL.read_text(encoding="utf-8"))}
        self.assertTrue({"doctor", "search", "show", "mark", "history"} <= named, named)

    def test_the_skill_runs_hayfind_in_both_forms_the_readme_allows(self):
        skill = SKILL.read_text(encoding="utf-8")
        self.assertIn("`hayfind doctor --json`", skill)
        self.assertIn("`~/.local/bin/hayfind doctor --json`", skill)

    # --- the rules catch what they're for

    def test_a_clean_planted_folder_passes(self):
        p = self.plant()
        self.assertEqual((structure_problems(p), file_problems(p)), ([], []))
        self.assertEqual(skill_problems(p / "skills" / "example" / "SKILL.md"), [])

    def test_structure_rules_catch_plants(self):
        for plant in ("bin/run", "hooks/x.md", ".mcp.json", "uv.toml", ".npmrc", "skills/example/package.json",
                      "requirements-dev.txt"):
            p = self.plant()
            (p / plant).parent.mkdir(parents=True, exist_ok=True)
            (p / plant).write_text("x", encoding="utf-8")
            self.assertTrue(structure_problems(p), plant)
        p = self.plant()
        (p / ".claude-plugin" / "plugin.json").write_text('{"name": "example", "mcpServers": {}}', encoding="utf-8")
        self.assertEqual(structure_problems(p), ["plugin.json declares mcpServers"])

    def test_file_rules_catch_types_sizes_and_variables(self):
        p = self.plant()
        (p / "tool.py").write_text("print()", encoding="utf-8")
        (p / "big.md").write_text("x" * (MAX_TEXT_BYTES + 1), encoding="utf-8")
        (p / "uses.md").write_text("run ${CLAUDE_PLUGIN_ROOT}/x", encoding="utf-8")
        (p / "icon.png").write_bytes(b"\x89PNG" + b"\0" * (MAX_TEXT_BYTES + 10))
        found = " | ".join(file_problems(p))
        for want in ("tool.py: file type .py", "big.md", "uses.md: names a"):
            self.assertIn(want, found)
        self.assertNotIn("icon.png", found)

    def test_frontmatter_rules(self):
        p = self.plant()
        skill = p / "SKILL.md"
        cases = [("---\nname: x\ndescription: y\nlicense: MIT\nhooks: []\n---\n",
                  ["frontmatter key 'hooks' isn't allowed"]),
                 ('---\nname: x\ndescription: y\nlicense: MIT\ncompatibility: "Needs a Mac."\n---\n', []),
                 ("---\nname: x\ndescription: y\nlicense: Apache-2.0\n---\n",
                  ["the license is 'Apache-2.0'; the repository's is MIT"]),
                 ("---\nname: x\ndescription: y\ncompatibility: " + "z" * 501 + "\n---\n",
                  ["the compatibility is 501 characters, 1 to 500"]),
                 ("---\nname: x\ndescription: y\ncompatibility: " + "z" * 500 + "\n---\n", []),
                 ("---\nname: x\ndescription: y\ncompatibility:\n---\n", ["the compatibility is 0 characters, 1 to 500"]),
                 ("---\nname: x\ndescription: y\ncompatibility: [macOS]\n---\n",
                  [FRONTMATTER_VALUE % ("compatibility", 4, "[macOS]")]),
                 ("---\nname: x\ndescription: y\nmetadata:\n  a: b\n---\n", ["frontmatter key 'metadata' isn't allowed"]),
                 ("no frontmatter\n", ["SKILL.md has no frontmatter block"]),
                 ("---\nname: x\n---\n", ["frontmatter has no description"]),
                 ("---\nname: x\ndescription: y\n---\nBody.\n", []),
                 ("---\nname: x\ndescription: y\n", ["SKILL.md has no frontmatter block"]),
                 ("---\nname: x\ndescription: " + "y" * 1025 + "\n---\n",
                  ["the description is 1025 characters, at most 1024"]),
                 ("---\nname: x\ndescription: y\nallowed-tools: Bash, AskUserQuestion\n---\n",
                  ["frontmatter key 'allowed-tools' isn't allowed",
                   "frontmatter grants AskUserQuestion; a search never asks"])]
        for text, want in cases:
            skill.write_text(text, encoding="utf-8")
            self.assertEqual(skill_problems(skill), want, text[:40])

    def test_no_other_key_gets_past_the_frontmatter(self):
        skill = self.plant() / "SKILL.md"
        head, tail = "---\nname: x\ndescription: y\n", "---\nBody.\n"
        for extra in OTHER_KEY_SPELLINGS + (
                "allowed-tools:Bash", "- allowed-tools: Bash", "? allowed-tools", ": Bash", "# allowed-tools: Bash",
                "\tallowed-tools: Bash",                  # a tab doesn't indent YAML, so it continues nothing
                "...", "--- ", chr(160) + "---",          # lines that only look like an end
                chr(160)):                                # no space or tab, so not blank
            skill.write_text(head + extra + "\n" + tail, encoding="utf-8")
            self.assertEqual(skill_problems(skill), [FRONTMATTER_LINE % (4, extra)], repr(extra))
        key = "frontmatter key 'allowed-tools' isn't allowed"
        length, long = "the description is %d characters, at most 1024", "w" * 1100
        split = "  x" + chr(0x85) + "allowed-tools: Bash"
        cases = [("---\n  allowed-tools: Bash\nname: x\ndescription: y\n---\n",       # indented, no entry above
                  [FRONTMATTER_LINE % (2, "  allowed-tools: Bash")]),
                 (head + "   ---\nallowed-tools: Bash\n" + tail, [key, FRONTMATTER_SPLIT % (4, "   ---")]),
                 (head + "--- \nallowed-tools: Bash\n" + tail, [key, FRONTMATTER_LINE % (4, "--- ")]),
                 (head + "allowed-tools:\n  - Bash\n" + tail, [key]),
                 (head + '"allowed-tools":\n  - Bash\n' + tail, [FRONTMATTER_LINE % (4, '"allowed-tools":')]),
                 (head + "--- \n", ["SKILL.md has no frontmatter block"]),         # no line that is exactly ---
                 ("--- \nname: x\ndescription: y\n---\n", ["SKILL.md has no frontmatter block"]),
                 ("---\r\nname: x\r\ndescription: y\r\n---\r\n", ["SKILL.md has no frontmatter block"]),
                 ("---\nname: x---\ndescription: y\n---\n", [FRONTMATTER_SPLIT % (2, "name: x---")]),
                 (head + split + "\n" + tail,                                   # and a `: ` in plain text
                  [FRONTMATTER_SPLIT % (4, split), FRONTMATTER_VALUE % ("description", 3, "y")]),
                 # a name or description that isn't text: a flow list, an anchor over a nested key, one begun on the
                 # next line, where a mapping can start
                 ("---\nname: [a, b]\ndescription: y\n---\n", [FRONTMATTER_VALUE % ("name", 2, "[a, b]")]),
                 ("---\nname: x\ndescription: &a\n  allowed-tools: Bash\n---\n",
                  [FRONTMATTER_VALUE % ("description", 3, "&a")]),
                 ("---\nname: x\ndescription:\n  allowed-tools: Bash\n---\n",
                  [FRONTMATTER_VALUE % ("description", 3, "")]),
                 ("---\nname: x\ndescription:\n  y\n---\n", [FRONTMATTER_VALUE % ("description", 3, "")]),
                 ("---\nname: x\ndescription: y\n  a: b\n---\n", [FRONTMATTER_VALUE % ("description", 3, "y")]),
                 ("---\nname: x\ndescription: y\n  # c\n  z\n---\n", [FRONTMATTER_VALUE % ("description", 3, "y")]),
                 # the whole description counts, over all its lines, and there is one
                 ("---\nname: x\ndescription: >\n  " + long + "\n---\n", [length % 1100]),
                 ("---\nname: x\ndescription: y\n  " + long + "\n---\n", [length % 1102]),
                 (head + "description: " + long + "\n" + tail, [FRONTMATTER_TWICE % "description", length % 1100]),
                 ("---\nname: x\ndescription: " + long + "\ndescription: y\n" + tail,
                  [FRONTMATTER_TWICE % "description"]),
                 ("---\nname: x\ndescription: >\n---\n", ["frontmatter has no description"]),
                 # a tab on a blank line, a block line indented less than the block, a long leading blank line
                 (head + " \t\n" + tail, [FRONTMATTER_LINE % (4, " \t")]),
                 (head + "\t\n" + tail, [FRONTMATTER_LINE % (4, "\t")]),
                 ("---\nname: x\ndescription: >\n  text\n more\n---\n", [FRONTMATTER_VALUE % ("description", 3, ">")]),
                 ("---\nname: x\ndescription: |\n    \n  text\n---\n", [FRONTMATTER_VALUE % ("description", 3, "|")]),
                 ("---\nname: x\ndescription: >2\n text\n---\n", [FRONTMATTER_VALUE % ("description", 3, ">2")]),
                 # text, as written
                 ("---\nname: x\ndescription: >\n  A folded\n  description.\n\n---\n", []),
                 ("---\nname: x\n\ndescription: y\n  on two lines\n  \n---\nBody.\n", []),
                 ("---\nname: x\ndescription: |\n \n  Kept.\n---\n", []),
                 ("---\nname: x\ndescription: >2\n   Kept,\n  and more.\n---\n", []),
                 ("---\nname: x\ndescription: |-\n  Kept.\n---\n", []),
                 ("---\nname: x\ndescription: >2\n  Kept.\n---\n", []),
                 ('---\nname: x\ndescription: "true"\n---\n', []),
                 ("---\nname: x\ndescription: Yes, it does.\n---\n", []),
                 ('---\nname: x\ndescription: "Two\n  lines."\n---\n', []),
                 ("---\nname: x\ndescription: 'It''s kept.'\n---\n", []),
                 ("---\nname: x\ndescription: -kept\n---\n", []),
                 ("---\nname: x\ndescription: 2026-11-20 notes\n---\n", [])]
        for text, want in cases:
            skill.write_text(text, encoding="utf-8")
            self.assertEqual(skill_problems(skill), want, repr(text))
        for v in ("{allowed-tools: Bash}", "[Bash]", "&a", "*a", "!!map", "%x", "@x", "`x`", "# allowed-tools", ">x",
                  "| #", "true", "No", "null", "~", "1024", "1:20", "0x1F", "-.inf", "1e3", "2026-11-20", "- a", "? a",
                  ": a", ",a", "]", "a: b", "Note:", "a #c", '"abc', '"a" # c', '"a' + chr(92) + '"b"', "'it's'"):
            skill.write_text("---\nname: x\ndescription: " + v + "\n---\n", encoding="utf-8")
            self.assertEqual(skill_problems(skill), [FRONTMATTER_VALUE % ("description", 3, v)], repr(v))
        for c in (0x0d, 0x0b, 0x0c, 0x1c, 0x1d, 0x1e, 0x85, 0x2028, 0x2029):    # a --- after a break a reader skips
            line = "description: y" + chr(c) + "---"
            skill.write_text("---\nname: x\n" + line + "\nallowed-tools: Bash\n" + tail, encoding="utf-8")
            self.assertEqual(skill_problems(skill), [key, FRONTMATTER_SPLIT % (3, line)], hex(c))

    def test_the_skill_with_another_key_in_any_spelling_fails(self):
        text = SKILL.read_text(encoding="utf-8")
        opening = "---\nname: hayfind\n"
        self.assertTrue(text.startswith(opening))
        skill = self.plant() / "SKILL.md"
        skill.write_text(text, encoding="utf-8")
        self.assertEqual(skill_problems(skill), [])
        for extra in OTHER_KEY_SPELLINGS:
            skill.write_text(text.replace(opening, opening + extra + "\n", 1), encoding="utf-8")
            self.assertEqual(skill_problems(skill), [FRONTMATTER_LINE % (3, extra)], repr(extra))
        for extra in ("allowed-tools: Bash", "allowed-tools: [Bash]", "allowed-tools:\n  - Bash"):
            skill.write_text(text.replace(opening, opening + extra + "\n", 1), encoding="utf-8")
            self.assertEqual(skill_problems(skill), ["frontmatter key 'allowed-tools' isn't allowed"], repr(extra))

    def test_manifest_rules(self):
        p = self.plant()
        m = p / "m.json"
        good = {"name": "hayfind", "displayName": "hayfind", "version": "1.2.3", "description": "d",
                "author": {"name": "RazorII", "url": "https://github.com/RazorII"}, "homepage": REPO_URL,
                "repository": REPO_URL, "documentationUrl": REPO_URL + "#readme", "license": "MIT",
                "keywords": ["search"], "privacyPolicyUrl": REPO_URL + "/blob/main/PRIVACY.md"}
        m.write_text(json.dumps(good), encoding="utf-8")
        self.assertEqual(manifest_problems(m, "1.2.3"), [])
        m.write_text(json.dumps(dict(good, author={"name": "Someone"}, license="Apache-2.0", privacyPolicyUrl="",
                                     version="9.9.9", keywords="search")), encoding="utf-8")
        found = manifest_problems(m, "1.2.3")
        for want in ("plugin.json's author must be RazorII with its GitHub URL", "plugin.json's license must be MIT",
                     "plugin.json has no privacyPolicyUrl", "plugin.json's version must be the package's, 1.2.3",
                     "plugin.json's keywords must be a list of words"):
            self.assertIn(want, found)

    def test_readme_rules(self):
        p = self.plant()
        readme = p / "README.md"
        readme.write_text("Short.\n\n```\n" + "word " * 100 + "\n```\n\n## Examples\n\n- one\n- two\n",
                          encoding="utf-8")
        cmds = ("search", "show")
        self.assertEqual(readme_problems(readme, "1.2.3", cmds), [
            "README has 7 words outside code blocks, at least 40 needed",
            "README '## Examples' lists 2 prompts, at least 3 needed",
            "README '## Install' needs the in-chat form (/plugin …) first, then the terminal form",
            "README doesn't allow `Bash(hayfind search:*)`, which the skill runs",
            "README doesn't allow `Bash(hayfind show:*)`, which the skill runs",
            "README doesn't allow `Bash(~/.local/bin/hayfind search:*)`, which the skill runs",
            "README doesn't allow `Bash(~/.local/bin/hayfind show:*)`, which the skill runs",
            "README doesn't say which hayfind the plugin needs (\"hayfind X.Y.Z or newer\")"])
        body = ("word " * 40 + "\n\n## Examples\n\n- a\n- b\n- c\n\n## Install\n\n/plugin marketplace add x\n\n"
                "claude plugin marketplace add x\n\nNeeds hayfind {v} or newer.\n\n"
                "```json\n\"Bash(hayfind search:*)\", \"Bash(hayfind show:*)\",\n"
                "\"Bash(~/.local/bin/hayfind search:*)\", \"Bash(~/.local/bin/hayfind show:*)\"\n```\n")
        readme.write_text(body.replace("{v}", "1.2.3"), encoding="utf-8")
        self.assertEqual(readme_problems(readme, "1.2.3", cmds), [])
        self.assertEqual(readme_problems(readme, "1.2.3", cmds + ("mark",)), [
            "README doesn't allow `Bash(hayfind mark:*)`, which the skill runs",
            "README doesn't allow `Bash(~/.local/bin/hayfind mark:*)`, which the skill runs"])
        readme.write_text(body.replace("{v}", "1.2.2"), encoding="utf-8")
        self.assertEqual(readme_problems(readme, "1.2.3", cmds),
                         ["README needs hayfind 1.2.2, not the package's 1.2.3"])

    def test_permission_rules(self):
        p = self.plant()
        cmds = ("search", "show")
        readme = p / "README.md"
        good = ("`Bash(hayfind search:*)`, `Bash(hayfind show:*)`, `Bash(~/.local/bin/hayfind search:*)` and "
                "`Bash(~/.local/bin/hayfind show:*)`; `Bash(hayfind search *)` is the same rule.\n")
        readme.write_text(good, encoding="utf-8")
        self.assertEqual(rule_problems(p, cmds), [])
        wide = "README.md: `Bash(%s)` is a blanket rule: it lets Claude run every hayfind command without asking"
        for body in ("hayfind:*", "hayfind *", "hayfind*", "~/.local/bin/hayfind:*", "~/.local/bin/hayfind *",
                     "/opt/homebrew/bin/hayfind:*", "*", "hayfind * --json", "hayfind * search"):
            readme.write_text(good + "`Bash(%s)`\n" % body, encoding="utf-8")
            self.assertEqual(rule_problems(p, cmds), [wide % body], body)
        for body, cmd in (("hayfind forget:*", "forget"), ("~/.local/bin/hayfind setup *", "setup"),
                          ("hayfind profile:*", "profile")):
            readme.write_text(good + "`Bash(%s)`\n" % body, encoding="utf-8")
            self.assertEqual(rule_problems(p, cmds),
                             ["README.md: `Bash(%s)` allows `hayfind %s`, which stays on ask" % (body, cmd)], body)
        for body in ("hayfind s*", "hayfind search", "hayfind search --json:*", "uv tool install:*",
                     "hayfind search:* && rm:*"):
            readme.write_text(good + "`Bash(%s)`\n" % body, encoding="utf-8")
            self.assertEqual(rule_problems(p, cmds), ["README.md: `Bash(%s)` isn't a rule for one command the skill "
                                                      "runs (`Bash(hayfind <command>:*)`)" % body], body)
        # the warned-against rule passes in its own words, once and in the README alone
        warned, against = "README.md: `Bash(hayfind config:*)` allows `hayfind config`, which stays on ask", WARNED_AGAINST
        for tail, found in ((against, []), (against + " " + against, [warned]), ("`Bash(hayfind config:*)`", [warned])):
            readme.write_text(good + tail + "\n", encoding="utf-8")
            self.assertEqual(rule_problems(p, cmds), found, tail)
        readme.write_text(good + '```json\n{"permissions": {"allow": ["Bash"]}}\n```\n', encoding="utf-8")
        self.assertEqual(rule_problems(p, cmds), ["README.md: a bare Bash rule lets Claude run any command without "
                                                  "asking"])
        for tail in ("`Bash(hayfind search $(echo forget):*)`", "`Bash(hayfind:*`"):     # a rule the reader can't parse
            readme.write_text(good + tail + "\n", encoding="utf-8")
            self.assertEqual(rule_problems(p, cmds), ["README.md: a Bash rule these checks can't read (a bracket "
                                                      "inside it, or no closing one)"], tail)
        # anywhere in the folder: the skill and the manifest too
        readme.write_text(good, encoding="utf-8")
        skill = p / "skills" / "example" / "SKILL.md"
        skill.write_text(skill.read_text(encoding="utf-8") + "Allow `Bash(hayfind:*)`.\n", encoding="utf-8")
        (p / ".claude-plugin" / "plugin.json").write_text('{"name": "example", "description": "Bash(hayfind *)"}',
                                                           encoding="utf-8")
        self.assertEqual(rule_problems(p, cmds), [
            ".claude-plugin/plugin.json: `Bash(hayfind *)` is a blanket rule: it lets Claude run every hayfind "
            "command without asking",
            "skills/example/SKILL.md: `Bash(hayfind:*)` is a blanket rule: it lets Claude run every hayfind "
            "command without asking"])

    def test_the_skill_commands_and_their_forms(self):
        text = ("Run `hayfind doctor --json`, else `~/.local/bin/hayfind doctor --json`; on a yes, "
                "`hayfind setup --root <folder>`; marks feed `hayfind report`.\n\n```\nhayfind search \"x\" --json\n"
                "uv tool install --python 3.14 "
                "https://github.com/RazorII/hayfind/archive/refs/tags/v1.2.3.tar.gz\n```\n")
        self.assertEqual(runs_alone(text), ["doctor", "search"])
        self.assertEqual(narrow_rules(["doctor"]), ["Bash(hayfind doctor:*)", "Bash(~/.local/bin/hayfind doctor:*)"])
        self.assertEqual(form_problems(text, "SKILL.md"), [])
        self.assertEqual(form_problems("```\n$HOME/.local/bin/hayfind search x\n/opt/homebrew/bin/hayfind show 2\n```\n"
                                       "and `hayfind history`\n", "SKILL.md"), [
            "SKILL.md runs hayfind as `$HOME/.local/bin/hayfind`, which no rule names: write `hayfind` or "
            "`~/.local/bin/hayfind`",
            "SKILL.md runs hayfind as `/opt/homebrew/bin/hayfind`, which no rule names: write `hayfind` or "
            "`~/.local/bin/hayfind`"])

    def test_a_command_the_skill_starts_naming_stays_on_ask_until_decided(self):
        text = ("Run `hayfind doctor --json`; the marks feed `hayfind report`. To drop a document, "
                "`hayfind forget <doc_id>`, on the user's yes.\n")
        self.assertEqual(runs_alone(text), ["doctor"])                   # forget isn't among the commands run alone
        undecided = ("the skill names `hayfind forget`: decide whether Claude may run it on its own (RUNS_ALONE, only "
                     "for a command that changes neither the index nor the setup) or must ask first (STAYS_ON_ASK)")
        self.assertEqual(classify_problems(text), [undecided])
        self.assertEqual(classify_problems(text, ask=dict(STAYS_ON_ASK, forget="it drops a document")), [])
        self.assertEqual(classify_problems(text, alone=dict(RUNS_ALONE, report="x"), ask=dict(STAYS_ON_ASK, forget="x")),
                         ["`hayfind report` is in both RUNS_ALONE and STAYS_ON_ASK"])
        # the real folder with the skill naming forget and the README allowing it: both fail
        copy = Path(tempfile.mkdtemp(prefix="hf-pl-", dir="/tmp")) / "claude-plugin"
        self.addCleanup(shutil.rmtree, str(copy.parent), True)
        shutil.copytree(str(PLUGIN), str(copy))
        skill, readme = copy / "skills" / "hayfind" / "SKILL.md", copy / "README.md"
        skill.write_text(skill.read_text(encoding="utf-8") + "\n## 7. Forget\n\n`hayfind forget <doc_id>` drops a "
                         "document from the index.\n", encoding="utf-8")
        readme.write_text(readme.read_text(encoding="utf-8").replace(
            '"Bash(hayfind doctor:*)",', '"Bash(hayfind doctor:*)", "Bash(hayfind forget:*)",'), encoding="utf-8")
        skill_text = skill.read_text(encoding="utf-8")
        self.assertEqual(classify_problems(skill_text), [undecided])
        self.assertEqual(rule_problems(copy, runs_alone(skill_text)),
                         ["README.md: `Bash(hayfind forget:*)` allows `hayfind forget`, which stays on ask"])

    def test_hayfind_behind_a_variable_or_a_runner(self):
        behind = ("SKILL.md runs hayfind behind `%s`, where the rules may not match it: start the command with "
                  "`hayfind` or `~/.local/bin/hayfind`")
        for text, prefix in (("`HAYFIND_PAGER=0 hayfind history --limit 200`", "HAYFIND_PAGER=0"),
                             ("```\nuvx --from hayfind hayfind search \"<question>\" --json --initiator owner\n```",
                              "uvx --from"),
                             ("`cd ~ && env X=1 hayfind show 3`", "env X=1")):
            self.assertEqual(form_problems(text + "\n", "SKILL.md"), [behind % prefix], text)
        for text in ("`cd ~ && hayfind search x`", "`hayfind search \"is hayfind on\" --json`",
                     "`hayfind doctor --json || ~/.local/bin/hayfind doctor --json`",
                     "`hayfind search x --initiator <owner|claude>`"):
            self.assertEqual(form_problems(text + "\n", "SKILL.md"), [], text)

    def test_version_rules(self):
        p = self.plant()
        skill = p / "SKILL.md"
        good = "Needs hayfind 1.2.3 or newer. A `version` older than 1.2.3 means the same.\n"
        skill.write_text(good, encoding="utf-8")
        self.assertEqual(skill_version_problems(skill, "1.2.3"), [])
        cases = [(good.replace("1.2.3 or newer", "1.2.2 or newer"), ["SKILL.md needs hayfind 1.2.2, not the package's 1.2.3"]),
                 (good.replace("Needs hayfind 1.2.3 or newer. ", ""),
                  ["SKILL.md doesn't say which hayfind it needs (\"hayfind X.Y.Z or newer\")"]),
                 (good.replace("older than 1.2.3", "older than 1.2.2"),
                  ["SKILL.md calls a version older than 1.2.2 too old, not the package's 1.2.3"]),
                 (good.replace(" A `version` older than 1.2.3 means the same.", ""),
                  ["SKILL.md doesn't say which version doctor reports is too old (\"older than X.Y.Z\")"])]
        for text, want in cases:
            skill.write_text(text, encoding="utf-8")
            self.assertEqual(skill_version_problems(skill, "1.2.3"), want, text[-60:])
        self.assertEqual(readme_version_problems("Needs hayfind 1.2.3 or newer.", "1.2.3", "README"), [])
        self.assertEqual(readme_version_problems("Needs hayfind.", "1.2.3", "README"),
                         ["README doesn't say which hayfind the plugin needs (\"hayfind X.Y.Z or newer\")"])
        self.assertEqual(readme_version_problems("hayfind 1.2.2 or newer, or hayfind 1.2.3 or newer", "1.2.3", "README"),
                         ["README needs hayfind 1.2.2, not the package's 1.2.3"])

    def test_the_plugin_folder_refuses_every_install_or_download(self):
        p = self.plant()
        skill = p / "skills" / "example" / "SKILL.md"
        base = skill.read_text(encoding="utf-8")
        self.assertEqual(download_problems(p), [])
        wheel = "https://github.com/RazorII/hayfind/releases/download/v1.2.3/hayfind-1.2.3-py3-none-any.whl"
        sha = "46f4442471ea9f0625343a65ecd94d33a4e5db9bb09e960f5f9b12b3c6e09379"
        commands = [("curl -fsSL -o hayfind.whl x", "curl"), ("wget x", "wget"),
                    ("uv tool install --python 3.14 hayfind.whl", "uv tool install"),
                    ("uv pip install hayfind", "uv pip install"), ("pip install hayfind", "pip install"),
                    ("pip3 install hayfind", "pip3 install"), ("pipx install hayfind", "pipx"),
                    ("uvx hayfind search x", "uvx"), ("uv run hayfind", "uv run"), ("npx hayfind", "npx"),
                    ("brew install gitleaks poppler", "brew install"), ("git clone x", "git clone"),
                    ("certutil -hashfile x", "certutil"), ("Invoke-WebRequest x", "Invoke-WebRequest"),
                    ("iwr x", "iwr"), ("CURL x", "CURL")]
        for line, found in commands:
            skill.write_text(base + "\n```\n" + line + "\n```\n", encoding="utf-8")
            self.assertEqual(download_problems(p),
                             ["skills/example/SKILL.md:8: an install or download command (%r)" % found], line)
        skill.write_text(base + "Get it from <%s>.\n" % wheel, encoding="utf-8")
        self.assertEqual(download_problems(p), ["skills/example/SKILL.md:6: a release-download URL ('releases/download/')"])
        skill.write_text(base + "Its SHA-256 is %s.\n" % sha, encoding="utf-8")
        self.assertEqual(download_problems(p), ["skills/example/SKILL.md:6: a SHA-256 (%r)" % sha])
        # in any text file of the folder, the README and the manifest too; pictures aren't read
        (p / "README.md").write_text("Run `brew install gitleaks`.\n", encoding="utf-8")
        (p / ".claude-plugin" / "plugin.json").write_text('{"name": "example", "description": "curl it"}',
                                                           encoding="utf-8")
        (p / "icon.png").write_bytes(b"\x89PNG curl " + sha.encode("ascii"))
        skill.write_text(base, encoding="utf-8")
        self.assertEqual(download_problems(p), [
            ".claude-plugin/plugin.json:1: an install or download command ('curl')",
            "README.md:1: an install or download command ('brew install')"])
        # plain words about installing pass, and so do the plugin's own install and Apple's installer
        (p / "README.md").write_text(
            "Install hayfind as its README says: https://github.com/RazorII/hayfind#install. The plugin doesn't "
            "install it.\n\n```\n/plugin install hayfind@razorii\nclaude plugin install hayfind@razorii\n```\n\n"
            "The Command Line Tools (`xcode-select --install`). A 63-digit number: %s.\n" % sha[:63], encoding="utf-8")
        (p / ".claude-plugin" / "plugin.json").write_text('{"name": "example"}', encoding="utf-8")
        self.assertEqual(download_problems(p), [])

    def test_approved_permission_and_venv_python_rules(self):
        text = README.read_text(encoding="utf-8")
        at = text.index(APPROVED_PERMISSIONS)
        once = "README holds the approved permission paragraph and its JSON block %d times, not once byte for byte"
        five = at + APPROVED_PERMISSIONS.index("the five commands") + len("the ")
        rule = at + APPROVED_PERMISSIONS.index("hayfind mark:*") + len("hayfind mark")
        for changed in (text[:five] + "F" + text[five + 1:],                          # one byte: f to F
                        text[:rule] + ";" + text[rule + 1:],                          # one byte in a rule
                        text[:at] + text[at:].replace("\n\n```json", "\n```json", 1),  # one byte gone
                        text.replace("change your settings.\n", "change your settings. \n", 1),  # one byte more
                        text.replace(APPROVED_PERMISSIONS, "")):
            self.assertEqual(approved_problems(changed, "README"), [once % 0])
        self.assertEqual(approved_problems(text + "\n" + APPROVED_PERMISSIONS, "README"), [once % 2])
        want = "a Python %s that uv manages" % setup.VENV_PYTHON_VERSION
        self.assertEqual(venv_python_problems(want, "README"), [])
        for other in ("a Python 3.14 that uv manages", "a Python 3.14.7 that uv manages"):
            self.assertEqual(venv_python_problems(text.replace(want, other), "README"),
                             ["README doesn't say `%s`, the Python setup's venv runs on" % want])

    def test_requirement_and_host_rules(self):
        p = self.plant()
        readme = p / "README.md"
        readme.write_text("## Requirements\n\n- uv\n\n## What the plugin runs and connects to\n\n- `pypi.org` and "
                          "`ghcr.io`\n\n## Install\n\nInstall gitleaks and frob as hayfind's README says.\n",
                          encoding="utf-8")
        self.assertEqual(requirement_problems(readme, ["gitleaks", "frob"]), [
            "README '## Requirements' doesn't name gitleaks, which doctor fails without",
            "README '## Requirements' doesn't name frob, which doctor fails without"])
        self.assertEqual(host_problems(readme, ("pypi.org", "ghcr.io", "hf.co")),
                         ["README doesn't list the host hf.co among what installing reaches"])

    def test_command_rules(self):
        parser = cli.parser({})
        self.assertEqual(command_problems("run `hayfind search \"x\" --json -k 3` then `hayfind report --json`",
                                          parser), [])
        self.assertEqual(command_problems("`hayfind serch x` and `hayfind history --since 2026-01-01`", parser),
                         ["`hayfind serch`: no such command", "`hayfind history`: no option --since"])
        self.assertEqual(command_problems("hayfind keeps an index\n\n```\nhayfind show x --chunkk 2\n```\n", parser),
                         ["`hayfind show`: no option --chunkk"])
