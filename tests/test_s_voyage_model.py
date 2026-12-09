"""test_s_voyage_model.py: voyage_model.py's copy of voyage-4-nano's model class is the file it names, on the system
Python (3.9).

    scripts/run-tests.sh test_s_voyage_model

- the lines between the BEGIN UPSTREAM and END UPSTREAM markers, each non-empty one less the four spaces of its
  indent, are the file UPSTREAM names byte for byte: their SHA-256 (with a final newline) is UPSTREAM's;
- UPSTREAM's repository and revision are voyage-4-nano's row in models.py, so a move of the row's pin fails here
  until the copy is checked against the new revision's file and UPSTREAM moves with it;
- voyage-4-nano is the one row with own_class, and no row asks for its repository's code (remote_code);
- the file starts with its licence's SPDX tag, and importing it imports no model library (the copy's imports run
  only when model_class() is called).

The file is read as text; nothing is downloaded and no model library is needed. stdlib only; runs on
/usr/bin/python3 3.9.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import unittest

from _harness import PKG, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_voyage_model")

from hayfind import models as M          # noqa: E402
from hayfind import voyage_model as V    # noqa: E402

BEGIN = "    # BEGIN UPSTREAM: the file UPSTREAM names, each line indented four spaces"
END = "    # END UPSTREAM"
MODEL_LIBS = ("torch", "transformers", "sentence_transformers")


def source_lines():
    with open(str(PKG / "voyage_model.py"), encoding="utf-8", newline="") as f:
        text = f.read()
    return text, text.split("\n")


def the_copy():
    """The lines between the markers, as written."""
    _text, lines = source_lines()
    first, last = lines.index(BEGIN), lines.index(END)
    return lines[first + 1:last]


class TestTheCopy(unittest.TestCase):
    def test_the_markers_are_there_once_each(self):
        _text, lines = source_lines()
        self.assertEqual(lines.count(BEGIN), 1)
        self.assertEqual(lines.count(END), 1)
        self.assertLess(lines.index(BEGIN), lines.index(END))

    def test_each_line_is_indented_four_spaces_and_nothing_else_changed(self):
        block = the_copy()
        self.assertEqual(len(block), 91)
        for n, line in enumerate(block):
            self.assertTrue(line == "" or line.startswith("    "), "line %d of the copy isn't indented" % (n + 1))
            self.assertNotIn("\r", line)

    def test_the_copy_is_the_file_upstream_names(self):
        text = "\n".join(line[4:] if line else line for line in the_copy()) + "\n"
        self.assertEqual(hashlib.sha256(text.encode("utf-8")).hexdigest(), V.UPSTREAM["sha256"])
        self.assertEqual(V.UPSTREAM["file"], "modeling_qwen3_bidirectional.py")

    def test_upstream_is_the_rows_own_repository_and_revision(self):
        row = M.MODELS["voyage-4-nano"]
        self.assertEqual((V.UPSTREAM["repo"], V.UPSTREAM["revision"]), (row["id"], row["rev"]),
                         "voyage-4-nano's pin moved: check the copy against the new revision's file, then UPSTREAM")

    def test_voyage_is_the_one_row_with_its_own_class_and_none_runs_repository_code(self):
        rows = dict(M.MODELS, **M.RERANKERS)
        self.assertEqual(sorted(k for k, r in rows.items() if r.get("own_class")), ["voyage-4-nano"])
        self.assertEqual(sorted(k for k, r in rows.items() if "remote_code" in r), [])
        self.assertEqual(V.MODULE_TYPE, "sentence_transformers.models.Transformer")


class TestTheModule(unittest.TestCase):
    def test_it_starts_with_its_licences_spdx_tag(self):
        _text, lines = source_lines()
        self.assertEqual(lines[0], "# SPDX-License-Identifier: Apache-2.0")

    def test_importing_it_imports_no_model_library(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import hayfind.voyage_model; "
                "print(','.join(sorted(m for m in sys.modules if m.split('.')[0] in %r)))" % (MODEL_LIBS,))
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(SRC)], capture_output=True, text=True,
                           timeout=60, env={"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/var/empty")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
