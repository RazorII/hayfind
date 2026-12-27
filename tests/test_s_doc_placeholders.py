"""test_s_doc_placeholders.py: no public document holds a place that was left to fill in, on /usr/bin/python3.

    scripts/run-tests.sh test_s_doc_placeholders

A text is written with `{TESTED_DATE}` or `{APPS THAT ASK}` where a measured value or a name still has to go: capitals
in braces, with digits, spaces, underscores, hyphens or dots between them. None may be left in a Markdown file or a
form or workflow under .github/, in its code neither: what somebody has to put in themselves is written `ID` or
`<folder>` there. JSON, a chart's settings, a shell's `${VAR}` and a workflow's `${{ … }}` aren't placeholders.

What isn't seen: a place named in small letters, and braces that run on past a line's end.
"""
from __future__ import annotations

import re
import unittest

import _doc_links_checks as C

PLACE = re.compile(r"(?<![$\{])\{\s*[A-Z][A-Z0-9]*(?:[ _.-]+[A-Z0-9]+)*\s*\}(?!\})")


def places(text):
    """[(line number, placeholder)]"""
    return [(no, m.group(0)) for no, line in enumerate(text.split("\n"), 1) for m in PLACE.finditer(line)]


class TestPlaceholders(unittest.TestCase):
    def test_none_is_left_in_the_documents(self):
        files = C.tracked(*(C.MARKDOWN + C.FORMS))
        names = [str(p.relative_to(C.ROOT)) for p in files]
        if not (C.ROOT / "docs").is_dir():
            self.skipTest("a deploy carries no documents")
        for n in ("README.md", "PRIVACY.md", "SUPPORT.md", "docs/other-apps.md", "docs/contracts.md",
                  "claude-plugin/skills/hayfind/SKILL.md", ".github/ISSUE_TEMPLATE/3-test-report.yml"):
            self.assertIn(n, names)
        self.assertEqual([(n, no, what) for n, p in zip(names, files)
                          for no, what in places(p.read_text(encoding="utf-8"))], [])

    def test_what_counts_as_one(self):
        for text in ("Tested on {TESTED_DATE} on a clean Mac.", "| lean | {LEAN_RAM_AIR_GB} GB |", "In {APPS THAT ASK}, it asks.",
                     "    hayfind config apply {ID}", "`{SET_N}`", "[the set]({QUESTION_SET_PAGE})", "{N}", "{ ID }",
                     "{VERSION 0.1.7}", "{PHONE-OSAURUS}"):
            with self.subTest(text=text):
                self.assertEqual(len(places(text)), 1)
        self.assertEqual(places("a\n{ONE} and {TWO}\n"), [(2, "{ONE}"), (2, "{TWO}")])
        for text in ('%%{init: {"xyChart": {"plotReservedSpacePercent": 40}}}%%', '"anchor": {"page": 3}  or  {}',
                     "`{ok, search_id, mode_used}`", "${HOME}/x", "${{ GITHUB }}", "`HAYFIND_PROFILE`", '{"A": 1}', "{…}",
                     "[a-z][a-z0-9_]{1,23}", "`\"mcpServers\": { … }`"):
            with self.subTest(text=text):
                self.assertEqual(places(text), [])


if __name__ == "__main__":
    unittest.main()
