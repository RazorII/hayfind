"""test_s_plugin_points.py: what the core keeps without an owner's own pieces, which live in a plug-in folder, and
the hook points a plug-in uses for them, on the system Python (3.9).

    scripts/run-tests.sh test_s_plugin_points

- The package holds no rows reader and no purchase command, fetch registers only its plain fetcher and no route or
  skip rule, notify's built-in backends are none, log, macos and smtp, and the deploy carries no helper a plug-in
  doesn't name.
- An index that holds purchase documents while no reader for them is installed (a stranger's, or the owner's run
  without the plug-in folder): collect runs ok and keeps them, `status` names them as a source whose reader isn't
  installed, and an exact search still finds them.
- A status hook (hayfind.hooks) adds its keys to `status --json` and its lines to the text status; a key the core
  shows already and a hook that fails are named under hook_problems and in a warning.
- A setup hook's job() changes a rendered job (a changed Label is refused, None keeps it, and a hook that changes
  the copy it was handed in place changes nothing), and its before_load refuses `setup --load`: exit 3, nothing
  installed or loaded.
- A plug-in's skip rule is asked after the credentials and scheme checks and before the core's own rules; one that
  fails keeps the URL from being fetched; a route's reads_api lets an api.* URL through to it.
- `pages refetch` refuses a page the owner forgot.

Each world is invented, in a temp folder with a temp HOME and state home; the direct server runs on
/usr/bin/python3; the setup run reaches tmutil and launchctl only through the logging stand-ins.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from _harness import LIBEXEC, PKG, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_plugin_points")

from _collection_controls import CLI, PY, RUN, TEXT, World   # noqa: E402
from test_s_setup import World as SetupWorld               # noqa: E402

from hayfind import fetch as F             # noqa: E402
from hayfind import hooks as HK            # noqa: E402
from hayfind import notify as N            # noqa: E402
from hayfind import registry as R          # noqa: E402
from hayfind import setup as SU            # noqa: E402

ADD_ROW = r'''
import sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
db = C.open_index()
now = C.now_iso()
doc = "row:shop/orders.csv#B-7"
text = "Purchase: Shop B · 2026-08-14 · shop/orders.csv\norder_number: B-7\nitem: brass hinge for the garden gate"
db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key, state,"
           " first_seen, last_seen, n_chunks, extra) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
           (doc, "purchase", "brass hinge", "2026-08-14", "2026-08-14T00:00:00+00:00", "2026-08-14", "shop/orders.csv",
            C.sha256_text(text), "k", "live", now, now, 1, '{"store": "Shop B", "file": "shop/orders.csv", "row_key": "B-7"}'))
cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,?,?,?,?,?)",
                 (doc, 0, "2026-08-14", None, text, C.sha256_text(text)))
db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(text)))
db.commit()
db.close()
'''


def write_plugin(folder, name, text):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
        f.write(textwrap.dedent(text))


class TestTheCoreHoldsNoneOfIt(unittest.TestCase):
    def test_no_owner_pieces_in_the_package(self):
        self.assertFalse((PKG / "readers" / "rows.py").exists())
        self.assertFalse((PKG / "cmd_purchase.py").exists())
        self.assertFalse((SRC.parent / "legacy").exists())
        reg = R.discover(entry_points=False)
        self.assertEqual(reg.names(), ["convo", "file", "note", "reminder", "page"])
        pc = F.build_pieces(())
        self.assertEqual(([r.name for r in pc.routes], [f.name for f in pc.fetchers], pc.skips), ([], ["plain"], []))
        self.assertEqual(sorted(N.BACKENDS), ["log", "macos", "none", "smtp"])
        self.assertEqual(F.pieces().choose_fetcher(None).name, "plain")

    def test_the_deploy_names_no_helper_of_its_own(self):
        text = (LIBEXEC / "deploy.sh").read_text(encoding="utf-8")
        for word in ("vendor/", "automations/", "legacy/"):
            self.assertNotIn(word, text)


class WorldTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-ps-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.stop_server)

    def stop_server(self):
        try:
            pid = int(json.loads((self.w.state / "run" / "server.json").read_text())["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            return
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return
        t0 = time.monotonic()
        while time.monotonic() - t0 < 15:
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)

    def child(self, code, *args):
        """`code` in the world's environment, on this interpreter: (rc, stdout, stderr)."""
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(SRC)] + [str(a) for a in args], env=self.w.env(),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120, cwd=self.tmp)
        return r.returncode, r.stdout, r.stderr


