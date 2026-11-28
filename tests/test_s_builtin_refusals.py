"""test_s_builtin_refusals.py: a built-in reader that fails, on /usr/bin/python3.

discover(builtin_errors=...) itself is checked in _builtin_refusals.py (test_v_builtin_refusals runs the same
checks on the venv's Python). Here, too, the process's registry (sources.registry), which asks for "refuse":
a built-in whose module won't import is refused, never raised; the other readers load; `status` names it; its
documents stay searchable; and a collect run is not ok, scans the other readers and touches none of its
documents.

    scripts/run-tests.sh test_s_builtin_refusals
"""
from __future__ import annotations

import argparse
import importlib
import shutil
import unittest
from unittest import mock

import test_s_reader_specs as RS            # noqa: E402  (its Profile, Home and plug-in world; sets the env up)
import _owner                               # noqa: E402
from test_s_reader_specs import C, L, R, S  # noqa: E402
from hayfind import cmd_search             # noqa: E402
from hayfind import cmd_status             # noqa: E402
from hayfind import exact      # noqa: E402
from _builtin_refusals import BuiltinRefusalChecks   # noqa: E402

BROKEN = "hayfind.readers.pages"
WHY = "the pages reader is broken on purpose"


class TestBuiltinRefusals(BuiltinRefusalChecks, unittest.TestCase):
    pass


class TestARefusedBuiltinInAProcess(unittest.TestCase):
    def setUp(self):
        self.base = RS.tmpdir("hf-brp-")
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.plugins, self.root = RS.textdir_world(self.base)
        real = importlib.import_module

        def import_module(name, package=None):
            if name == BROKEN:
                raise ImportError(WHY)
            return real(name, package)

        self.broken = mock.patch.object(importlib, "import_module", import_module)
        self.addCleanup(S.registry, True)                # after the patch is gone: the real readers again

    def test_the_registry_refuses_it_and_keeps_the_rest(self):
        with self.broken:
            reg = S.registry(refresh=True)
        self.assertNotIn("page", reg)
        # the purchase rows come from a reader plug-in: there only when it is installed
        self.assertEqual(reg.names(), ["convo", "file"] + (["purchase"] if _owner.HAVE else []) + ["note", "reminder"])
        self.assertEqual([(e.code, e.origin) for e in reg.refused], [("import_failed", "builtin:" + BROKEN)])
        self.assertIn(WHY, str(reg.refused[0]))
        with self.assertRaises(R.RegistryError):                    # the registry itself still raises by default
            with self.broken:
                R.discover(entry_points=False)

    def test_status_names_it_and_a_search_goes_on(self):
        with RS.Home() as h:
            db = h.db()
            L.replace_doc(db, RS.doc("page:https://example.com/q", "page", "https://example.com/q",
                                     "Page: Quokkas · https://example.com/q\nviolet lanterns by the lighthouse",
                                     {"url": "https://example.com/q"}))
            db.commit()
            with self.broken:
                S.registry(refresh=True)
                st = cmd_status.gather_status(scan=False)
                text = cmd_status.render_status(st)
                a = argparse.Namespace(source=None, ws=None, exclude_session=None, include_self=False, since=None,
                                       until=None)
                scope, _ = cmd_search.build_scope(a)
                rdb = h.db(readonly=True)
                groups, strings, _ = exact.exact_groups(rdb, "violet lanterns", scope)
                res = exact.results(rdb, groups, strings, 5)
        self.assertEqual(len(st["readers"]["refused"]), 1)
        self.assertIn("import_failed: built-in reader %s failed to import" % BROKEN, st["readers"]["refused"][0])
        self.assertNotIn("page", [r["name"] for r in st["readers"]["installed"]])
        self.assertIn("reader refused: import_failed: built-in reader %s failed to import: ImportError: %s"
                      % (BROKEN, WHY), text.splitlines())
        self.assertEqual(st["index"]["not_installed"], ["page"])
        self.assertEqual([r["doc_id"] for r in res], ["page:https://example.com/q"])

    def test_a_collect_run_fails_and_leaves_its_documents(self):
        with RS.Profile([self.plugins], self.root), RS.Home() as h:
            db = h.db()
            L.replace_doc(db, RS.doc("page:https://example.com/q", "page", "https://example.com/q",
                                     "Page: Quokkas · https://example.com/q\nviolet lanterns",
                                     {"url": "https://example.com/q"}))
            db.commit()
            good = L.run(["textdir"])
            self.assertTrue(good["ok"], good)
            self.assertNotIn("readers_refused", good)
            with self.broken:
                S.registry(refresh=True)
                out = L.run(["textdir"])
                with self.assertRaises(ValueError):          # a refused reader can't be asked for by name
                    L.run(["page"])
            self.assertFalse(out["ok"])
            self.assertEqual(out.get("errors"), 1)
            self.assertEqual(out.get("docs_unchanged"), 2)            # the other readers still ran
            self.assertEqual(len(out["readers_refused"]), 1)
            self.assertIn(BROKEN, out["readers_refused"][0])
            self.assertIn("reader-refused", h.alerts)
            self.assertEqual(h.q("SELECT doc_id, state FROM documents WHERE source='page'"),
                             [("page:https://example.com/q", "live")])
            runs = h.q("SELECT ok FROM runs WHERE kind='collect' ORDER BY started, rowid")
            self.assertEqual([r[0] for r in runs], [1, 0])


if __name__ == "__main__":
    unittest.main()
