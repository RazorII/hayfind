"""_doc_links_checks.py: the public documents' links lead somewhere, no review mark is left in them, and the
contracts count their own amendments. test_s_doc_links (/usr/bin/python3) and test_v_doc_links (the venv) both run
these.

* **Every link resolves.** In every Markdown file the repository carries (README.md, PRIVACY.md, SUPPORT.md and the
  rest, docs/ and the plugin's), each link to a file of this tree names a file that is there, and an anchor names a
  heading of that file. That holds for inline links (``[text](target)``), reference links (``[text][label]`` and
  ``[label][]``, whose label must be defined, and each ``[label]: target`` definition) and HTML ``href`` and
  ``src`` attributes. A heading's anchor is its text as written, code spans and all, slugged as GitHub slugs it
  (lower case, punctuation dropped, spaces as hyphens, a repeated heading numbered).
* **Links to this repository's own pages are held to the tree.** Every ``https://github.com/RazorII/hayfind…``
  and ``https://raw.githubusercontent.com/RazorII/hayfind/…`` URL in the Markdown files (in a link or bare), in the
  issue forms and workflows under .github/, in the plugin's JSON files and in pyproject.toml: ``blob/<ref>/<path>``
  and ``raw/<ref>/<path>`` (and the raw host's ``<ref>/<path>``) name a file of the tree, ``tree/<ref>/<path>`` a
  folder, an anchor on a page a heading of that file, the bare repository page's anchor a heading of README.md
  (``#readme`` is GitHub's own), and ``issues/new?template=<name>`` an issue form under .github/ISSUE_TEMPLATE/.
  Whatever branch or tag a URL names, its path is looked up in this tree.
* **No review mark.** A text is reviewed with marks such as "[to confirm in the acceptance run]", "[to confirm in
  the build: …]" and "[needs your OK]" (any "[needs … OK" with other words between); none of them is part of the
  text, so none may be left in a Markdown file or a .github/ form or workflow the repository carries.
* **The amendments add up.** docs/contracts.md's opening says how many amendments version 1 carries, in words, and
  the list at its end numbers exactly that many, 1 to N in order.

What isn't checked: links inside code (they aren't links), links to other sites and to a release's files (nothing
is fetched), other repository pages (issues, discussions, releases, security), setext headings (a text line
underlined with = or -; the tree writes headings with #), and a link whose text itself holds brackets.

Each rule is also run on made-up text, to show it fails what it is for. stdlib only; runs on /usr/bin/python3 3.9
and on the venv's Python.
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
# A URL of this repository's pages ends at whitespace, a bracket, a quote, a backtick or an angle bracket; trailing
# punctuation isn't part of it.
REPO_URL = re.compile(r"https://(github\.com|raw\.githubusercontent\.com)/RazorII/hayfind(?=[/#?]|$|[^A-Za-z0-9_.-])"
                      r"([^\s()\[\]<>\"'`]*)", re.I)
URL_END = ".,;:!*_"
LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REF_USE = re.compile(r"\[([^\]]+)\]\[([^\]]*)\]")
REF_DEF = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*<?([^\s>]+)>?")
HTML_LINK = re.compile(r"\b(?:href|src)\s*=\s*([\"'])(.*?)\1", re.I)
SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
MARKS = (re.compile(r"\[(?:to confirm|needs [^\]\n]*?\bok)\b", re.I),)
NUMBER_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                "sixteen seventeen eighteen nineteen twenty twenty-one twenty-two twenty-three "
                "twenty-four twenty-five twenty-six twenty-seven twenty-eight twenty-nine "
                "thirty thirty-one thirty-two thirty-three thirty-four").split()
MARKDOWN = ("*.md",)
FORMS = (".github/*.yml", ".github/**/*.yml", ".github/*.yaml", ".github/**/*.yaml")
OTHER_PAGES = FORMS + ("claude-plugin/*.json", "claude-plugin/**/*.json", "pyproject.toml")


def tracked(*patterns, root=ROOT):
    """The tree's files matching git pathspecs, or a walk of the tree when this isn't a checkout."""
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                              "--"] + list(patterns), capture_output=True, timeout=60)
        if out.returncode == 0:
            return sorted(set(root / p.decode("utf-8") for p in out.stdout.split(b"\0") if p))
    except (OSError, subprocess.SubprocessError):
        pass
    found = []
    for dp, dns, fns in os.walk(str(root)):
        dns[:] = [d for d in dns if d not in (".git", "__pycache__", "build", "dist", ".venv", "venv")]
        for f in fns:
            rel = os.path.relpath(os.path.join(dp, f), str(root))
            if any(fnmatch.fnmatch(rel, pat) for pat in patterns):
                found.append(root / rel)
    return sorted(found)


def outside_fences(text):
    """The text's lines outside fenced code, as written: [(line no, line)]."""
    out, fence = [], None
    for no, line in enumerate(text.split("\n"), 1):
        m = FENCE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        out.append((no, line))
    return out