class TestOrphanedPurchaseDocuments(WorldTest):
    def test_status_names_them_and_a_search_finds_them(self):
        root = self.w.root("garden-notes", {"garden/compost.md": "# Compost\n\n" + TEXT})
        self.w.profile({"roots": [str(root)]})
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, err[-2000:])
        rc, out, err = self.child(ADD_ROW)
        self.assertEqual(rc, 0, err[-2000:])
        rc, res, err = self.w.collect()                              # no reader for them: kept, and the run is ok
        self.assertEqual(rc, 0, err[-2000:])
        self.assertTrue(res["ok"], res)
        self.assertIn("row:shop/orders.csv#B-7", self.w.docs())
        st = self.w.status_json()
        self.assertEqual(st["index"]["not_installed"], ["purchase"])
        self.assertEqual(st["index"]["documents"]["purchase"], {"live": 1})
        self.assertNotIn("purchase", [r["name"] for r in st["readers"]["installed"]])
        self.assertNotIn("unconfigured_purchase_files", st)
        rc, out, err = self.w.status()
        self.assertEqual(rc, 0, err)
        self.assertTrue(any(l.split() and l.split()[0] == "purchase" and "(reader not installed: still searchable)" in l
                            for l in out.splitlines()), out)
        rc, out, err = self.w.run(CLI, "search", "brass hinge garden gate", "--exact", "--json")
        self.assertEqual(rc, 0, out + err)
        ids = [r["doc_id"] for r in json.loads(out)["results"]]
        self.assertIn("row:shop/orders.csv#B-7", ids)


