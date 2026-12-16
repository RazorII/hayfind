"""_mcp_osaurus_checks.py: the keys of the document `hayfind mcp connect osaurus --model ID` prints, which
test_s_mcp_osaurus (/usr/bin/python3) and test_v_mcp_osaurus (the venv) both run, each on its own interpreter.

What they hold it to, in osaurus_document's text and in what the command prints alike:
  * every key under the agent's capabilities is one Osaurus 1.0.15 takes there (OSAURUS_1_0_15_CAPABILITIES,
    copied from Osaurus's own list), each once; applescript_enabled, for which 1.0.15 refuses the whole document,
    is gone, and apple_apps is the empty list, so the agent has no Apple app's tools;
  * the capabilities are exactly the tools on and every other one written off, memory_enabled among them;
  * no generation_settings anywhere, and none of its keys (enable_thinking, reasoning_effort);
  * its first line, and no other, is a YAML comment, saying to apply the file twice, the second time once the
    hayfind server shows as connected.
Every path and model here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

import _mcp_checks as M                    # noqa: E402  (a scratch state home, as the package wants one)

from hayfind import cmd_mcp as MCP         # noqa: E402

# The keys Osaurus 1.0.15 takes under agents[].capabilities, as it lists them. Source: Osaurus 1.0.15's
# `osaurus config plan`, refusing a document that held another key, on 2026-11-29: "Unknown key
# `applescript_enabled` at agents[0].capabilities. Valid keys: apple_apps, artifacts_enabled, ...". Its
# `osaurus config schema` of the same day shows the same 20 keys under capabilities.
OSAURUS_1_0_15_CAPABILITIES = (
    "apple_apps", "artifacts_enabled", "browser_use_enabled", "calculator_enabled", "clarify_enabled",
    "computer_use_enabled", "db_enabled", "image_enabled", "knowledge_collection_ids", "knowledge_enabled",
    "memory_enabled", "redaction_tools_enabled", "relay_enabled", "render_chart_enabled", "search_memory_enabled",
    "self_scheduling_enabled", "speak_enabled", "task_checklist_enabled", "tools_enabled", "web_search_enabled",
)

WRITTEN = {
    "tools_enabled": "true",
    "web_search_enabled": "false",
    "knowledge_enabled": "false",
    "browser_use_enabled": "false",
    "computer_use_enabled": "false",
    "apple_apps": "[]",
    "memory_enabled": "false",
}

FIRST_LINE = ("# Apply this file twice: the second time once the hayfind server shows as connected, so the agent "
              "gets its two tools.")

KEY = re.compile(r"( *)(?:- )?([A-Za-z_][\w-]*):(?: (.*))?$")


def keyed_lines(text):
    """[(indent, key, value as written or None)] of a YAML text's key lines, comment lines left out."""
    out = []
    for ln in text.split("\n"):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        m = KEY.match(ln)
        if m:
            out.append((len(m.group(1)), m.group(2), m.group(3)))
    return out


def capabilities(text):
    """[(key, value)] of the keys under the one capabilities key, in their order."""
    rows = keyed_lines(text)
    at = [i for i, (_, k, _) in enumerate(rows) if k == "capabilities"]
    if len(at) != 1:
        raise AssertionError("%d capabilities keys" % len(at))
    ind = rows[at[0]][0]
    out = []
    for i, k, v in rows[at[0] + 1:]:
        if i <= ind:
            break
        out.append((k, v))
    return out


class OsaurusKeysChecks(M._Base):
    MODEL = "Local/example-model:1b"

    def setUp(self):
        super(OsaurusKeysChecks, self).setUp()
        self.dir = Path(tempfile.mkdtemp(prefix="hf-mo-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        self.cmd = self.dir / "bin" / "hayfind"
        self.cmd.parent.mkdir()
        self.cmd.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(str(self.cmd), 0o755)
        M.owners_profile(self, self.dir)          # osaurus there already: connect writes nothing on stderr

    def documents(self):
        """[(what, text)]: osaurus_document's text, then what `hayfind mcp connect osaurus` prints."""
        with mock.patch.object(sys, "argv", [str(self.cmd), "mcp", "connect"]):
            rc, out, err = M.run_cli(["mcp", "connect", "osaurus", "--model", self.MODEL])
        self.assertEqual((rc, err), (0, ""))
        return [("osaurus_document", MCP.osaurus_document("/Users/example/.local/bin/hayfind", self.MODEL)),
                ("printed", out.decode("utf-8"))]

    def test_every_capability_is_one_osaurus_1_0_15_takes(self):
        self.assertEqual(len(OSAURUS_1_0_15_CAPABILITIES), 20)
        self.assertEqual(list(OSAURUS_1_0_15_CAPABILITIES), sorted(set(OSAURUS_1_0_15_CAPABILITIES)))
        for what, text in self.documents():
            with self.subTest(document=what):
                keys = [k for k, _ in capabilities(text)]
                self.assertTrue(keys)
                self.assertEqual([k for k in keys if k not in OSAURUS_1_0_15_CAPABILITIES], [])
                self.assertEqual(len(keys), len(set(keys)))
                self.assertNotIn("applescript", text)

    def test_the_capabilities_it_writes(self):
        for what, text in self.documents():
            with self.subTest(document=what):
                self.assertEqual(dict(capabilities(text)), WRITTEN)
                self.assertEqual(len(capabilities(text)), len(WRITTEN))

    def test_no_apple_app_and_no_memory(self):
        for what, text in self.documents():
            with self.subTest(document=what):
                got = dict(capabilities(text))
                self.assertEqual(got.get("apple_apps"), "[]")
                self.assertEqual(got.get("memory_enabled"), "false")
                self.assertIn("\n      apple_apps: []\n      memory_enabled: false\n", text)

    def test_no_generation_settings(self):
        for what, text in self.documents():
            with self.subTest(document=what):
                keys = {k for _, k, _ in keyed_lines(text)}
                for k in ("generation_settings", "generationSettings", "enable_thinking", "reasoning_effort"):
                    self.assertNotIn(k, keys)
                    self.assertNotIn(k, text)

    def test_one_comment_first_saying_to_apply_twice(self):
        for what, text in self.documents():
            with self.subTest(document=what):
                lines = text.split("\n")
                self.assertEqual(lines[0], FIRST_LINE)
                self.assertEqual(lines[1], "version: 1")
                self.assertEqual([i for i, ln in enumerate(lines) if ln.lstrip().startswith("#")], [0])
                self.assertTrue(all(32 <= ord(c) < 127 for c in lines[0]))
                self.assertIn("twice", lines[0])
                self.assertIn("connected", lines[0])
                self.assertTrue(text.endswith("\n"))