def blank_code(line):
    """The line with its inline code spans blanked, so nothing in them reads as a link."""
    return re.sub(r"(`+)(?:(?!\1).)+?\1", lambda c: " " * len(c.group(0)), line)


def prose(text):
    """The text's lines outside fenced code, with inline code spans blanked: [(line no, line)]."""
    return [(no, blank_code(line)) for no, line in outside_fences(text)]


def slug(heading):
    """GitHub's anchor for a heading's text."""
    t = re.sub(r"<[^>]*>", "", heading)                      # HTML, such as an image in a title
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", t)          # a link's text stays, its target goes
    t = unicodedata.normalize("NFC", t).strip().lower()
    t = "".join(ch for ch in t if ch in " -_" or unicodedata.category(ch)[0] in "LNM")
    return t.replace(" ", "-")


def anchors(text):
    """The anchors of a Markdown text's headings, each slugged from the heading as written (code spans too)."""
    seen, out = {}, set()
    for _, line in outside_fences(text):
        m = HEADING.match(line)
        if not m:
            continue
        base = slug(m.group(2))
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.add(base if n == 0 else "%s-%d" % (base, n))
    return out


def label_key(label):
    return " ".join(label.split()).lower()


def repo_urls(line):
    """This repository's page URLs in a line, trailing punctuation cut: [(host, rest)]."""
    out = []
    for m in REPO_URL.finditer(line):
        rest = m.group(2)
        while rest and rest[-1] in URL_END:
            rest = rest[:-1]
        out.append((m.group(1).lower(), rest))
    return out


def page_problems(host, rest, where, root=ROOT):
    """What is wrong with one URL of this repository's pages, held to the tree under root: ["where: why"]."""
    url = "https://%s/RazorII/hayfind%s" % (host, rest)
    parts = urlsplit(rest)
    bits = [unquote(b) for b in parts.path.split("/") if b]
    anchor = parts.fragment

    def file_at(rel, want_dir=False):
        dest = root.joinpath(*rel) if rel else root
        if want_dir:
            return [] if dest.is_dir() else ["%s: %s names no folder of the tree" % (where, url)]
        if not dest.is_file():
            return ["%s: %s names no file of the tree" % (where, url)]
        if anchor and dest.suffix == ".md" and anchor not in anchors(dest.read_text(encoding="utf-8")):
            return ["%s: %s names no heading there" % (where, url)]
        return []

    if host == "raw.githubusercontent.com":
        return file_at(bits[1:]) if len(bits) >= 2 else ["%s: %s names no file" % (where, url)]
    if not bits:
        if anchor and anchor != "readme" and anchor not in anchors((root / "README.md").read_text(encoding="utf-8")):
            return ["%s: %s names no heading of README.md" % (where, url)]
        return []
    if bits[0] in ("blob", "raw"):
        return file_at(bits[2:]) if len(bits) >= 3 else ["%s: %s names no file" % (where, url)]
    if bits[0] == "tree":
        return file_at(bits[2:], want_dir=True) if len(bits) >= 2 else ["%s: %s names no branch" % (where, url)]
    if bits[:2] == ["issues", "new"]:
        problems = []
        for name in parse_qs(parts.query).get("template", []):
            if not (root / ".github" / "ISSUE_TEMPLATE" / name).is_file():
                problems.append("%s: %s names no issue form of the tree" % (where, url))
        return problems
    return []


