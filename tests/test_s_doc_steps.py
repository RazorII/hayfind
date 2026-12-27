"""test_s_doc_steps.py: wherever a step of docs/other-apps.md is named by its number, it's the step that is meant, on
/usr/bin/python3.

    scripts/run-tests.sh test_s_doc_steps

The page numbers its steps through, and README.md, SUPPORT.md, docs/runner-speed.md, `hayfind setup`, `hayfind mcp
connect` and `hayfind whats-new` send people to them by number. STEPS says what each step opens with, so a step that
moves is seen. NAMED lists every place that names one, with the steps it means: a new place, or one whose number was
changed, isn't on the list, and one on the list that is gone fails too. What this can't see is a step named in words, or
on a line (in a program: in a string) that doesn't name the page.
"""
from __future__ import annotations

import ast
import json
import re
import unittest
from pathlib import Path

from _harness import SRC as _SRC            # noqa: F401  (puts the package on sys.path)
import _mcp_checks as _M                    # noqa: F401  (a scratch state home, as the package wants one)

from hayfind import cmd_mcp

ROOT = Path(__file__).resolve().parents[1]
PAGE = "docs/other-apps.md"
STEP = re.compile(r"\b[Ss]teps? (\d+(?:(?:, | and | to | or )\d+)*)")
OPENS = re.compile(r"^(\d+)\. (.*)$", re.M)

# what each step is called here -> what it opens with on the page
STEPS = {
    "install": "Install and set up hayfind",
    "claude code": "**Claude Code.**",
    "remote control": "**Claude Code from the iPhone.**",
    "claude desktop": "**Claude Desktop, chat and Cowork.**",
    # with a model of its own
    "osaurus": "**Osaurus.**",
    "model": "**The model.**",
    "settings": "**hayfind's settings.**",
    "check": "**Check it.**",
    "thinking": "**Thinking.**",
    "ollama": "**Ollama.**",
    "ollama's model": "**Its model.**",
    "ollama's settings": "**Change the agent's model.**",
    "privacy filter": "**The Privacy Filter.**",
    "testflight": "Join [Osaurus's iPhone beta]",
    "pair": "**Pair it**",
    "awake": "**Keep the Mac awake.**",
    "phone's agent": "On the phone, pick the hayfind agent",
    "ask": "Ask a question on Wi-Fi",
    "history": "On the Mac, `hayfind history` lists",
}

# (file, words around the number, the steps meant), in the order they stand in
NAMED = (
    ("SUPPORT.md", "(docs/other-apps.md) step 17)", ("phone's agent",)),
    (PAGE, "a new pairing (step 15)", ("pair",)),
    (PAGE, "the `osaurus` command on your PATH, which steps 6 and 7 need", ("model", "settings")),
    (PAGE, "only with a model in Ollama (step 13)", ("privacy filter",)),
    (PAGE, "A new hayfind agent gets the 4B model from step 6", ("model",)),
    (PAGE, "Step 7 switches thinking off for the 4B model", ("settings",)),
    (PAGE, "Do step 5 first", ("osaurus",)),
    (PAGE, "first; steps 6 and 7 aren't needed for this", ("model", "settings")),
    (PAGE, "the model is there when step 12 applies hayfind's settings", ("ollama's settings",)),
    (PAGE, "Run step 7's line with `--model`, which names", ("settings",)),
    (PAGE, "It does what step 7 says, also when", ("settings",)),
    (PAGE, "Check it as in step 8.", ("check",)),
    (PAGE, "own model, run step 7's line with `--model mlx-community/", ("settings",)),
    (PAGE, "Run step 4's two lines again", ("claude desktop",)),
    (PAGE, "or step 7's line for Osaurus", ("settings",)),
    (PAGE, "still has two tools | Run step 7 again", ("settings",)),
    (PAGE, "models skip it | Step 13.", ("privacy filter",)),
    (PAGE, "don't pick another one on the phone (step 17)", ("phone's agent",)),
    (PAGE, "too small for the tools (step 10)", ("ollama",)),
    (PAGE, "Osaurus's first-launch screens | Step 5, and", ("osaurus",)),
    (PAGE, "and step 13 for the filter", ("privacy filter",)),
    (PAGE, "on Same Network | Steps 15 and 16, with Osaurus left open", ("pair", "awake")),
    (PAGE, "Step 7 or 12 stops with Osaurus's words about an access key", ("settings", "ollama's settings")),
    (PAGE, "The Ollama provider step 12 added", ("ollama's settings",)),
    (PAGE, "the model defaults step 7 or 12 set stay", ("settings", "ollama's settings")),
    (PAGE, "settings file; step 4 above says how to put it in", ("claude desktop",)),
    (PAGE, "delete the `hayfind.mcpb` file step 4 wrote", ("claude desktop",)),
    ("docs/runner-speed.md", "Ollama and Osaurus, installed as steps 5 and 10 of", ("osaurus", "ollama")),
    ("docs/runner-speed.md", "The model step 11 fetches", ("ollama's model",)),
    ("docs/runner-speed.md", "the one step 6 fetches is Osaurus's copy", ("model",)),
    ("src/hayfind/cmd_mcp.py", "switch the filter off for Ollama (docs/other-apps.md, step 13)", ("privacy filter",)),
    ("src/hayfind/cmd_mcp.py", "and the model you named: see docs/other-apps.md, step 8", ("check",)),
    ("src/hayfind/cmd_mcp.py", "whether the agent has its three tools: see docs/other-apps.md, step 8", ("check",)),
    ("src/hayfind/guided.py", "add these lines to its settings file, then restart it (step 4 in %s)",
     ("claude desktop",)),
    ("src/hayfind/guided.py", "`hayfind mcp connect osaurus --apply` (steps 5 to 8 in %s)", ("osaurus", "check")),
    ("src/hayfind/whats_new.py", "To add it, do steps 7 and 8 of docs/other-apps.md again", ("settings", "check")),
)


