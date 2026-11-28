"""test_v_reader_plugin.py: a plug-in reader end to end, on fake models. The example reader of
docs/contracts.md (every .txt file under one folder) sits in a folder outside this tree that the profile's
plugin_paths names; the built-in readers' invented world is beside it.

    collect --all (the CLI, /usr/bin/python3) → embed main and challenger (venv) → searches through the CLI,
    exact, fast and full (the last two through the direct server) → a mark → the profile drops the plug-in →
    the same documents found in all three modes by the server that was already running → server stop →
    collect again → found in all three modes and by name → replay → status

Fake models only (HAYFIND_FAKE_MODELS=1), no network, no real state: the world and the temp tree are
test_v_e2e's (imported for them, never run from here), deleted at the end with the server it started.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import unittest

from _harness import LIBEXEC, ROOT  # noqa: E402
import test_v_e2e as E          # noqa: E402  (its invented world, its temp tree, its way of running the CLI)
import _owner                   # noqa: E402
import _reader_plugin as PL     # noqa: E402

PLUGINS = E._T / "plugins"
TEXTS = E._T / "texts"
PROFILE = E._T / "profile.json"
os.environ["HAYFIND_PROFILE"] = str(PROFILE)       # every child gets it; E's cleanup removes the whole tree
PL.write_plugin(PLUGINS)
PL.write_profile(PROFILE, [PLUGINS], TEXTS)

from hayfind import common as C            # noqa: E402

HAVE_VENV = E.HAVE_VENV
cli, run = E.cli, E.run
FESTIVAL = "textdir:garden/festival.txt"
KETTLE = "textdir:shopping.txt"
Q_FESTIVAL = "quokka lantern festival glows violet marmalade lighthouse"
Q_KETTLE = "cast iron kettle saffron candles"


@unittest.skipUnless(HAVE_VENV, "needs the venv (numpy, sqlite_vec)")
class TestPluginReaderEndToEnd(unittest.TestCase):
    """Built once; the tests run in name order and the last one uninstalls the plug-in."""

    @classmethod
    def setUpClass(cls):
        E.build_world()
        (TEXTS / "garden").mkdir(parents=True)
        (TEXTS / "garden" / "festival.txt").write_text(
            "The quokka lantern festival glows violet beside the marmalade lighthouse.\n", encoding="utf-8")
        (TEXTS / "shopping.txt").write_text("Buy a cast iron kettle and seven saffron candles.\n", encoding="utf-8")
        PL.prepare_index(C.P.index_db, C.now_iso())
        rc, out, err = cli("collect", "--all", "--json")
        assert rc == 0, "collect failed (%d): %s %s" % (rc, out[-2000:], err[-2000:])
        cls.collect = json.loads(out)
        for model in ("main", "challenger"):
            rc, out, err = run([sys.executable, str(LIBEXEC / "hayfind-run"), "embed", "run", "--model", model,
                                "--full", "--wait-gpu", "1"])
            assert rc == 0, "embed %s failed (%d): %s %s" % (model, rc, out[-2000:], err[-2000:])

    @classmethod
    def tearDownClass(cls):
        cli("server", "stop")

    def index(self):
        db = sqlite3.connect("file:%s?mode=ro" % C.P.index_db, uri=True)
        self.addCleanup(db.close)
        return db

    def search(self, query, *flags, **extra):
        rc, out, err = cli("search", query, "--json", "--asker", "test", *flags, **extra)
        self.assertIn(rc, (0, 1), "search %r failed (%d): %s" % (query, rc, err[-1500:]))
        return json.loads(out)

    def ids(self, resp):
        return [r["doc_id"] for r in resp.get("results") or []]

    def status(self):
        rc, out, err = cli("status", "--json", "--no-scan")
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    # ---------------------------------------------------------------- installed

    def test_a_the_plugin_outside_this_tree_was_collected(self):
        self.assertFalse(str(PLUGINS).startswith(os.path.realpath(str(ROOT)) + os.sep))
        self.assertTrue(self.collect["ok"], self.collect)
        self.assertNotIn("readers_refused", self.collect)
        by_src = dict(self.index().execute("SELECT source, COUNT(*) FROM documents GROUP BY source"))
        self.assertEqual(by_src.get("textdir"), 2, by_src)
        for s in E.installed(("convo", "file", "purchase", "note", "reminder")):
            self.assertGreater(by_src.get(s, 0), 0, s)
        readers = self.status()["readers"]
        mine = [r for r in readers["installed"] if r["name"] == "textdir"]
        self.assertEqual(mine, [{"name": "textdir", "origin": "plugin:%s" % (PLUGINS / "textdir.py"), "permissions": []}])
        self.assertEqual(readers["refused"], [])

    def test_b_found_in_every_mode(self):
        for flags in ((), ("--fast",), ("--exact",)):
            q = '"quokka lantern festival"' if flags == ("--exact",) else Q_FESTIVAL
            resp = self.search(q, *flags)
            top = resp["results"][0]
            self.assertEqual(top["doc_id"], FESTIVAL, (flags, self.ids(resp)[:5]))
            self.assertEqual((top["source"], top["text"]), ("textdir", {"folder": "garden"}), flags)
            self.assertFalse(top["snippet"].startswith("Text: "), top["snippet"])
            for key in ("session", "page", "note", "reminder") + (("row",) if _owner.HAVE else ()):
                self.assertIn(key, top)                  # row: only with a purchase reader plug-in

    def test_c_by_name_and_alias(self):
        resp = self.search(Q_KETTLE, "--source", "txt")
        self.assertEqual(set(self.ids(resp)), {KETTLE, FESTIVAL})
        resp = self.search(Q_KETTLE, "--source", "files")
        self.assertNotIn(KETTLE, self.ids(resp))
        rc, out, _ = cli("search", Q_KETTLE)
        self.assertEqual(rc, 0)
        self.assertIn("shopping.txt · texts", out)

    # ---------------------------------------------------------------- after it is uninstalled

    def test_z_uninstalled_still_searchable_everywhere(self):
        resp = self.search(Q_FESTIVAL, CLAUDE_CODE_SESSION_ID="55555555-eeee-4eee-8eee-000000000055")
        sid = resp["search_id"]
        rc, out, err = cli("mark", sid, "used", "1", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["doc_ids"], [FESTIVAL])
        PL.write_profile(PROFILE, [], None)                               # the plug-in is gone
        for flags in ((), ("--fast",), ("--exact",)):                     # the server that ran before, still up
            q = '"quokka lantern festival"' if flags == ("--exact",) else Q_FESTIVAL
            resp = self.search(q, *flags)
            self.assertEqual(self.ids(resp)[0], FESTIVAL, ("same server", flags, self.ids(resp)[:5]))
            self.assertNotIn("text", resp["results"][0], flags)
        rc, _, err = cli("server", "stop")
        self.assertEqual(rc, 0, err)
        rc, out, err = cli("collect", "--all", "--json")
        self.assertEqual(rc, 0, "collect failed: %s %s" % (out[-1500:], err[-1500:]))
        res = json.loads(out)
        self.assertEqual(res.get("docs_deleted", 0), 0, res)
        db = self.index()
        self.assertEqual(db.execute("SELECT COUNT(*) FROM documents WHERE source='textdir'").fetchone()[0], 2)
        st = self.status()
        self.assertEqual(st["index"]["not_installed"], ["textdir"])
        self.assertNotIn("textdir", [r["name"] for r in st["readers"]["installed"]])
        rc, out, _ = cli("status", "--no-scan")
        self.assertIn("(reader not installed: still searchable)", out)
        for flags in ((), ("--fast",), ("--exact",)):
            q = '"quokka lantern festival"' if flags == ("--exact",) else Q_FESTIVAL
            resp = self.search(q, *flags)
            self.assertEqual(self.ids(resp)[0], FESTIVAL, (flags, self.ids(resp)[:5]))
            self.assertNotIn("text", resp["results"][0])
        for flags in ((), ("--fast",), ("--exact",)):
            ids = self.ids(self.search(Q_KETTLE, "--source", "textdir", *flags))
            self.assertEqual(ids[0], KETTLE, flags)
            self.assertTrue(set(ids) <= {KETTLE, FESTIVAL}, (flags, ids))
        rc, _, err = cli("search", Q_KETTLE, "--source", "txt")             # the alias went with the reader
        self.assertEqual(rc, 2, err)
        rc, _, err = cli("server", "stop")
        self.assertEqual(rc, 0, err)
        rc, _, err = cli("gpu", "wait-free", "--timeout", "30")
        self.assertEqual(rc, 0, err)
        rc, out, err = cli("replay", "--wait-gpu", "1")
        self.assertEqual(rc, 0, "replay failed: %s %s" % (out[-1500:], err[-1500:]))
        log = sqlite3.connect("file:%s?mode=ro" % C.P.log_db, uri=True)
        self.addCleanup(log.close)
        rows = dict(log.execute("SELECT method, rank FROM replays WHERE search_id=?", (sid,)).fetchall())
        self.assertEqual(len(rows), 4, rows)
        self.assertEqual(rows["vec:nemotron3-8b"], 1, rows)


if __name__ == "__main__":
    unittest.main()
