"""test_s_doc_links.py: the public documents' links lead somewhere, no review mark is left in them, and the
contracts count their own amendments.

    scripts/run-tests.sh test_s_doc_links

* **Every link resolves.** In every Markdown file the repository carries (README.md, PRIVACY.md, SUPPORT.md and the
  rest, docs/ and the plugin's), each link to a file of this tree names a file that is there, and an anchor names a
  heading of that file, slugged as GitHub slugs headings (lower case, punctuation dropped, spaces as hyphens, a
  repeated heading numbered); a link to this repository's own pages on GitHub
  (``github.com/RazorII/hayfind/blob/main/...``) is held to the same rule, in the Markdown files and in the issue
  forms and workflows under .github/. Links inside code are not links. Links to anything else (other sites, a
  release's files) aren't fetched.
* **No review mark.** A text is reviewed with marks such as "[to confirm in the acceptance run]" and "[needs your
  OK]" in it; none of them is part of the text, so none may be left in a document the repository carries.
* **The amendments add up.** docs/contracts.md's opening says how many amendments version 1 carries, in words, and
  the list at its end numbers exactly that many, 1 to N in order.

Each rule is also run on made-up text, to show it fails what it is for. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_PAGES = re.compile(r"https://github\.com/RazorII/hayfind/blob/main/([^\s)#\"'`>]+)(?:#([^\s)\"'`>]+))?")
LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
MARKS = (re.compile(r"\[to confirm\b", re.I), re.compile(r"\[needs your ok\]", re.I))
NUMBER_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                "sixteen seventeen eighteen nineteen twenty").split()


def tracked(*patterns):
    """The tree's files matching git pathspecs, or a walk of the tree when this isn't a checkout."""
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                              "--"] + list(patterns), capture_output=True, timeout=60)
        if out.returncode == 0:
            return sorted(ROOT / p.decode("utf-8") for p in out.stdout.split(b"\0") if p)
    except (OSError, subprocess.SubprocessError):
        pass
    found = []
    for dp, dns, fns in os.walk(str(ROOT)):
        dns[:] = [d for d in dns if d not in (".git", "__pycache__", "build", "dist", ".venv", "venv")]
        for f in fns:
            rel = os.path.relpath(os.path.join(dp, f), str(ROOT))
            if any(fnmatch.fnmatch(rel, pat) for pat in patterns):
                found.append(ROOT / rel)
    return sorted(found)


def prose(text):
    """The text's lines outside fenced code, with inline code spans blanked: [(line no, line)]."""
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
        out.append((no, re.sub(r"(`+)(?:(?!\1).)+?\1", lambda c: " " * len(c.group(0)), line)))
    return out


def slug(heading):
    """GitHub's anchor for a heading's text."""
    t = re.sub(r"<[^>]*>", "", heading)                      # HTML, such as an image in a title
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", t)          # a link's text stays, its target goes
    t = unicodedata.normalize("NFC", t).strip().lower()
    t = "".join(ch for ch in t if ch in " -_" or unicodedata.category(ch)[0] in "LNM")
    return t.replace(" ", "-")


def anchors(text):
    seen, out = {}, set()
    for _, line in prose(text):
        m = HEADING.match(line)
        if not m:
            continue
        base = slug(m.group(2))
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.add(base if n == 0 else "%s-%d" % (base, n))
    return out


def link_problems(path, text, root=ROOT):
    """Every link in a Markdown text that leads nowhere in the tree under root: ["file:line: why"]."""
    problems = []
    rel = path.relative_to(root)
    for no, line in prose(text):
        targets = [(m.group(1), m.start()) for m in LINK.finditer(line)]
        for target, _ in targets:
            if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I):
                m = REPO_PAGES.match(target)
                if m:
                    problems += page_problems(m.group(1), m.group(2), "%s:%d" % (rel, no), root)
                continue
            file_part, _, anchor = target.partition("#")
            where = "%s:%d" % (rel, no)
            if not file_part:                                    # an anchor in the text itself
                if anchor not in anchors(text):
                    problems.append("%s: %s names no heading here" % (where, target))
                continue
            dest = (path.parent / file_part).resolve()
            try:
                dest.relative_to(root.resolve())
            except ValueError:
                problems.append("%s: %s leads out of the tree" % (where, target))
                continue
            if not dest.exists():
                problems.append("%s: %s isn't in the tree" % (where, target))
            elif anchor and dest.is_file():
                if anchor not in anchors(dest.read_text(encoding="utf-8")):
                    problems.append("%s: %s names no heading there" % (where, target))
    return problems


