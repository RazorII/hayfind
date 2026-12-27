"""test_v_setup_server.py: the setup server, `hayfind mcp --setup` (hayfind/cmd_mcp_setup.py), on the venv's Python. The checks are in
_setup_server_checks.py."""
from __future__ import annotations

import os
import unittest

from _harness import require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_v_setup_server")

from _setup_server_checks import SetupChecks   # noqa: E402


class TestSetupServer(SetupChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