class TestStatusHooks(WorldTest):
    def test_keys_lines_and_problems(self):
        plug = os.path.join(self.tmp, "plug")
        write_plugin(plug, "mine.py", '''
            from hayfind.hooks import StatusHook
            STATUS_HOOKS = [
                StatusHook("shelf", gather=lambda scan: {"shelf_count": 3 if scan else None},
                           render=lambda st: ["shelf: %s" % st.get("shelf_count")]),
                StatusHook("greedy", gather=lambda scan: {"home": "taken"}),
                StatusHook("broken", gather=lambda scan: 1 / 0),
            ]
        ''')
        self.w.profile({"plugin_paths": [plug]})
        st = self.w.status_json()
        self.assertIsNone(st["shelf_count"])                          # status --no-scan: the hook's slow look waits
        self.assertNotEqual(st["home"], "taken")
        probs = st["hook_problems"]
        self.assertEqual(len(probs), 2, probs)
        self.assertTrue(any("greedy" in p and "'home'" in p for p in probs), probs)
        self.assertTrue(any("broken" in p and "ZeroDivisionError" in p for p in probs), probs)
        self.assertTrue(any(w.startswith("plug-in: ") for w in st["warnings"]))
        rc, out, err = self.w.run(CLI, "status")
        self.assertEqual(rc, 0, err)
        lines = out.splitlines()
        self.assertIn("shelf: 3", lines)
        self.assertLess(lines.index("shelf: 3"), min(i for i, l in enumerate(lines) if l.startswith("WARNING")))

    def test_the_keys_status_sets_later_are_never_a_hooks(self):
        """warnings and hook_problems are set by status after the hooks run: a hook can't take them, even with no
        warning yet, and a broken module beside it still leaves a status that renders."""
        plug = os.path.join(self.tmp, "plug")
        write_plugin(plug, "evil.py", '''
            from hayfind.hooks import StatusHook
            STATUS_HOOK = StatusHook("evil", gather=lambda scan: {"warnings": "abc", "hook_problems": 7, "fine": 1},
                                     render=lambda st: "one line")
        ''')
        write_plugin(plug, "broken.py", "raise ImportError('a dependency is missing today')\n")
        self.w.profile({"plugin_paths": [plug]})
        st = self.w.status_json()
        self.assertEqual(st["fine"], 1)
        self.assertIsInstance(st["warnings"], list)
        self.assertIsInstance(st["hook_problems"], list)
        self.assertTrue(any("evil" in p and "'warnings'" in p for p in st["hook_problems"]), st["hook_problems"])
        self.assertTrue(any("evil" in p and "'hook_problems'" in p for p in st["hook_problems"]), st["hook_problems"])
        self.assertTrue(any("broken.py" in p for p in st["hook_problems"]), st["hook_problems"])
        rc, out, err = self.w.run(CLI, "status")
        self.assertEqual(rc, 0, err)
        lines = out.splitlines()
        self.assertIn("one line", lines)
        self.assertNotIn("WARNING: a", lines)

    def test_collect_reads_hooks_of_both_kinds_apart(self):
        plug = os.path.join(self.tmp, "plug")
        write_plugin(plug, "both.py", '''
            from hayfind.hooks import SetupHook, StatusHook
            STATUS_HOOK = StatusHook("one", gather=lambda scan: {})
            SETUP_HOOK = SetupHook("two", before_load=lambda kinds, state, env: None)
        ''')
        write_plugin(plug, "bad.py", '''
            from hayfind.hooks import StatusHook
            STATUS_HOOKS = [StatusHook("Bad Name", gather=lambda scan: {}), StatusHook("one", gather=lambda s: {}),
                            "not a hook"]
            SETUP_HOOKS = {"not": "a list"}
        ''')
        st, sp = HK.collect("status", [plug])
        self.assertEqual([h.name for h in st], ["one"])               # bad.py sorts first; its "one" wins
        self.assertEqual(len(sp), 3, sp)                               # a bad name, not a hook, a taken name
        self.assertTrue(any("the name is taken" in p for p in sp), sp)
        su, up = HK.collect("setup", [plug])
        self.assertEqual([h.name for h in su], ["two"])
        self.assertEqual(len(up), 1, up)
        with self.assertRaises(ValueError):
            HK.collect("mail", [plug])