def page_problems(page, anchor, where, root=ROOT):
    dest = root / page
    if not dest.exists():
        return ["%s: the repository page %s names no file of the tree" % (where, page)]
    if anchor and dest.is_file() and anchor not in anchors(dest.read_text(encoding="utf-8")):
        return ["%s: the repository page %s#%s names no heading there" % (where, page, anchor)]
    return []


def mark_problems(rel, text):
    return ["%s:%d: a review mark" % (rel, no) for no, line in enumerate(text.split("\n"), 1)
            if any(p.search(line) for p in MARKS)]


def amendment_problems(text):
    head = re.search(r"Version 1 carries (\w+) amendments", text)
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


class TestTheLinks(unittest.TestCase):
    def test_the_documents_are_read(self):
        names = {str(p.relative_to(ROOT)) for p in tracked("*.md")}
        for name in ("README.md", "PRIVACY.md", "SUPPORT.md", "docs/contracts.md"):
            self.assertIn(name, names)

    def test_every_link_in_the_markdown_files_resolves(self):
        problems = []
        for p in tracked("*.md"):
            problems += link_problems(p, p.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])

    def test_every_link_to_this_repositorys_pages_resolves(self):
        problems = []
        for p in tracked(".github/*.yml", ".github/**/*.yml"):
            for no, line in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
                for m in REPO_PAGES.finditer(line):
                    problems += page_problems(m.group(1), m.group(2), "%s:%d" % (p.relative_to(ROOT), no))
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

    def test_headings_slug_as_github_slugs_them(self):
        self.assertEqual(slug("Cleaning doctor and status output"), "cleaning-doctor-and-status-output")
        self.assertEqual(slug("What's planned"), "whats-planned")
        self.assertEqual(slug("3.4 Askers, keys and pools *(planned)*"), "34-askers-keys-and-pools-planned")
        self.assertEqual(slug("2.2 `scan(ctx)`"), "22-scanctx")
        self.assertEqual(anchors("## Traps\n\n## Traps\n\n```\n# not a heading\n```\n"), {"traps", "traps-1"})


class TestNoReviewMark(unittest.TestCase):
    def test_no_document_carries_a_review_mark(self):
        problems = []
        for p in tracked("*.md", ".github/*.yml", ".github/**/*.yml"):
            problems += mark_problems(str(p.relative_to(ROOT)), p.read_text(encoding="utf-8"))
        self.assertEqual(problems, [])

    def test_the_mark_rule_catches_what_it_is_for(self):
        self.assertEqual(len(mark_problems("x.md", "It works [to confirm in the acceptance run].\n"
                                                    "It's set [to confirm in the build: how].\n"
                                                    "A choice [needs your OK].\nPlain [text](a.md).")), 3)


class TestTheAmendments(unittest.TestCase):
    def test_the_opening_counts_the_amendments_listed(self):
        self.assertEqual(amendment_problems((ROOT / "docs" / "contracts.md").read_text(encoding="utf-8")), [])

    def test_the_amendment_rule_catches_what_it_is_for(self):
        good = "Version 1 carries two amendments.\n\n## Amendments to version 1\n\nLead.\n\n1. **A**\n2. **B**\n"
        self.assertEqual(amendment_problems(good), [])
        self.assertEqual(len(amendment_problems(good.replace("two", "three"))), 1)
        self.assertEqual(len(amendment_problems(good.replace("2. **B**", "3. **B**"))), 1)
        self.assertEqual(len(amendment_problems(good.replace("two", "three").replace("2. **B**", "3. **B**"))), 2)
        self.assertEqual(len(amendment_problems(good.replace("carries two", "carries some"))), 1)


if __name__ == "__main__":
    unittest.main()
