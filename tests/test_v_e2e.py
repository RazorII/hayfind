"""test_v_e2e.py: the end-to-end test on fake models.

    scripts/run-tests.sh test_v_e2e

One invented world, built once: two sessions (exchanges, links of all three kinds plus a URL that only
appeared in tool output, Read/Edit calls), md/pdf/docx/eml/html/rtf files including two byte-identical
copies and a Thai note, a NoteStore-shaped sqlite with gzipped protobuf bodies, a Reminders-shaped store,
the purchase CSVs with a joined orders file and the two ledger tables (test_s_collect's fixture builders), and
the linked pages. Then the real modules run in their real order, as the hourly job would:

    collect --all (the CLI, /usr/bin/python3) → pages fetch --all (in process, the batch fetcher stubbed) →
    collect --source page → embed run main and challenger (venv) → searches through the CLI, which
    spawns the direct server on a temp socket → mark, the inferred reword → server stop → replay → report

Fake models only (HAYFIND_FAKE_MODELS=1: a hashing bag of words and a token-overlap reranker), so the
queries share distinctive words with their answers. No network, no real state, no real model: the tree is
/tmp/ls-f-* (short, for the 104-byte socket limit) and is deleted at the end with the server it started.
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from _harness import HERE, LIBEXEC, SWEEP_DIR, require_temp_home, FIRST_ROOT_VAR  # noqa: E402

# This test always builds its own world, even under the selftest (which hands every test file a tree of its own
# anyway): the paths are set before common is imported, here and in every child.
from _harness import LEGACY_STATE  # noqa: E402  (the old engine's state folder, never spelled here)
_REAL_STATE = os.path.realpath(os.path.expanduser("~/" + os.path.basename(LEGACY_STATE)))
_T = Path(os.path.realpath(tempfile.mkdtemp(prefix="ls-f-", dir="/tmp")))
os.chmod(str(_T), 0o700)
_ENV = {"HAYFIND_HOME": str(_T / "home"), FIRST_ROOT_VAR: str(_T / "root"),
        "HAYFIND_PROJECTS": str(_T / "projects"), "HAYFIND_REM_DIR": str(_T / "rem"),
        "HAYFIND_GPU_DIR": str(_T / "gpu"), "HAYFIND_NOTES_DB": str(_T / "notes" / "NoteStore.sqlite")}
for _k, _v in _ENV.items():
    (Path(_v).parent if _k == "HAYFIND_NOTES_DB" else Path(_v)).mkdir(mode=0o700, parents=True, exist_ok=True)
    os.environ[_k] = _v
os.environ.update({"HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1", "HAYFIND_FAKE_BATTERY": "0",
                   "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_NO_AUTODEPLOY": "1",
                   "HAYFIND_VENV_PYTHON": sys.executable})
# Fetching is off unless the profile turns it on (pages.fetch); this world fetches the pages it links. The
# profile the runner gives is kept, with pages.fetch turned on in a copy, so its tags and tools still apply.
_PROF = (json.loads(Path(os.environ["HAYFIND_PROFILE"]).read_text()) if os.environ.get("HAYFIND_PROFILE")
         else {"contract": "profile", "contract_version": 1})
_PROF.setdefault("pages", {})["fetch"] = True
(_T / "profile.json").write_text(json.dumps(_PROF) + "\n")
os.environ.update(HAYFIND_PROFILE=str(_T / "profile.json"))
import _owner                                            # noqa: E402
_owner.use_owner_plugins(stand_in_fetcher=True)    # the owner's purchase rows, routes and page fetcher; else a
#                                                    batch fetcher plug-in of the tests' own (_owner.fetcher)
os.environ.pop("HAYFIND_APPLE_RAW", None)
os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
os.environ.pop("HAYFIND_ASKER", None)
if os.path.realpath(os.environ["HAYFIND_HOME"]) == _REAL_STATE:          # can't happen; belt and braces
    raise SystemExit("test_v_e2e refuses to run against the real %s (the old engine's state folder)" % _REAL_STATE)
require_temp_home("test_v_e2e")

try:
    import numpy                                         # noqa: F401
    import sqlite_vec                                    # noqa: F401
    HAVE_VENV = True
except ImportError:                                      # run on /usr/bin/python3 by mistake
    HAVE_VENV = False

from hayfind import common as C            # noqa: E402
from hayfind import fetch                  # noqa: E402
import test_s_collect as B       # noqa: E402  (its invented fixtures: sessions, files, rows, Notes, Reminders)

ENGINE_PY = "/usr/bin/python3"
CLI = str(LIBEXEC / "hayfind")
HOME_FILE = B.HOME_WS + "/appliances.md"
ARCHIVE_FILE = "_archive/appliances.md"
APPLIANCES = "# Dehumidifier\n\nThe zeolite dehumidifier cartridge regenerates overnight in a low oven.\n"
THAI_FILE = "notes/thai.md"
THAI_PHRASE = "\u0e40\u0e04\u0e23\u0e37\u0e48\u0e2d\u0e07\u0e1a\u0e14\u0e01\u0e32\u0e41\u0e1f"
REVIEW_URL = "https://reviews.example.net/grinder-x"
HELPER = "batch-helper.py"                    # the batch fetcher's helper script, a stub here
# Over 50 words (fewer is `thin`), each one once: the fake embedder is a plain bag of words, so a repeated
# filler sentence would drown the four words the query shares with it.
REVIEW_BODY = ("# Grinder X review\n\n## Burrs\n\nThe zirconia burr calibration uses a hexagonal key and holds "
               "its setting for months. Unboxing took minutes; the hopper sits snugly, dosing stays consistent, "
               "retention measured below half gram, motor hums quietly, stepless collar turns smoothly, cleaning "
               "requires brushing chute weekly, warranty covers three years, customer support answered "
               "promptly via email, shipping arrived early, packaging used recycled cardboard, verdict: "
               "recommended for espresso lovers wanting precision.")
GENERIC_BODY = "# A linked page\n\n" + "Ordinary filler words about nothing in particular here. " * 12
TOOL_ONLY = "tool-output.example.com"
S_REWORD = "33333333-cccc-47ae-86db-45a613771a57"         # a session that searches twice in a row
S_OTHER = "44444444-dddd-4116-8a3d-f4f99c27a14a"


def _cleanup():
    """Stop the server this run spawned (its pid is in run/server.json), then delete the tree."""
    info = _T / "home" / "run" / "server.json"
    try:
        pid = int(json.loads(info.read_text()).get("pid"))
        os.kill(pid, signal.SIGTERM)
        for _ in range(50):
            os.kill(pid, 0)
            time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    shutil.rmtree(str(_T), ignore_errors=True)


atexit.register(_cleanup)


class World(object):
    """What test_s_collect's builders expect of a tree: files_root, projects, notes, rem and write()."""

    def __init__(self, root):
        self.files_root, self.projects = root / "root", root / "projects"
        self.notes, self.rem = root / "notes" / "NoteStore.sqlite", root / "rem"

    def write(self, rel, data, base=None):
        p = (base or self.files_root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return p


def env(**extra):
    e = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_SESSION_ID", "HAYFIND_ASKER")}
    e.update({"PYTHONDONTWRITEBYTECODE": "1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    if SWEEP_DIR.is_dir():                               # the guard's lists, for the children too
        e["PYTHONPATH"] = os.pathsep.join(p for p in (e.get("PYTHONPATH"), str(SWEEP_DIR)) if p)
    e.update({k: v for k, v in extra.items() if v is not None})
    return e


def run(argv, timeout=300, **extra):
    r = subprocess.run(argv, capture_output=True, text=True, env=env(**extra), cwd=str(HERE), timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def cli(*args, **extra):
    return run([ENGINE_PY, CLI] + [str(a) for a in args], **extra)


class FakeBatchFetcher(object):
    """Stands in for fetch.RUNNER: Apple's probe answers, and every call of the batch fetcher's helper writes a
    snapshot with its front matter and prints one JSON line per URL. Anything else (Wayback) is a test failure."""

    def __init__(self):
        self.urls = []

    def run(self, argv, timeout):
        argv = [str(a) for a in argv]
        mark = fetch._CODE_MARK.encode()
        if argv[0] == fetch.CURL and argv[-1] == fetch.PROBE_URL:
            return 0, b"HTTP/2 200 \r\n\r\nSuccess" + mark + b"200", b""
        if len(argv) > 1 and argv[1].endswith(HELPER):
            i = argv.index("--out")
            urls, out = argv[2:i], Path(argv[i + 1])
            lines = []
            for u in urls:
                self.urls.append(u)
                body = REVIEW_BODY if u == REVIEW_URL else GENERIC_BODY
                title = "Grinder X review" if u == REVIEW_URL else "A linked page"
                path = out / fetch.pf_name(u)
                words = fetch.word_count(body)
                path.write_text("---\ntitle: %s\nurl: %s\nfetched_at: %s\nwords: %d\n---\n\n%s\n"
                                % (json.dumps(title), json.dumps(u), json.dumps("2026-10-02T03:00:00Z"), words, body),
                                encoding="utf-8")
                lines.append(json.dumps({"url": u, "status": "OK", "path": str(path), "title": title, "words": words,
                                         "notes": [], "http_status": 200}))
            return 0, ("\n".join(lines) + "\n").encode(), b""
        raise AssertionError("unexpected command in the e2e run: %r" % argv)


def build_world():
    t = World(_T)
    B.build_all(t)
    t.write(HOME_FILE, APPLIANCES)                      # two byte-identical copies: one hit, two locations
    t.write(ARCHIVE_FILE, APPLIANCES)
    t.write(THAI_FILE, "# \u0e01\u0e32\u0e41\u0e1f\n\n\u0e0b\u0e37\u0e49\u0e2d" + THAI_PHRASE + "\u0e43\u0e2b\u0e21\u0e48\u0e17\u0e35\u0e48\u0e15\u0e25\u0e32\u0e14\u0e19\u0e31\u0e14\u0e27\u0e31\u0e19\u0e40\u0e2a\u0e32\u0e23\u0e4c\n")
    return t


def installed(names):
    """`names` as this process's readers have them: the purchase rows only with a purchase reader plug-in."""
    return [n for n in names if _owner.HAVE or n != "purchase"]


@unittest.skipUnless(HAVE_VENV, "needs the venv (numpy, sqlite_vec)")
class TestEndToEnd(unittest.TestCase):
    """Built once in setUpClass; each test reads the same index. Searches log as asker `test`."""

    @classmethod
    def setUpClass(cls):
        cls.t = build_world()
        rc, out, err = cli("collect", "--all", "--json")
        assert rc == 0, "collect failed (%d): %s %s" % (rc, out[-2000:], err[-2000:])
        cls.collect = json.loads(out)
        cls.net = FakeBatchFetcher()
        tools = _T / "tools"
        tools.mkdir()
        pf_py, pf = tools / "pf-python", tools / HELPER
        for p in (pf_py, pf):
            p.write_text("# stub: FakeBatchFetcher answers instead\n")
        own = _owner.fetcher()
        with mock.patch.object(fetch, "RUNNER", cls.net), mock.patch.object(own, "PF_PYTHON", pf_py), \
                mock.patch.object(own, "pf_script", lambda: pf), mock.patch.object(fetch, "_sleep", lambda s: None):
            import contextlib
            import io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = fetch.main(["fetch", "--all"])
        assert rc == 0, "pages fetch failed: %s" % buf.getvalue()
        rc, out, err = cli("collect", "--source", "page", "--json")
        assert rc == 0, "collect --source page failed (%d): %s %s" % (rc, out[-2000:], err[-2000:])
        cls.collect_page = json.loads(out)
        for model in ("main", "challenger"):
            rc, out, err = run([sys.executable, str(LIBEXEC / "hayfind-run"), "embed", "run", "--model", model, "--full",
                                "--wait-gpu", "1"])
            assert rc == 0, "embed %s failed (%d): %s %s" % (model, rc, out[-2000:], err[-2000:])

    @classmethod
    def tearDownClass(cls):
        cli("server", "stop")

    # ---------------------------------------------------------------- helpers

    def index(self):
        db = sqlite3.connect("file:%s?mode=ro" % C.P.index_db, uri=True)
        self.addCleanup(db.close)
        return db

    def search(self, query, *flags, ok=True, **extra):
        rc, out, err = cli("search", query, "--json", "--asker", extra.pop("asker", "test"), *flags, **extra)
        if ok:
            self.assertIn(rc, (0, 1), "search %r failed (%d): %s" % (query, rc, err[-1500:]))
        try:
            resp = json.loads(out)
        except ValueError:
            self.fail("search %r printed no JSON (%d): %s %s" % (query, rc, out[-500:], err[-1500:]))
        return resp

    def ids(self, resp):
        return [r["doc_id"] for r in resp.get("results") or []]

    def tagged(self, ws):
        return {r[0] for r in self.index().execute("SELECT doc_id FROM doc_tags WHERE kind='ws' AND value=?", (ws,))}

    # ---------------------------------------------------------------- the build

    def test_a_build_covered_every_source(self):
        db = self.index()
        by_src = dict(db.execute("SELECT source, COUNT(*) FROM documents GROUP BY source"))
        for s in installed(tuple(C.SOURCES) + ("purchase",)):
            self.assertGreater(by_src.get(s, 0), 0, "no %s documents: %s" % (s, by_src))
        for s in installed(("convo", "file", "purchase", "note", "reminder")):
            self.assertEqual(self.collect.get("access." + s), "ok", self.collect)
        self.assertTrue(self.collect["ok"] and self.collect_page["ok"])
        self.assertEqual(self.collect.get("docs_deleted", 0), 0)
        self.assertIn(REVIEW_URL, self.net.urls)
        # the vectors: both spaces cover every chunk
        for key in ("nemotron3-8b", "f2llm-v2-4b"):
            cov = sorted(C.P.vec_dir.glob(key + "-*/coverage.json"))
            self.assertEqual(len(cov), 1, cov)
            c = json.loads(cov[0].read_text())
            self.assertEqual((c["missing"], c["covered"] > 0), (0, True), c)

    def test_a_links_three_kinds_and_never_tool_output(self):
        db = self.index()
        kinds = {k for (k,) in db.execute("SELECT DISTINCT kind FROM links WHERE session_id=?", (B.SID1,))}
        self.assertEqual(kinds, {"pasted", "fetched", "cited"})
        self.assertEqual(db.execute("SELECT COUNT(*) FROM links WHERE url_norm LIKE ?", ("%" + TOOL_ONLY + "%",))
                         .fetchone()[0], 0)
        self.assertNotIn(TOOL_ONLY, " ".join(self.net.urls))
        st = dict(db.execute("SELECT status, COUNT(*) FROM pages GROUP BY status"))
        self.assertGreaterEqual(st.get("ok", 0), 4, st)
        self.assertGreaterEqual(st.get("skipped", 0), 1, st)            # the ?token= URL: credentials, never fetched
        ops = {op for (op,) in db.execute("SELECT DISTINCT op FROM session_files WHERE session_id=?", (B.SID1,))}
        self.assertTrue({"read", "edit"} <= ops, ops)
        n = db.execute("SELECT n FROM session_files WHERE session_id=? AND op='edit' AND path LIKE '%plan.md'",
                       (B.SID1,)).fetchone()
        self.assertEqual(n, (2,))                                       # two Edit calls on one file

    # ---------------------------------------------------------------- searching

    def test_b_full_search_folds_duplicates(self):
        resp = self.search("zeolite dehumidifier cartridge regenerates overnight")
        self.assertEqual(resp["mode_used"], "full")
        self.assertIsInstance(resp["search_id"], int)
        top = resp["results"][0]
        self.assertEqual(top["doc_id"], "file:" + C.nfc(HOME_FILE))
        self.assertEqual(top["locations"][:2], [C.nfc(HOME_FILE), ARCHIVE_FILE])
        self.assertEqual(self.ids(resp).count("file:" + ARCHIVE_FILE), 0)
        self.assertTrue(any("not under launchd" in n for n in resp["notes"]), resp["notes"])

    def test_b_fast_search_finds_the_session(self):
        resp = self.search("seventy percent hydration dough", "--fast")
        self.assertEqual(resp["mode_used"], "fast")
        self.assertEqual(self.ids(resp)[0], "convo:" + B.SID2)
        self.assertEqual(resp["results"][0]["session"]["id"], B.SID2)
        told = [r["doc_id"] for r in resp["results"] if {"reopen", "reopen_note"} & set(r.get("session") or {})]
        self.assertEqual(told, ["convo:" + B.SID2])              # the first conversation says how to open it again

    def test_b_each_source_answers(self):
        cases = [("zirconia burr calibration hexagonal key", "page:" + REVIEW_URL),
                 ("Rye starter feeding log fifty grams rye flour", "note:NOTE-0006")]
        if _owner.HAVE:                                  # purchase rows: only with a purchase reader plug-in
            cases.append(("Magnesium glycinate 120 caps BrandA", None))
        for q, want in cases:
            ids = self.ids(self.search(q))
            if want:
                self.assertEqual(ids[0], want, (q, ids[:5]))
            else:
                self.assertTrue(ids[0].startswith("row:%s#" % B.ITEMS_A), (q, ids[:5]))

    def test_b_identical_reminders_and_notes_stay_separate(self):
        ids = self.ids(self.search("Descale the espresso machine", "--source", "reminders"))
        self.assertEqual(set(ids[:2]), {"rem:ABCDEF12:REM-A", "rem:ABCDEF12:REM-B"}, ids)   # same text, two hits
        ids = self.ids(self.search("Feed it twice a day with equal weights of flour and water", "--source", "notes"))
        self.assertTrue({"note:NOTE-0001", "note:NOTE-0007"} <= set(ids[:3]), ids)

    def test_c_exact_finds_thai_through_bigrams(self):
        resp = self.search(THAI_PHRASE, "--exact")
        self.assertEqual(resp["mode_used"], "exact")
        self.assertEqual(self.ids(resp)[0], "file:" + THAI_FILE)
        self.assertEqual(resp["results"][0]["matched"], THAI_PHRASE)

    def test_c_source_and_ws_filter(self):
        resp = self.search("seventy percent hydration dough", "--source", "notes,reminders")
        self.assertTrue(all(r["source"] in ("note", "reminder") for r in resp["results"]), self.ids(resp))
        music = self.tagged(B.MUSIC)
        resp = self.search("Walk every morning for thirty minutes before breakfast", "--ws", "music")
        ids = self.ids(resp)
        self.assertEqual(ids[0], "file:" + B.MUSIC + "/plan.md")
        self.assertTrue(set(ids) <= music, set(ids) - music)
        ids = self.ids(self.search("Walk every morning for thirty minutes before breakfast", "--ws", "seeds"))
        self.assertNotIn("file:" + B.MUSIC + "/plan.md", ids)
        rc, _, err = cli("search", "walk", "--ws", "nosuchworkstation", "--json")
        self.assertEqual(rc, 5, err)

    def test_c_the_asking_session_is_excluded(self):
        q = "seventy percent hydration dough"
        ids = self.ids(self.search(q, CLAUDE_CODE_SESSION_ID=B.SID2))
        self.assertNotIn("convo:" + B.SID2, ids)
        ids = self.ids(self.search(q, "--include-self", CLAUDE_CODE_SESSION_ID=B.SID2))
        self.assertEqual(ids[0], "convo:" + B.SID2)
        ids = self.ids(self.search(q, "--exclude-session", B.SID2[:8], "--exact"))
        self.assertNotIn("convo:" + B.SID2, ids)

    def test_d_show_and_status(self):
        rc, out, err = cli("show", "note:NOTE-0006", "--json")
        self.assertEqual(rc, 0, err)
        self.assertIn("Rye starter", out)
        rc, out, err = cli("status", "--json", "--no-scan")
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        self.assertIsInstance(st, dict)

    # ---------------------------------------------------------------- the log: mark, reword, replay, report

    def test_z_mark_reword_replay_report(self):
        # an explicit mark on a full search
        resp = self.search("zeolite dehumidifier cartridge regenerates overnight", CLAUDE_CODE_SESSION_ID=S_OTHER)
        sid_used = resp["search_id"]
        rc, out, err = cli("mark", sid_used, "used", "1", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["doc_ids"], ["file:" + C.nfc(HOME_FILE)])
        # --found by path, on a fast search whose answer wasn't shown first
        resp = self.search("Short answer conical one", "--fast", CLAUDE_CODE_SESSION_ID=S_OTHER, asker="claude-session")
        rc, out, err = cli("mark", "last", "not-it", "--found", B.SID1[:8], "--json", CLAUDE_CODE_SESSION_ID=S_OTHER)
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["doc_ids"], ["convo:" + B.SID1])
        rc, _, err = cli("mark", "last", "used", "--found", "no/such/file.md", CLAUDE_CODE_SESSION_ID=S_OTHER)
        self.assertEqual(rc, 5, err)
        # a re-ask in the same session within 15 minutes: the earlier search gets an inferred reword, no answer
        first = self.search("zirconia burr calibration hexagonal", CLAUDE_CODE_SESSION_ID=S_REWORD)["search_id"]
        second = self.search("zirconia burr calibration hexagonal key", CLAUDE_CODE_SESSION_ID=S_REWORD)["search_id"]
        rc, _, err = cli("mark", second, "used", "1", CLAUDE_CODE_SESSION_ID=S_REWORD)
        self.assertEqual(rc, 0, err)
        log = sqlite3.connect("file:%s?mode=ro" % C.P.log_db, uri=True)
        self.addCleanup(log.close)
        inferred = log.execute("SELECT outcome, inferred, doc_ids FROM outcomes WHERE search_id=?", (first,)).fetchall()
        self.assertEqual(inferred, [("reworded", 1, None)])
        prev = log.execute("SELECT prev_search_id FROM searches WHERE search_id=?", (second,)).fetchone()
        self.assertEqual(prev, (first,))
        # replay needs the GPU lock the server holds: stop it first, as the server's idle exit would
        rc, _, err = cli("server", "stop")
        self.assertEqual(rc, 0, err)
        rc, _, err = cli("gpu", "wait-free", "--timeout", "30")
        self.assertEqual(rc, 0, "the server kept the GPU lock: %s" % err)
        rc, out, err = cli("replay", "--wait-gpu", "1")
        self.assertEqual(rc, 0, "replay failed: %s %s" % (out[-1500:], err[-1500:]))
        rows = log.execute("SELECT search_id, method, rank, n_cand FROM replays ORDER BY search_id, method").fetchall()
        by_search = {}
        for s, m, rank, n in rows:
            by_search.setdefault(s, {})[m] = (rank, n)
        self.assertEqual(set(by_search), {sid_used, resp["search_id"], second})      # never the inferred one
        for s, methods in by_search.items():
            self.assertEqual(len(methods), 4, methods)
            self.assertEqual(len({n for _, n in methods.values()}), 1, methods)        # same candidates for all four
        self.assertEqual(by_search[sid_used]["vec:nemotron3-8b"][0], 1)
        rc, out, err = cli("report", "--min-found", "1", "--json")
        self.assertEqual(rc, 0, err)
        rep = json.loads(out)
        self.assertEqual(rep["counts"]["replayed"], 3)
        self.assertEqual(len(rep["pairs"]), 3)
        self.assertGreaterEqual(rep["counts"]["inferred_rewords"], 1)


if __name__ == "__main__":
    unittest.main()