def target_problems(path, target, where, text, root=ROOT):
    """What is wrong with one link target in a Markdown file (a repository URL, a file of the tree or an anchor)."""
    if SCHEME.match(target):
        return []                                        # this repository's pages are checked from the line itself
    file_part, _, anchor = target.partition("#")
    file_part = unquote(file_part)
    if not file_part:                                    # an anchor in the text itself
        return [] if anchor in anchors(text) else ["%s: %s names no heading here" % (where, target)]
    dest = (path.parent / file_part).resolve()
    try:
        dest.relative_to(root.resolve())
    except ValueError:
        return ["%s: %s leads out of the tree" % (where, target)]
    if not dest.exists():
        return ["%s: %s isn't in the tree" % (where, target)]
    if anchor and dest.is_file() and anchor not in anchors(dest.read_text(encoding="utf-8")):
        return ["%s: %s names no heading there" % (where, target)]
    return []


def link_problems(path, text, root=ROOT):
    """Every link in a Markdown text that leads nowhere in the tree under root: ["file:line: why"]."""
    problems = []
    rel = path.relative_to(root)
    lines = prose(text)
    defined = {}
    for no, line in lines:
        m = REF_DEF.match(line)
        if m:
            defined.setdefault(label_key(m.group(1)), (no, m.group(2)))
    for no, line in lines:
        where = "%s:%d" % (rel, no)
        targets = [m.group(1) for m in LINK.finditer(line)]
        targets += [m.group(2) for m in HTML_LINK.finditer(line)]
        m = REF_DEF.match(line)
        if m:
            targets.append(m.group(2))
        for m in REF_USE.finditer(line):
            label = m.group(2) or m.group(1)
            if label_key(label) not in defined:
                problems.append("%s: the reference [%s] is defined nowhere in the file" % (where, label))
        for target in targets:
            problems += target_problems(path, target, where, text, root)
        for host, rest in repo_urls(line):
            problems += page_problems(host, rest, where, root)
    return problems


def other_page_problems(path, text, root=ROOT):
    """Every URL of this repository's pages in a file that isn't Markdown, held to the tree under root. A replacement
    with a group in it (``\\g<1>``, as pyproject.toml has for PyPI's page) isn't a link yet: the README's own links,
    which it is filled with, are checked there."""
    problems = []
    rel = path.relative_to(root)
    for no, line in enumerate(text.split("\n"), 1):
        for host, rest in repo_urls(line):
            if not rest.endswith("\\g"):                     # the URL ends at the group's <
                problems += page_problems(host, rest, "%s:%d" % (rel, no), root)
    return problems


def mark_problems(rel, text):
    return ["%s:%d: a review mark" % (rel, no) for no, line in enumerate(text.split("\n"), 1)
            if any(p.search(line) for p in MARKS)]


def amendment_problems(text):
    head = re.search(r"Version 1 carries ([\w-]+) amendments", text)
    if not head:
        return ["the opening doesn't say how many amendments version 1 carries"]
    word = head.group(1).lower()
    if word not in NUMBER_WORDS:
        return ["the opening's count %r isn't a number word" % word]
    part = text.split("\n## Amendments to version 1\n", 1)
    if len(part) != 2:
        return ["no section 'Amendments to version 1'"]
    body = part[1].split("\n## ", 1)[0]
    numbers = [int(m.group(1)) for m in re.finditer(r"^(\d+)\. ", body, re.M)]
    problems = []
    if numbers != list(range(1, len(numbers) + 1)):
        problems.append("the amendments aren't numbered 1 to N in order: %s" % numbers)
    if len(numbers) != NUMBER_WORDS.index(word):
        problems.append("the opening says %s amendments, the list holds %d" % (word, len(numbers)))
    return problems


