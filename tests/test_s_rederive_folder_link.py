"""test_s_rederive_folder_link.py: the re-derive gate never makes a document again through a symlinked folder, as the
walk never lists one, on /usr/bin/python3.

    scripts/run-tests.sh test_s_rederive_folder_link

The walk refuses a symlinked folder and never lists anything below it, so a path with a link among its folders is
never read by collect. files.rederive makes a document again from its path outside the walk: a document indexed
while docs/alias was a folder, then made again after docs/alias became a link into a node_modules folder, a hidden
folder, an exclude.dir_names folder or any other folder, would be read through the link. So rederive gives None for
such a path, as for any path the walk wouldn't list, while the files the links point to keep their own rules: one in
a skipped or hidden folder stays None by its own path, one in a plain folder is made again by its own path.

The world is test_s_collect's temp tree with _derived_checks' fake converters; every fixture is invented.
"""
from __future__ import annotations

import collections
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _derived_checks import C, D, files_reader, world, write_world   # noqa: E402
from hayfind import guard as G                                        # noqa: E402

TEXT = {"proj/node_modules/pkg/readme.md": "An invented package readme about descaling a kettle with vinegar.\n",
        ".hidden/diary/day.md": "An invented diary line about planting beans along the garden fence.\n",
        "build/out/report.md": "An invented build report about a bridge model made of pencils.\n",
        "plain/note.md": "An invented note about a lamp that flickers when the window is open.\n"}
LINKS = {"docs/alias": "../proj/node_modules/pkg", "docs/alias2": "../.hidden/diary", "docs/alias3": "../build/out",
         "docs/alias4": "../plain"}
THROUGH = {"docs/alias/readme.md": "proj/node_modules/pkg/readme.md", "docs/alias2/day.md": ".hidden/diary/day.md",
           "docs/alias3/report.md": "build/out/report.md", "docs/alias4/note.md": "plain/note.md"}


def root():
    return Path(files_reader._root())


class TestRederiveFolderLink(unittest.TestCase):
    def setUp(self):
        self.staging = Path(tempfile.mkdtemp(prefix="hf-rfl-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def plant(self):
        r = root()
        for rel, text in TEXT.items():
            (r / rel).parent.mkdir(parents=True, exist_ok=True)
            (r / rel).write_text(text)
        (r / "docs").mkdir(exist_ok=True)
        for rel, target in LINKS.items():
            os.symlink(target, str(r / rel))

    def made(self, rel):
        doc = files_reader.rederive("file:" + rel, self.staging)
        if doc is not None:
            D.take(doc.doc_id, doc.content_hash)
        return doc

    def skipping_build(self):
        """The profile's exclude.dir_names naming build, as the files reader takes it into SKIP_DIRS."""
        return mock.patch.object(files_reader, "SKIP_DIRS", set(files_reader.SKIP_DIRS) | {"build"})

    def test_the_walk_lists_nothing_through_a_symlinked_folder(self):
        with world() as t:
            write_world(t)
            self.plant()
            ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=self.staging)
            listed = [os.path.relpath(p, str(root())) for p, _st in G.walk(str(root()), ctx,
                                                                         skip_dirs=files_reader.SKIP_DIRS)]
            self.assertEqual([p for p in listed if p.startswith("docs/alias")], [])
            self.assertGreaterEqual(ctx.stats["refused"], len(LINKS))

    def test_a_path_through_a_symlinked_folder_is_not_made_again(self):
        with world() as t:
            write_world(t)
            self.plant()
            with self.skipping_build():
                for rel in THROUGH:
                    with self.subTest(path=rel):
                        self.assertIsNone(self.made(rel))
            self.assertEqual(D._MADE, {})

    def test_the_targets_keep_their_own_rules(self):
        with world() as t:
            write_world(t)
            self.plant()
            with self.skipping_build():
                for rel in ("proj/node_modules/pkg/readme.md", ".hidden/diary/day.md", "build/out/report.md"):
                    with self.subTest(path=rel):
                        self.assertIsNone(self.made(rel))
                doc = self.made("plain/note.md")
                self.assertIsNotNone(doc)
                self.assertEqual(doc.doc_id, "file:plain/note.md")
                self.assertIsNotNone(self.made("notes/plan.md"))             # the world's own file, as before
            self.assertEqual(D._MADE, {})

    def test_a_missing_folder_on_the_way_is_gone(self):
        with world() as t:
            write_world(t)
            self.assertIsNone(self.made("nowhere/at/all.md"))
            self.assertEqual(D._MADE, {})


if __name__ == "__main__":
    unittest.main()