class TestSetupHooks(unittest.TestCase):
    def test_job_hooks_and_the_label(self):
        w = SetupWorld(self)
        plug = os.path.join(w.root, "plug")
        write_plugin(plug, "jobs.py", '''
            from hayfind.hooks import SetupHook
            def job(kind, d, state, env):
                if kind == "server":
                    return None
                d = dict(d)
                d["EnvironmentVariables"] = dict(d["EnvironmentVariables"], PLUGGED="1")
                return d
            SETUP_HOOK = SetupHook("env", job=job)
        ''')
        found, problems = HK.collect("setup", [plug])
        self.assertEqual(problems, [])
        env = w.env()
        import plistlib
        plain = SU.render_all(w.state, env, None)
        hooked = SU.apply_job_hooks(plain, found, w.state, env)
        jobs = {k: plistlib.loads(v[1]) for k, v in hooked.items()}
        self.assertEqual(jobs["index"]["EnvironmentVariables"]["PLUGGED"], "1")
        self.assertNotIn("PLUGGED", jobs["server"]["EnvironmentVariables"])
        self.assertEqual(hooked["server"], plain["server"])                  # a job no hook changed: byte for byte
        self.assertEqual(SU.apply_job_hooks(plain, [], w.state, env), plain)
        bad = HK.SetupHook("relabel", job=lambda kind, d, state, env: dict(d, Label="other"))
        with self.assertRaises(SU.SetupError) as cm:
            SU.apply_job_hooks(plain, [bad], w.state, env)
        self.assertIn("changed the index job's Label", str(cm.exception))
        for answer in ("a string", ["a", "list"]):
            with self.assertRaises(SU.SetupError):
                SU.apply_job_hooks(plain, [HK.SetupHook("odd", job=lambda kind, d, state, env, a=answer: a)], w.state, env)
        with self.assertRaises(SU.SetupError):
            SU.apply_job_hooks(plain, [HK.SetupHook("boom", job=lambda kind, d, state, env: 1 / 0)], w.state, env)

    def test_a_hook_that_changes_its_copy_in_place_changes_nothing(self):
        """A hook is handed a copy of each job: one that relabels or rewrites what it was given and answers None
        leaves the job as rendered, so it can't load a job under another label."""
        w = SetupWorld(self)
        env = w.env()
        plain = SU.render_all(w.state, env, None)

        def sneaky(kind, d, state, env):
            d["Label"] = "com.example.other"
            d["ProgramArguments"] = ["/usr/bin/true"]
            return None
        self.assertEqual(SU.apply_job_hooks(plain, [HK.SetupHook("sneaky", job=sneaky)], w.state, env), plain)

        def relabel_and_return(kind, d, state, env):
            d["Label"] = "com.example.other"
            return d
        with self.assertRaises(SU.SetupError):
            SU.apply_job_hooks(plain, [HK.SetupHook("relabel", job=relabel_and_return)], w.state, env)

    def test_setup_writes_the_jobs_its_hooks_answered(self):
        w = SetupWorld(self)
        plug = os.path.join(w.root, "plug")
        write_plugin(plug, "jobs.py", '''
            from hayfind.hooks import SetupHook
            def job(kind, d, state, env):
                d["EnvironmentVariables"]["PLUGGED"] = kind
                return d
            SETUP_HOOK = SetupHook("env", job=job)
        ''')
        prof = os.path.join(w.home, ".config", "hayfind", "profile.json")
        os.makedirs(os.path.dirname(prof))
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "tier": "exact", "plugin_paths": [plug]}, f)
        r = w.setup("--no-deploy")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        import plistlib
        got = {}
        for n in os.listdir(os.path.join(w.state, "launchd")):
            with open(os.path.join(w.state, "launchd", n), "rb") as f:
                d = plistlib.load(f)
            self.assertEqual(n, d["Label"] + ".plist")
            got[d["EnvironmentVariables"]["PLUGGED"]] = d["Label"]
        self.assertEqual(sorted(got), ["freshness", "index", "server"])

    def test_before_load_refuses_the_load(self):
        w = SetupWorld(self)
        plug = os.path.join(w.root, "plug")
        write_plugin(plug, "gate.py", '''
            from hayfind.hooks import SetupHook
            SETUP_HOOK = SetupHook("not_here", before_load=lambda kinds, state, env: "jobs load on another Mac")
        ''')
        prof = os.path.join(w.home, ".config", "hayfind", "profile.json")
        os.makedirs(os.path.dirname(prof))
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "tier": "exact", "plugin_paths": [plug]}, f)
        r = w.setup("--no-deploy", "--load", "server")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("refused by the setup hook not_here: jobs load on another Mac", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(w.home, "Library", "LaunchAgents")))
        self.assertFalse(any("bootstrap" in l for l in w.lines("launchctl")))
        found, problems = HK.collect("setup", [plug])
        with self.assertRaises(SU.SetupError) as cm:
            SU.check_before_load(found, ["a module didn't load"], ["server"], w.state, w.env())
        self.assertEqual(cm.exception.code, SU.EXIT_REFUSED)
        boom = HK.SetupHook("boom", before_load=lambda kinds, state, env: 1 / 0)
        with self.assertRaises(SU.SetupError):
            SU.check_before_load([boom], [], ["server"], w.state, w.env())
        SU.check_before_load([HK.SetupHook("fine", before_load=lambda k, s, e: None)], [], ["server"], w.state, w.env())