def steps(text):
    """{number: the step's first line} of the page. The numbers have to run on from 1."""
    got = [(int(n), line) for n, line in OPENS.findall(text)]
    if [n for n, _ in got] != list(range(1, len(got) + 1)):
        raise AssertionError("the page's steps aren't numbered 1, 2, 3 …: %s" % [n for n, _ in got])
    return dict(got)


def named_in(text, page=False):
    """[(text, start, end, [numbers])] of the steps named in `text`: on each line that names the page, or on all of
    them for the page itself."""
    out = []
    for line in text.split("\n"):
        if page or "other-apps.md" in line:
            out += [(line, m.start(), m.end(), [int(n) for n in re.findall(r"\d+", m.group(1))])
                    for m in STEP.finditer(line)]
    return out


def strings(path):
    """The strings of a program that name a step of the page, by its name or as "in %s" where the address goes in."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        s = getattr(node, "value", None) if isinstance(node, ast.Constant) else None
        if isinstance(s, str) and ("other-apps.md" in s or re.search(STEP.pattern + r" in %s", s)):
            out.append(s)
    return out


def all_named(root=ROOT):
    """[(file, line, start, end, numbers)] in the Markdown files and the package."""
    out = []
    for p in sorted(root.glob("*.md")) + sorted(root.glob("docs/*.md")) + sorted(root.glob("claude-plugin/**/*.md")):
        rel = str(p.relative_to(root))
        out += [(rel,) + x for x in named_in(p.read_text(encoding="utf-8"), rel == PAGE)]
    for p in sorted(root.glob("src/hayfind/**/*.py")):
        rel = str(p.relative_to(root))
        for s in strings(p):
            out += [(rel,) + x for x in named_in(" ".join(s.split()), True)]
    return out


def problems(found, page, named=NAMED, meant=STEPS):
    """What is wrong with the steps that were found, given the page's steps."""
    out, seen = [], set()
    for rel, line, start, end, numbers in found:
        row = next((i for i, (r, words, _) in enumerate(named)
                    if r == rel and any(a.start() <= start and end <= a.end()
                                        for a in re.finditer(re.escape(words), line))), None)
        if row is None:
            out.append("%s: not on the list: %s" % (rel, line[max(0, start - 60):end + 20]))
            continue
        seen.add(row)
        want = [next((n for n, first in page.items() if first.startswith(meant[k])), None) for k in named[row][2]]
        if numbers != want:
            out.append("%s: names %s, and %s is %s" % (rel, numbers, " and ".join(named[row][2]), want))
    return out + ["%s: gone: %s" % named[i][:2] for i in range(len(named)) if i not in seen]