class TheLinks:
    def test_the_documents_are_read(self):
        names = {str(p.relative_to(ROOT)) for p in tracked(*MARKDOWN)}
        for name in ("README.md", "PRIVACY.md", "SUPPORT.md", "docs/contracts.md"):
            self.assertIn(name, names)
        others = {str(p.relative_to(ROOT)) for p in tracked(*OTHER_PAGES)}
        for name in (".github/ISSUE_TEMPLATE/1-bug.yml", "claude-plugin/.claude-plugin/plugin.json", "pyproject.toml"):
            self.assertIn(name, others)

    def test_every_link_in_the_markdown_files_resolves(self):
        problems = []
        for p in tracked(*MARKDOWN):
            problems += link_problems(p, p.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])

    def test_every_link_to_this_repositorys_pages_in_the_other_files_resolves(self):
        problems = []
        for p in tracked(*OTHER_PAGES):
            problems += other_page_problems(p, p.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])

    def test_the_link_rule_catches_what_it_is_for(self):
        doc = ROOT / "docs" / "made-up.md"
        bad = ("See [the guide](../SUPPORT.md#no-such-heading), [a file](no-such-file.md), [here](#nowhere), "
               "[out](../../elsewhere.md) and [the page](https://github.com/RazorII/hayfind/blob/main/NOPE.md).")
        self.assertEqual(len(link_problems(doc, bad)), 5)
        good = ("See [the contracts](contracts.md#31-transport), [a part](#a-part), [the README](../README.md), "
                "`[code](nowhere.md)` and [another site](https://example.com/x#y).\n\n## A part\n\n"
                "```\n[in a fence](nowhere.md)\n```")
        self.assertEqual(link_problems(doc, good), [])

    def test_reference_and_html_links_are_held_to_it_too(self):
        doc = ROOT / "docs" / "made-up.md"
        bad = ("See [the guide][guide], [nothing][undefined], [gone][] and <a href=\"no-such-file.md\">this</a>, "
               "<img src=\"https://raw.githubusercontent.com/RazorII/hayfind/main/no-such.png\">.\n\n"
               "[guide]: ../SUPPORT.md#no-such-heading\n[gone]: no-such-folder/\n")
        self.assertEqual(len(link_problems(doc, bad)), 5)
        good = ("See [the guide][guide], [the readme][] and <a href=\"../SUPPORT.md\">this</a>, "
                "<img src=\"https://raw.githubusercontent.com/RazorII/hayfind/main/README.md\">, and "
                "`[code][nowhere]`.\n\n[guide]: ../SUPPORT.md\n[The  README]: ../README.md#install\n")
        self.assertEqual(link_problems(doc, good), [])

    def test_the_repository_page_rule_catches_what_it_is_for(self):
        doc = ROOT / "docs" / "made-up.md"
        base = "https://github.com/RazorII/hayfind"
        bad = ["%s/tree/main/no-such-folder" % base, "%s/tree/main/README.md" % base, "%s/blob/v9.9.9/NOPE.md" % base,
               "%s#no-such-heading" % base, "%s/blob/main/README.md#nope" % base,
               "%s/issues/new?template=no-such-form.yml" % base, "%s/raw/main/NOPE.md" % base]
        for url in bad:
            self.assertEqual(len(link_problems(doc, "A [page](%s)." % url)), 1, url)
            self.assertEqual(len(other_page_problems(ROOT / "made-up.yml", "url: %s." % url)), 1, url)
        self.assertEqual(len(link_problems(doc, "Bare: %s/blob/main/NOPE.md." % base)), 1)
        good = ["%s/tree/main/docs" % base, "%s/blob/v9.9.9/README.md#install" % base, "%s#readme" % base,
                "%s#install" % base, "%s/issues/new?template=1-bug.yml" % base, "%s/issues" % base,
                "%s/releases/download/v9.9.9/x.whl" % base, base]
        for url in good:
            self.assertEqual(link_problems(doc, "A [page](%s), and bare: %s." % (url, url)), [], url)
            self.assertEqual(other_page_problems(ROOT / "made-up.yml", "url: %s" % url), [], url)

    def test_a_replacement_with_a_group_is_no_link_yet(self):
        base = "https://github.com/RazorII/hayfind/blob/v9.9.9/"
        doc = ROOT / "made-up.toml"
        self.assertEqual(other_page_problems(doc, "replacement = '](%s\\g<1>)'" % base), [])
        self.assertEqual(len(other_page_problems(doc, "text = '](%sNOPE.md)'" % base)), 1)
        self.assertEqual(len(other_page_problems(doc, "'](%s\\g<1>)' '](%sNOPE.md)'" % (base, base))), 1)

    def test_headings_slug_as_github_slugs_them(self):
        self.assertEqual(slug("Cleaning doctor and status output"), "cleaning-doctor-and-status-output")
        self.assertEqual(slug("What's planned"), "whats-planned")
        self.assertEqual(slug("3.4 Askers, keys and pools *(planned)*"), "34-askers-keys-and-pools-planned")
        self.assertEqual(slug("2.2 `scan(ctx)`"), "22-scanctx")
        self.assertEqual(anchors("## Traps\n\n## Traps\n\n```\n# not a heading\n```\n"), {"traps", "traps-1"})

    def test_a_heading_with_code_gets_its_anchor_as_written(self):
        self.assertEqual(anchors("### 2.2 `scan(ctx)`\n"), {"22-scanctx"})
        doc = ROOT / "docs" / "made-up.md"
        text = "### 2.2 `scan(ctx)`\n\nRight: [it](#22-scanctx).\n"
        self.assertEqual(link_problems(doc, text), [])
        self.assertEqual(len(link_problems(doc, text + "Wrong: [it](#22).\n")), 1)
        if "### 2.2 `scan(ctx)`" in (ROOT / "docs" / "contracts.md").read_text(encoding="utf-8"):
            self.assertEqual(link_problems(doc, "[it](contracts.md#22-scanctx)"), [])
            self.assertEqual(len(link_problems(doc, "[it](contracts.md#22)")), 1)


