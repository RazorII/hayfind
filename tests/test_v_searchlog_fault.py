"""test_v_searchlog_fault.py: a search log that can't load never stops a search.

    scripts/run-tests.sh test_v_searchlog_fault

The server imports the log module late, when a search is to be logged, and a failure there (the module
missing, or without the initiators it checks a request against) leaves the answer intact with a
"not logged: <error>" note, as a failure inside record_search always did. test_s_cli_golden holds the
command line's side: its parser builds without the log module.

It runs the server as test_v_server does (its Tree: a temp state folder, fake models, a bound socket), with
hayfind.searchlog replaced before the server module loads.
"""
from __future__ import annotations

import unittest

import test_v_server as TV  # noqa: E402  (sets up the temp state folder and the fake models)

# The server, with hayfind.searchlog missing (None) or a module without INITIATORS.
MAIN = ("import sys, types; sys.path.insert(0, %r); import _harness; "
        "stub = None if sys.argv[1] == 'missing' else types.ModuleType('hayfind.searchlog'); "
        "sys.argv[1:2] = []; "
        "ctx = _harness.stub_module('hayfind.searchlog', stub); ctx.__enter__(); "   # kept: its exit restores
        "from hayfind import server; sys.exit(server.main(sys.argv[1:]))")


@unittest.skipUnless(TV.HAVE_VENV, "needs the venv (numpy, sqlite-vec)")
class TestSearchWithoutTheLog(unittest.TestCase):
    def setUp(self):
        self.w = TV.Tree()
        self.addCleanup(self.w.close)
        self.w.standard()
        self.assertEqual(self.w.embed("--model", "main")[0], 0)

    def serve(self, how):
        w = self.w
        p = w.popen([TV.PY, "-c", MAIN % str(TV.HERE), how, "serve", "--bind", w.sock], name="server")
        self.assertTrue(w.wait_for(lambda: p.poll() is not None or self._pings(), timeout=20), w.err(p))
        self.assertIsNone(p.poll(), w.err(p))
        return p

    def _pings(self):
        try:
            return bool(self.w.ask({"v": 1, "op": "ping"}, timeout=5).get("ok"))
        except OSError:
            return False

    def check(self, how, error):
        self.serve(how)
        r = self.w.search("which butter churn fits the pantry", mode="fast")
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["results"][0]["doc_id"], "convo:" + TV.S1)
        self.assertIsNone(r["search_id"])
        self.assertIn("not logged: %s" % error, r["notes"])
        self.assertEqual(self.w.logged(), [])
        r = self.w.search("churn", log=False)                   # an unlogged search never touches the log
        self.assertTrue(r.get("ok"), r)
        self.assertNotIn("not logged: %s" % error, r["notes"])

    def test_a_missing_log_module(self):
        self.check("missing", "ModuleNotFoundError")

    def test_a_log_module_without_initiators(self):
        self.check("bare", "AttributeError")


if __name__ == "__main__":
    unittest.main()
