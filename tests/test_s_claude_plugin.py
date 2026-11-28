"""test_s_claude_plugin.py: the Claude plugin folder, claude-plugin/, on /usr/bin/python3: one skill and nothing that
runs on its own, the directory's file rules, the manifest's fields, the skill's frontmatter, the README's words,
examples, install and permission rules, and every command the skill names one the command line has.

The checks are in _plugin_checks.py; test_v_claude_plugin runs them on the venv's Python.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _plugin_checks as P                  # noqa: E402


class TestPluginFolder(P.PluginChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
