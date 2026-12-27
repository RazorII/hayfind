"""_mcp_osaurus_checks.py: the keys of the document `hayfind mcp connect osaurus --model ID` prints, which
test_s_mcp_osaurus (/usr/bin/python3) and test_v_mcp_osaurus (the venv) both run, each on its own interpreter.

What they hold it to, in osaurus_document's text and in what the command prints alike:
  * every key under the agent's capabilities is one Osaurus 1.0.15 takes there (OSAURUS_1_0_15_CAPABILITIES,
    copied from Osaurus's own list), each once; applescript_enabled, for which 1.0.15 refuses the whole document,
    is gone, and apple_apps is the empty list, so the agent has no Apple app's tools;
  * the capabilities are exactly the tools on and every other one written off, memory_enabled among them;
  * a provider, settings for all of Osaurus and generation_settings only for a model in Ollama, and then exactly
    these: the Ollama provider, the core and the compaction model, and enable_thinking: false; for any other model
    none of them and none of their keys (reasoning_effort never);
  * its first line is a YAML comment, saying to apply the file twice, the second time once the hayfind server shows as
    connected; for a model in Ollama the second is one, too, saying what that changes in Osaurus; no other line is.
Every path and model here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import json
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
              "gets its three tools (hayfind mcp connect osaurus --apply does both).")

OLLAMA_LINE = ("# With a model in Ollama it also adds Ollama as a provider and makes the model Osaurus's Core Model and "
               "Compaction Model, which read the chats of all your agents. It needs Osaurus 1.0.19 or later.")

OWN_LINE = "# It also makes the model Osaurus's Core Model and Compaction Model, which read the chats of all your agents."

# The whole document for a model in Ollama. Without the lines marked + it is the one for any other model.
OLLAMA_GOLDEN = """\
  %s
+ %s
  version: 1
+ providers:
+   - name: Ollama
+     provider: ollama
+     host: localhost
+     port: 11434
+     base_path: /v1
+     timeout_seconds: 300
+ model_defaults:
+   core_model: "Ollama/m"
+   compaction_model: "Ollama/m"
  mcp_servers:
    - name: hayfind
      transport: stdio
      command: "/Users/example/.local/bin/hayfind"
      args: ["mcp", "--asker", "osaurus"]
      execution_host: host
      enabled: true
  agents:
    - name: hayfind
      description: "Searches what hayfind has indexed on this Mac. Read-only."
      model: "Ollama/m"
      system_prompt: %s
      orchestrator_spawnable: false
+     generation_settings:
+       enable_thinking: false
      capabilities:
        tools_enabled: true
        web_search_enabled: false
        knowledge_enabled: false
        browser_use_enabled: false
        computer_use_enabled: false
        apple_apps: []
        memory_enabled: false
      tools:
        mode: manual
        enabled: [hayfind_search, hayfind_read, hayfind_link]
      sandbox:
        enabled: false
      subagents:
        enabled: false
""" % (FIRST_LINE, OLLAMA_LINE, json.dumps(MCP.AGENT_PROMPT, ensure_ascii=False))
# The document that adds Ollama alone, before that one.
PROVIDER = """\
version: 1
providers:
  - name: Ollama
    provider: ollama
    host: localhost
    port: 11434
    base_path: /v1
    timeout_seconds: 300