class TestTheSteps(unittest.TestCase):
    def setUp(self):
        if not (ROOT / PAGE).is_file():
            self.skipTest("a deploy carries no documents")
        self.text = (ROOT / PAGE).read_text(encoding="utf-8")

    def test_every_step_opens_as_the_list_says(self):
        page = steps(self.text)
        self.assertEqual(len(page), len(STEPS))
        for (key, opening), n in zip(STEPS.items(), page):
            with self.subTest(step=n, key=key):
                self.assertTrue(page[n].startswith(opening), page[n][:80])

    def test_every_number_leads_to_the_step_that_is_meant(self):
        self.assertEqual(problems(all_named(), steps(self.text)), [])

    def test_a_step_that_moved_and_a_number_that_changed_are_seen(self):
        found = all_named()
        moved = steps(self.text)
        moved[11], moved[8] = moved[8], moved[11]
        got = problems(found, moved)
        self.assertTrue(any(p.startswith("docs/runner-speed.md: names [11], and ollama's model is [8]") for p in got), got)
        self.assertTrue(any(p.startswith("src/hayfind/cmd_mcp.py: names [8], and check is [11]") for p in got), got)
        other = [(r, ln.replace("step 13", "step 12"), s, e, [12] if n == [13] else n) for r, ln, s, e, n in found]
        got = problems(other, steps(self.text))
        self.assertTrue(any(p.startswith("src/hayfind/cmd_mcp.py: not on the list:") for p in got), got)
        self.assertTrue(any(p.startswith("src/hayfind/cmd_mcp.py: gone:") for p in got), got)
        with self.assertRaises(AssertionError):
            steps("1. One\n2. Two\n4. Four\n")

    def test_what_names_a_step(self):
        line = "See [other](other-apps.md) steps 5 to 8, then step 15 or steps 1, 2 and 3."
        self.assertEqual([x[3] for x in named_in(line)], [[5, 8], [15], [1, 2, 3]])
        self.assertEqual(named_in("Step 5 of a run, in another document"), [])
        self.assertEqual([x[3] for x in named_in("| Step 5 |", True)], [[5]])


class TestWhatThePageShows(unittest.TestCase):
    """What the page shows of a command's output is what the command writes."""

    def setUp(self):
        if not (ROOT / PAGE).is_file():
            self.skipTest("a deploy carries no documents")
        self.text = (ROOT / PAGE).read_text(encoding="utf-8")

    def test_claude_desktops_block(self):
        shown = re.findall(r"^ {3}```json\n(.*?)^ {3}```$", self.text, re.M | re.S)
        self.assertEqual(len(shown), 1)
        block = "".join(x[3:] for x in shown[0].splitlines(True))
        self.assertEqual(block, cmd_mcp.claude_desktop_block(json.loads(block)["mcpServers"]["hayfind"]["command"]))

    def _step(self, n):
        return self.text[self.text.index("\n%d. " % n):self.text.index("\n%d. " % (n + 1))]

    def test_the_way_without_ollama_is_what_the_command_does(self):
        self.assertIn("`osaurus pull %s`" % cmd_mcp.OSAURUS_OWN, self._step(6))
        step = self._step(7)
        self.assertIn("   ```\n   hayfind mcp connect osaurus --apply\n   ```\n", step)
        self.assertIn("Osaurus %s or later" % ".".join(map(str, cmd_mcp.OSAURUS_MIN)), step)
        own = cmd_mcp.osaurus_document("/Users/example/.local/bin/hayfind", cmd_mcp.OSAURUS_OWN, roles=())
        self.assertNotIn("providers:", own)                    # no Ollama in it, and nothing for the whole app
        self.assertNotIn("model_defaults:", own)
        self.assertIn("enable_thinking: false", own)           # step 9
        self.assertNotIn("enable_thinking", cmd_mcp.osaurus_document(
            "/Users/example/.local/bin/hayfind", "OsaurusAI/Qwen4-35B-A3B-JANG_4M", roles=()))
        self.assertNotIn("Ollama", self._step(6) + step)

    def test_what_step_12_says_is_in_the_document(self):
        step = self._step(12)
        got = re.search(r"^ {3}- (\w+) becomes a provider in Osaurus \((\w+), port (\d+), base path (\S+)\) that waits "
                        r"up to (\d+) s for an answer\.", step, re.M)
        self.assertIsNotNone(got)
        has = dict(x.strip().lstrip("- ").split(": ", 1) for part in ("provider", "models")
                   for x in cmd_mcp.OSAURUS_OLLAMA[part] if ": " in x)
        self.assertEqual(got.groups(), tuple(has[k] for k in ("name", "host", "port", "base_path", "timeout_seconds")))
        self.assertIn("Core Model and Compaction Model", step)
        self.assertLessEqual({"core_model", "compaction_model"}, set(has))
        self.assertIn("Thinking is off", step)
        self.assertIn("enable_thinking: false", [x.strip() for x in cmd_mcp.OSAURUS_OLLAMA["agent"]])
        self.assertIn("--model %s`" % cmd_mcp.OSAURUS_OWN, step)


if __name__ == "__main__":
    unittest.main()
