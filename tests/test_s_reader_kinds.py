"""test_s_reader_kinds.py: which endings have a reader of their own, and when each is on (readers/kinds.py).

    scripts/run-tests.sh test_s_reader_kinds
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from unittest import mock

from _harness import READERS, SRC, require_temp_home, stub_module, temp_tree
_T = temp_tree("ls-kinds-")
require_temp_home("test_s_reader_kinds")

from hayfind.readers import files, kinds as K, tables_guard  # noqa: E402

CHILD = ("archive", "charset", "child", "decode", "fetched", "iwork", "kinds", "legacy", "mail", "markup", "page", "saved", "sheets",
         "slides", "sniff", "start", "tables_guard", "unpack", "watch", "xml_parts")


class TestKinds(unittest.TestCase):
    def test_the_table(self):
        for e, k in K.KINDS.items():
            self.assertTrue(e.startswith(".") and e == e.lower(), e)
            self.assertTrue(k.container and set(k.container) <= {
                K.ZIP, K.OLE, K.PACKAGE, K.PLIST, K.TEXT, K.MAIL, K.TAR, K.PACKED}, e)
            self.assertTrue(k.guarded or not k.is_table, "%s has rows and no check for password tables" % e)
        self.assertEqual({e for e, k in K.KINDS.items() if k.is_table},
                         {".xlsx", ".xlsm", ".ods", ".csv", ".tsv", ".xls", ".numbers"})

    def test_none_is_an_ending_the_files_reader_has(self):
        self.assertEqual(set(K.KINDS) & set(files.KIND), set())

    def test_an_ending(self):
        for name, e in (("a/Orders.XLSX", ".xlsx"), ("a.tar.gz", ".tar.gz"), ("A.Tar.BZ2", ".tar.bz2"), ("a.gz", ".gz"),
                        ("a.csv.gz", ".gz"), ("a.tar.7z", ".7z"), (".key", ""), ("a", ""), ("x.zip/a", "")):
            self.assertEqual(K.ending(name), e, name)
        for e in K.KINDS:
            self.assertEqual(K.ending("a" + e), e)

    def test_the_endings_for_a_name_in_a_question(self):
        got = K.endings()
        self.assertEqual({"." + e for e in got}, set(K.KINDS))
        self.assertLess(got.index("tar.gz"), got.index("tar"))
        self.assertLess(got.index("tar.gz"), got.index("gz"))

    def test_on_only_when_its_module_is_there(self):
        with mock.patch.object(tables_guard, "READY", True), mock.patch.object(K, "ARCHIVES_READY", True):
            for k in set(K.KINDS.values()):
                self.assertEqual(K.is_on(k), (READERS / (k.module + ".py")).exists(), k.kind)
            with mock.patch.object(K, "_there", lambda module: module == "slides"):
                self.assertEqual(K.kind_of("Talk.PPTX").kind, "slides")
                self.assertIsNone(K.kind_of("a.xlsx"))
            self.assertIsNone(K.kind_of("a.docx"))

    def test_archives_have_a_switch(self):
        """Their reader's module alone doesn't switch them on."""
        self.assertTrue((READERS / "archive.py").exists())
        self.assertIs(K.ARCHIVES_READY, True)
        for ready in (False, None, 1, "yes"):
            with mock.patch.object(K, "ARCHIVES_READY", ready):
                self.assertFalse(any(K.is_on(k) for k in K.KINDS.values() if k.kind == K.ARCHIVE))
                self.assertIsNone(K.kind_of("a.tar.gz"))
        with mock.patch.object(K, "ARCHIVES_READY", True):
            self.assertEqual(K.kind_of("a.tar.gz").module, "archive")

    def test_a_guarded_kind_is_off_while_the_check_is_a_stand_in(self):
        with mock.patch.object(K, "_there", lambda _module: True), mock.patch.object(K, "ARCHIVES_READY", True):
            for ready in (False, None, 1, "yes"):
                with mock.patch.object(tables_guard, "READY", ready):
                    self.assertEqual({k.kind for k in K.KINDS.values() if K.is_on(k)},
                                     {k.kind for k in K.KINDS.values() if not k.guarded})
            with stub_module("hayfind.readers.tables_guard", None):
                self.assertIsNone(K.kind_of("a.xlsx"))
            with mock.patch.object(tables_guard, "READY", True):
                self.assertTrue(all(map(K.is_on, K.KINDS.values())))


class TestTheChildsModules(unittest.TestCase):
    def test_they_start_without_the_home(self):
        """A reader's process never sees the home folder: none of these may load the profile, the guard or a package. Of
        hayfind they load each other and cuts.py, which loads nothing else of it."""
        code = ("import sys; sys.path.insert(0, sys.argv[1]); before = set(sys.modules)\n"
                "import importlib\nfor m in sys.argv[2:]: importlib.import_module('hayfind.readers.' + m)\n"
                "print(' '.join(m for m in sys.modules if m.startswith('hayfind')))\n"
                "print(' '.join(m for m in sys.modules if 'site-packages' in (getattr(sys.modules[m], '__file__', '') "
                "or '')))")
        got = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(SRC)] + list(CHILD), check=True,
                             timeout=60, stdout=subprocess.PIPE, universal_newlines=True, env={}).stdout.split("\n")
        self.assertEqual(set(got[0].split()), {"hayfind", "hayfind.cuts", "hayfind.readers"} | {
            "hayfind.readers." + m for m in CHILD})
        self.assertEqual(got[1], "")


if __name__ == "__main__":
    unittest.main()