"""
ONLY_OLLAMA = ("providers", "provider", "host", "port", "base_path", "timeout_seconds", "model_defaults", "core_model",
               "compaction_model", "generation_settings", "enable_thinking")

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

    def documents(self, models=(MODEL, "Ollama/m")):
        """[(what, text)]: for each model osaurus_document's text, then what `hayfind mcp connect osaurus` prints."""
        got = []
        for model in models:
            with mock.patch.object(sys, "argv", [str(self.cmd), "mcp", "connect"]):
                rc, out, err = M.run_cli(["mcp", "connect", "osaurus", "--model", model])
            self.assertEqual((rc, err), (0, ""))
            got += [("osaurus_document " + model, MCP.osaurus_document("/Users/example/.local/bin/hayfind", model)),
                    ("printed " + model, out.decode("utf-8"))]
        return got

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

    def test_no_settings_beyond_the_two_entries_for_another_model(self):
        for what, text in self.documents((self.MODEL, "Ollama", "MyOllama/m", "Cloud/Ollama/m")):
            with self.subTest(document=what):
                keys = {k for _, k, _ in keyed_lines(text)}
                for k in ONLY_OLLAMA + ("generationSettings", "reasoning_effort"):
                    self.assertNotIn(k, keys)
                for k in ("generation_settings", "enable_thinking", "model_defaults", "reasoning_effort"):
                    self.assertNotIn(k, text)

    def test_exactly_these_settings_for_a_model_in_ollama(self):
        """Every key that isn't in the other models' document, with its value and how deep it stands."""
        plain = keyed_lines(MCP.osaurus_document("/x/hayfind", "Local/m"))
        for what, text in self.documents(("Ollama/m",)):
            with self.subTest(document=what):
                self.assertEqual([r for r in keyed_lines(text) if r[1] not in {k for _, k, _ in plain}], [
                    (0, "providers", None), (4, "provider", "ollama"), (4, "host", "localhost"), (4, "port", "11434"),
                    (4, "base_path", "/v1"), (4, "timeout_seconds", "300"), (0, "model_defaults", None),
                    (2, "core_model", '"Ollama/m"'), (2, "compaction_model", '"Ollama/m"'),
                    (4, "generation_settings", None), (6, "enable_thinking", "false")])
                self.assertNotIn("reasoning_effort", text)
                self.assertEqual([k for i, k, _ in keyed_lines(text) if i == 0],
                                 ["version", "providers", "model_defaults", "mcp_servers", "agents"])

    def test_both_documents_byte_for_byte(self):
        lines = OLLAMA_GOLDEN.splitlines()
        self.assertEqual(MCP.osaurus_document("/Users/example/.local/bin/hayfind", "Ollama/m"),
                         "".join(ln[2:] + "\n" for ln in lines))
        self.assertEqual(MCP.osaurus_provider(), PROVIDER)
        self.assertEqual(MCP.osaurus_document("/Users/example/.local/bin/hayfind", "Local/m"),
                         "".join(ln[2:] + "\n" for ln in lines if ln[0] == " ").replace("Ollama/m", "Local/m"))

    def test_a_model_osaurus_runs_itself(self):
        """The two roles for `foundation` and the small model, which their names tell, and for another when asked; no
        provider; and thinking off for the small one alone."""
        roles = [(0, "model_defaults", None)]
        off = [(4, "generation_settings", None), (6, "enable_thinking", "false")]
        plain = keyed_lines(MCP.osaurus_document("/x/hayfind", "Local/m"))
        for model, given, thinking in ((MCP.OSAURUS_OWN, None, off), (MCP.OSAURUS_OWN.split("/")[1].lower(), None, off),
                                       ("foundation", None, []), ("Example/Larger", MCP.OSAURUS_ROLES, [])):
            with self.subTest(model=model):
                text = MCP.osaurus_document("/x/hayfind", model, roles=given)
                self.assertEqual([r for r in keyed_lines(text) if r[1] not in {k for _, k, _ in plain}],
                                 roles + [(2, "core_model", json.dumps(model)), (2, "compaction_model", json.dumps(model))]
                                 + thinking)
                self.assertEqual(text.split("\n")[1], OWN_LINE)
        text = MCP.osaurus_document("/x/hayfind", MCP.OSAURUS_OWN, roles=())
        self.assertEqual([r for r in keyed_lines(text) if r[1] not in {k for _, k, _ in plain}], off)
        self.assertNotIn("# It also", text)
        for role, name in (("core_model", "Core Model"), ("compaction_model", "Compaction Model")):
            text = MCP.osaurus_document("/x/hayfind", MCP.OSAURUS_OWN, roles=(role,))
            self.assertEqual([r for r in keyed_lines(text) if r[1] not in {k for _, k, _ in plain}],
                             roles + [(2, role, json.dumps(MCP.OSAURUS_OWN))] + off)
            self.assertEqual(text.split("\n")[1], "# It also makes the model Osaurus's %s, which reads the chats of all "
                                                  "your agents." % name)

    def test_which_names_mean_one_model(self):
        for a, b, want in (("Example/Model-4B", "example/model-4b", True), ("Example/Model-4B", "model-4b", True),
                           ("model-4b", "Example/Model-4B", True), ("Example/Model-4B", "Other/Model-4B", False),
                           ("Example/Model-4B", "model-8b", False), ("Ollama/x", "ollama/x", True),
                           ("Ollama/x", "x", False), ("foundation", "Foundation", True)):
            with self.subTest(a=a, b=b):
                self.assertIs(MCP.same_model(a, b), want)

    def test_a_model_copied_from_osaurus_and_one_that_needs_quoting(self):
        """Osaurus shows `ollama/…`, so that is a model in Ollama too; and the name is a quoted scalar everywhere."""
        self.assertIn('\n  core_model: "ollama/m:4b"\n', MCP.osaurus_document("/x/hayfind", "ollama/m:4b"))
        odd = 'Ollama/a "b": {model} #c'
        text = MCP.osaurus_document("/x/hayfind", odd)
        self.assertEqual([json.loads(v) for _, k, v in keyed_lines(text)
                          if k in ("model", "core_model", "compaction_model")], [odd] * 3)

    def test_the_comments_first(self):
        """To apply it twice; and for a model in Ollama, what that changes for all of Osaurus."""
        for model, comments in (("Local/m", [FIRST_LINE]), ("Ollama/m", [FIRST_LINE, OLLAMA_LINE]),
                                ("ollama/m", [FIRST_LINE, OLLAMA_LINE])):
            for what, text in self.documents((model,)):
                with self.subTest(model=model, document=what):
                    lines = text.split("\n")
                    self.assertEqual(lines[:len(comments) + 1], comments + ["version: 1"])
                    self.assertEqual([ln for ln in lines if ln.lstrip().startswith("#")], comments)
                    self.assertTrue(all(32 <= ord(c) < 127 for c in "".join(comments)))
                    self.assertTrue(text.endswith("\n"))