class NoReviewMark:
    def test_no_document_carries_a_review_mark(self):
        problems = []
        for p in tracked(*(MARKDOWN + FORMS)):
            problems += mark_problems(str(p.relative_to(ROOT)), p.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])

    def test_the_mark_rule_catches_what_it_is_for(self):
        marked = ("It works [to confirm in the acceptance run].", "It's set [to confirm in the build: how].",
                  "A choice [needs your OK].", "A choice [needs your OK: the zone].", "A choice [needs Sam's ok].",
                  "Later [To Confirm].")
        for line in marked:
            self.assertEqual(len(mark_problems("x.md", line)), 1, line)
        plain = ("Plain [text](a.md).", "It [needs a token].", "It needs your OK first.", "A [book][needs-ok].")
        self.assertEqual(mark_problems("x.md", "\n".join(plain)), [])


class TheAmendments:
    def test_the_opening_counts_the_amendments_listed(self):
        self.assertEqual(amendment_problems((ROOT / "docs" / "contracts.md").read_text(encoding="utf-8")), [])

    def test_the_amendment_rule_catches_what_it_is_for(self):
        good = "Version 1 carries two amendments.\n\n## Amendments to version 1\n\nLead.\n\n1. **A**\n2. **B**\n"
        self.assertEqual(amendment_problems(good), [])
        self.assertEqual(len(amendment_problems(good.replace("two", "three"))), 1)
        self.assertEqual(len(amendment_problems(good.replace("2. **B**", "3. **B**"))), 1)
        self.assertEqual(len(amendment_problems(good.replace("two", "three").replace("2. **B**", "3. **B**"))), 2)
        self.assertEqual(len(amendment_problems(good.replace("carries two", "carries some"))), 1)