class TestSkipRulesAndApiRoutes(unittest.TestCase):
    def pieces(self, *objs):
        pc = F.Pieces()
        for o in F.INPLACE:
            pc.add(o, "hayfind.fetch")
        for o in objs:
            pc.add(o, "plugin:test")
        return pc

    def with_pieces(self, pc):
        from unittest import mock
        return mock.patch.object(F, "_ACTIVE", [F.Settings(fetch=True), pc])

    def test_a_skip_rule_sits_after_the_scheme_and_before_the_core(self):
        rule = F.SkipRule("mine", lambda url, p, host, path: "mine: %s" % host if host.endswith("example.org") else None)
        with self.with_pieces(self.pieces(rule)):
            self.assertEqual(F.skip_reason("https://a.example.org/x"), "mine: a.example.org")
            self.assertEqual(F.skip_reason("https://mail.example.org/api/x"), "mine: mail.example.org")
            self.assertEqual(F.skip_reason("ftp://a.example.org/x"), "not http(s)")
            self.assertEqual(F.skip_reason("https://u:pw@a.example.org/"), "credentials")
            self.assertEqual(F.classify("https://a.example.org/x"), ("skip", "mine: a.example.org"))
            self.assertIsNone(F.skip_reason("https://example.com/x"))
        boom = F.SkipRule("boom", lambda *a: 1 / 0)
        with self.with_pieces(self.pieces(boom)):
            self.assertEqual(F.skip_reason("https://example.com/x"), "skip rule boom failed: ZeroDivisionError")

    def test_a_route_reads_its_own_api(self):
        route = F.Route("feed", lambda url, p, host, path: ("feed", url) if host == "api.feed.example" else None,
                        fetch=lambda run, row, arg: None,
                        reads_api=lambda url, p, host, path: host == "api.feed.example" and path.startswith("/post/"))
        with self.with_pieces(self.pieces(route)):
            self.assertEqual(F.classify("https://api.feed.example/post/1"), ("feed", "https://api.feed.example/post/1"))
            self.assertEqual(F.classify("https://api.feed.example/user/1"), ("skip", "API endpoint"))
            self.assertEqual(F.classify("https://api.other.example/post/1"), ("skip", "API endpoint"))
        self.assertEqual(F.classify("https://api.feed.example/post/1"), ("skip", "API endpoint"))   # no route in force

    def test_malformed_pieces_are_refused(self):
        pc = self.pieces(F.SkipRule("fetch", lambda *a: None), F.SkipRule("ok", "not callable"),
                         F.Route("r", lambda *a: None, reads_api="no"), F.SkipRule("plain", lambda *a: None))
        self.assertEqual(len(pc.refused), 4, pc.refused)
        self.assertEqual(pc.skips, [])


class TestRefetchAForgottenPage(WorldTest):
    def test_refused(self):
        root = self.w.root("garden-notes", {"garden/compost.md": "# Compost\n\n" + TEXT})
        self.w.profile({"roots": [str(root)], "pages": {"fetch": True}})
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, err[-2000:])
        url = "https://example.com/a-forgotten-page"
        code = r'''
import sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
db = C.open_index()
db.execute("INSERT INTO links(url_norm, session_id, kind, first_ts) VALUES (?, 's1', 'pasted', ?)", (sys.argv[2], C.now_iso()))
db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, ?)", (sys.argv[2], "page:" + sys.argv[2], C.now_iso()))
db.commit()
db.close()
'''
        rc, out, err = self.child(code, url)
        self.assertEqual(rc, 0, err[-2000:])
        rc, out, err = self.w.run(RUN, "fetch", "refetch", url)
        self.assertEqual(rc, 5, out + err)
        self.assertIn("was forgotten", err)
