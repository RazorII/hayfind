"""test_v_mcp_first_embed.py: `hayfind mcp`'s search before the first embed, on the venv's Python (the newer one).

    scripts/run-tests.sh test_v_mcp_first_embed

The checks are in test_s_mcp_first_embed, which runs them on /usr/bin/python3; here they run again under this
file's own name.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import test_s_mcp_first_embed as _s         # noqa: E402


class TestVenvMcpBeforeTheFirstEmbed(_s.TestMcpBeforeTheFirstEmbed):
    pass


if __name__ == "__main__":
    unittest.main()
