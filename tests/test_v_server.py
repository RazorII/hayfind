"""test_v_server.py: model.json and folders, the embed side of the GPU lock (yield, battery, waiting on the
server), the vectors and matrix, and the server.

    scripts/run-tests.sh test_v_server

Fake models only (HAYFIND_FAKE_MODELS=1): FakeEmbedder is a hashing bag of words, so the fixtures use
distinctive words. Every test builds its own tree under /tmp/ls-d-* (short, for the 104-byte socket
limit), runs embed and the server as child processes with that tree's HAYFIND_* variables, and deletes it
after. The server's search log goes to a stub searchlog (record_search writes JSON lines), so these tests
don't depend on the log module. `serve --launchd` needs a real launchd agent, so it is not tested here.
"""
from __future__ import annotations

import atexit
import json
import os
import select
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import HERE, LIBEXEC, PKG, require_temp_home, FIRST_ROOT_VAR, temp_tree, zone, zoned  # noqa: E402

from _harness import LEGACY_STATE  # noqa: E402  (the old engine's state folder, never spelled here)
_REAL_STATE = os.path.realpath(os.path.expanduser("~/" + os.path.basename(LEGACY_STATE)))
_T = temp_tree("ls-d-")          # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
if os.path.realpath(os.environ["HAYFIND_HOME"]) == _REAL_STATE:
    raise SystemExit("test_v_server refuses to run against the real %s (the old engine's state folder)" % _REAL_STATE)
require_temp_home("test_v_server")

try:
    import numpy as np                                   # noqa: F401
    import sqlite_vec                                    # noqa: F401
    HAVE_VENV = True
except ImportError:                                      # run on /usr/bin/python3 by mistake
    HAVE_VENV = False

from hayfind import common as C            # noqa: E402
from hayfind import gpu as G               # noqa: E402
from hayfind import models as M            # noqa: E402
from hayfind.searchlog import OWNER_INITIATOR as OWNER     # noqa: E402

PY = sys.executable

STUB_LOG = r'''
import json, os
from hayfind.searchlog import INITIATORS          # the server checks a request's initiator against it
_N = [0]
def record_search(row):
    _N[0] += 1
    rec = dict(row)
    rec["qvec"] = len(rec["qvec"]) if rec.get("qvec") is not None else None
    with open(os.environ["STUB_LOG_FILE"], "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return 1000 + _N[0]
'''
SERVER_MAIN = ("import sys; sys.path.insert(0, %r); sys.path.insert(1, %r); import _harness, stub_log; "
               "stub = _harness.stub_module('hayfind.searchlog', stub_log); stub.__enter__(); "
               "from hayfind import server; sys.exit(server.main(sys.argv[1:]))")

HOLDER = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
from hayfind import gpu as G
lk = G.GpuLock(sys.argv[2], ["test@00000000"])
if not lk.acquire(10):
    sys.exit(9)
print("held", flush=True)
time.sleep(120)
"""

S1 = "aaaaaaaa-1111-4aae-8c88-375569c49ca5"
S2 = "bbbbbbbb-2222-4286-8317-569c0cbff992"
HOME_WS = "Workshop 🔧"


def mkdtemp():
    return os.path.realpath(tempfile.mkdtemp(prefix="ls-d-", dir="/tmp"))


class Tree(object):
    """One test's world: a state folder, a lock folder, an index, and the env its children run with."""

    def __init__(self):
        self.t = Path(mkdtemp())
        self.home = self.t / "h"
        self.home.mkdir(mode=0o700)
        self.gpu = self.t / "g"
        self.gpu.mkdir(mode=0o700)
        self.stub = self.t / "stub"
        self.stub.mkdir()
        (self.stub / "stub_log.py").write_text(STUB_LOG)
        self.log_file = self.t / "searches.jsonl"
        self.sock = str(self.t / "s.sock")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("HAYFIND_", "HF_"))}
        self.env.update(HAYFIND_HOME=str(self.home), HAYFIND_GPU_DIR=str(self.gpu),
                        HAYFIND_FAKE_MODELS="1", HAYFIND_DRY_MAIL="1",
                        HAYFIND_PROJECTS=str(self.t / "projects"),
                        HAYFIND_NOTES_DB=str(self.t / "notes.sqlite"), HAYFIND_REM_DIR=str(self.t / "rem"),
                        HAYFIND_FAKE_BATTERY="0", STUB_LOG_FILE=str(self.log_file),
                        PYTHONDONTWRITEBYTECODE="1")
        self.env[FIRST_ROOT_VAR] = str(self.t / "root")
        for k in ("HAYFIND_FAKE_MEMSIZE_GB", "HAYFIND_FAKE_FREE_GB"):     # the machine the runner fakes, if any
            if os.environ.get(k):
                self.env[k] = os.environ[k]
        if os.environ.get("HAYFIND_PROFILE"):         # the children run the models this process selects
            self.env["HAYFIND_PROFILE"] = os.environ["HAYFIND_PROFILE"]
        self.procs = []
        gpu_ns = SimpleNamespace(lock=self.gpu / "gpu.lock", owner=self.gpu / "gpu.owner.json",
                                 yield_req=self.gpu / "yield.request")
        p = C.P
        paths = dict(index_db=self.home / "index.db", vec_dir=self.home / "vec", run=self.home / "run",
                     logs=self.home / "logs", code=self.home / "code", server_lock=self.home / "run" / "server.lock",
                     sock=self.home / "run" / "server.sock")
        self.patches = [mock.patch.object(C, "HOME", self.home), mock.patch.object(C, "GPU_DIR", self.gpu),
                        mock.patch.object(C, "GPU", gpu_ns)]
        self.patches += [mock.patch.object(p, k, v) for k, v in paths.items()]
        for x in self.patches:
            x.start()

    # ---------------------------------------------------------------- the index

    def index(self, docs):
        """docs: [(doc_id, source, title, date, born, path, content_hash, [chunk texts], ws, extra, ts_list)]"""
        db = C.open_index()
        with db:
            for d in docs:
                self.add_doc(db, *d)
            C.bump(db, "index_gen")
        db.close()

    @staticmethod
    def add_doc(db, doc_id, source, title, date, born, path, chash, texts, ws=(), extra=None, ts_list=None):
        now = C.now_iso()
        db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key,"
                   " state, first_seen, last_seen, n_chunks, extra) VALUES (?,?,?,?,?,?,?,?,?,'live',?,?,?,?)",
                   (doc_id, source, title, date, born, date, path, chash, "k", now, now, len(texts),
                    json.dumps(extra or {})))
        for i, t in enumerate(texts):
            ts = ts_list[i] if ts_list else None
            db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,?,?,?,?,?)",
                       (doc_id, i, ts[:10] if ts else date, ts, t, C.sha256_text(t)))
        for w in ws:
            db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?, 'ws', ?)", (doc_id, w))
        if source == "convo":
            db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?, 'session', ?)",
                       (doc_id, doc_id.split(":", 1)[1]))

    def standard(self):
        churn = "File: %s/appliances.md › Churn\nThe butter churn is a glass jar model, warranty until 2028." % HOME_WS
        self.index([
            ("convo:" + S1, "convo", "Choosing a glass jar churn", "2026-08-10", zoned("2026-08-10T10:00:00"),
             "-proj/%s.jsonl" % S1, "h-c1",
             ["Session: Choosing a glass jar churn · 2026-08-10\nAlex: which butter churn fits the pantry?\n"
              "Claude: the glass jar churn with 4 kg fits the pantry.",
              "Session: Choosing a glass jar churn · 2026-08-11\nAlex: and the dasher?\nClaude: rinse it weekly."],
             [HOME_WS], {"project": "-proj"}, [zoned("2026-08-10T10:00:00"), zoned("2026-08-11T09:00:00")]),
            ("convo:" + S2, "convo", "Fence paint", "2026-09-01", zoned("2026-09-01T08:00:00"),
             "-proj/%s.jsonl" % S2, "h-c2",
             ["Session: Fence paint · 2026-09-01\nAlex: which paint for the fence?\nClaude: a water-based stain."],
             [], {"project": "-proj"}, [zoned("2026-09-01T08:00:00")]),
            ("file:%s/appliances.md" % HOME_WS, "file", "appliances.md", "2026-08-20", zoned("2026-08-20T00:00:00"),
             "%s/appliances.md" % HOME_WS, "h-dup", [churn], [HOME_WS], {"ext": "md"}, None),
            ("file:%s/_archive/appliances.md" % HOME_WS, "file", "appliances.md", "2026-08-01",
             zoned("2026-08-01T00:00:00"), "%s/_archive/appliances.md" % HOME_WS, "h-dup",
             [churn.replace("/appliances.md", "/_archive/appliances.md")], [HOME_WS], {"ext": "md"}, None),
            ("note:N1", "note", "Garden", "2026-07-01", zoned("2026-07-01T00:00:00"), None, "h-n1",
             ["Note: Garden · Notes · 2026-07-01\nwater the orchids every sunday morning"], [], {"folder": "Notes"}, None),
            ("rem:abcd1234:1", "reminder", "Rinse the churn dasher", "2026-08-25", zoned("2026-08-25T00:00:00"),
             None, "h-r", ["Reminder · list Home · open · created 2026-08-25\nRinse the churn dasher"], [],
             {"list": "Home", "open": True}, None),
            ("rem:abcd1234:2", "reminder", "Rinse the churn dasher", "2026-09-25", zoned("2026-09-25T00:00:00"),
             None, "h-r", ["Reminder · list Home · open · created 2026-08-25\nRinse the churn dasher"], [],
             {"list": "Home", "open": True}, None),
            ("page:https://example.com/pharmacy", "page", "\u0e23\u0e49\u0e32\u0e19\u0e02\u0e32\u0e22\u0e22\u0e32", "2026-06-01", zoned("2026-06-01T00:00:00"),
             "https://example.com/pharmacy", "h-p", ["Page: \u0e23\u0e49\u0e32\u0e19\u0e02\u0e32\u0e22\u0e22\u0e32 · https://example.com/pharmacy › \n"
                                                     "\u0e23\u0e49\u0e32\u0e19\u0e02\u0e32\u0e22\u0e22\u0e32\u0e2d\u0e22\u0e39\u0e48\u0e15\u0e23\u0e07\u0e02\u0e49\u0e32\u0e21\u0e42\u0e23\u0e07\u0e1e\u0e22\u0e32\u0e1a\u0e32\u0e25 \u0e40\u0e1b\u0e34\u0e14\u0e17\u0e38\u0e01\u0e27\u0e31\u0e19"], [],
             {"url": "https://example.com/pharmacy"}, None),
        ])

    def bulk(self, n, prefix="bulk"):
        """n documents of distinct filler text, so an embed run spans many encode calls."""
        self.index([("file:%s/%04d.md" % (prefix, i), "file", "%04d.md" % i, "2026-05-01", zoned("2026-05-01T00:00:00"),
                     "%s/%04d.md" % (prefix, i), "h-%s-%d" % (prefix, i),
                     ["File: %s/%04d.md › \nfiller paragraph number %d about nothing in particular %s"
                      % (prefix, i, i, prefix)], [], {}, None) for i in range(n)])

    def n_chunks(self):
        db = sqlite3.connect(str(self.home / "index.db"))
        try:
            return db.execute("SELECT count(DISTINCT text_hash) FROM chunks").fetchone()[0]
        finally:
            db.close()

    # ---------------------------------------------------------------- children

    def popen(self, args, env_extra=None, name="child"):
        env = dict(self.env, **(env_extra or {}))
        out = open(str(self.t / ("%s-%d.err" % (name, len(self.procs)))), "w")
        p = subprocess.Popen(args, env=env, stdout=out, stderr=subprocess.STDOUT, cwd=str(self.t))
        p._errfile = out.name
        out.close()
        self.procs.append(p)
        return p

    def embed(self, *args, env_extra=None, timeout=120):
        p = self.popen([PY, str(LIBEXEC / "hayfind-run"), "embed", "run"] + list(args), env_extra, "embed")
        p.wait(timeout)
        return p.returncode, self.err(p)

    def embed_bg(self, *args, env_extra=None):
        return self.popen([PY, str(LIBEXEC / "hayfind-run"), "embed", "run"] + list(args), env_extra, "embed")

    def server(self, *args, env_extra=None, sock=None, wait=True):
        sock = sock or self.sock
        p = self.popen([PY, "-c", SERVER_MAIN % (str(self.stub), str(HERE)), "serve", "--bind", sock] + list(args),
                       env_extra, "server")
        if wait:
            t0 = time.monotonic()
            while time.monotonic() - t0 < 20:
                if p.poll() is not None:
                    raise AssertionError("server exited %s: %s" % (p.returncode, self.err(p)))
                if os.path.exists(sock):
                    try:
                        if self.ask({"v": 1, "op": "ping"}, sock=sock, timeout=5).get("ok"):
                            return p
                    except OSError:
                        pass
                time.sleep(0.05)
            raise AssertionError("server never answered: %s" % self.err(p))
        return p

    def hold(self, role):
        p = subprocess.Popen([PY, "-c", HOLDER, str(PKG.parent), role], env=self.env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        r, _, _ = select.select([p.stdout], [], [], 15)
        assert r and p.stdout.readline().strip() == "held"
        return p

    def ask(self, req, sock=None, timeout=60):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect(sock or self.sock)
            s.sendall((json.dumps(req) + "\n").encode())
            buf = b""
            while b"\n" not in buf:
                part = s.recv(65536)
                if not part:
                    break
                buf += part
        finally:
            s.close()
        return json.loads(buf.split(b"\n", 1)[0].decode())

    def search(self, query, **kw):
        req = {"v": 1, "op": "search", "query": query, "mode": kw.pop("mode", "fast"), "k": kw.pop("k", 8),
               "scope": kw.pop("scope", {}), "asker": "test", "initiator": OWNER, "session_id": kw.pop("session_id", None)}
        req.update(kw)
        return self.ask(req)

    @staticmethod
    def err(p):
        try:
            return Path(p._errfile).read_text()
        except OSError:
            return ""

    def logged(self):
        if not self.log_file.exists():
            return []
        return [json.loads(x) for x in self.log_file.read_text().splitlines() if x.strip()]

    def vid_count(self):
        db = sqlite3.connect(str(M.vec_folder(M.MAIN) / "vec.db"))
        try:
            return db.execute("SELECT count(*) FROM vid").fetchone()[0]
        finally:
            db.close()

    def wait_for(self, pred, timeout=20, step=0.05):
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if pred():
                return True
            time.sleep(step)
        return False

    def close(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
            for f in (p.stdout, p.stderr):
                if f:
                    f.close()
        for x in reversed(self.patches):
            x.stop()
        shutil.rmtree(str(self.t), ignore_errors=True)


@unittest.skipUnless(HAVE_VENV, "needs the venv (numpy, sqlite-vec)")
class Base(unittest.TestCase):
    def setUp(self):
        self.w = Tree()

    def tearDown(self):
        self.w.close()

# ====================================================================== model.json and folders, embed


class TestEmbed(Base):

    def test_builds_its_lock_folder_and_embeds_each_text_once(self):
        w = self.w
        w.standard()
        code, err = w.embed("--model", "main")
        self.assertEqual(code, 0, err)
        folder = M.vec_folder(M.MAIN)
        self.assertTrue(folder.is_dir(), err)
        self.assertRegex(folder.name, r"^nemotron3-8b-[0-9a-f]{8}$")
        lock = json.loads((folder / "model.json").read_text())
        self.assertTrue(M.lock_matches(lock, M.MAIN))
        self.assertEqual(lock["key"], M.MAIN)
        self.assertEqual(w.vid_count(), w.n_chunks(), "one vector per distinct text (the two reminders share one)")
        self.assertEqual(w.n_chunks(), 8)
        cov = json.loads((folder / "coverage.json").read_text())
        self.assertEqual((cov["covered"], cov["missing"]), (9, 0))
        self.assertEqual(cov["vec_gen"], "1")
        perfs = list(folder.glob("perf-*.json"))
        self.assertEqual(len(perfs), 1)
        perf = json.loads(perfs[0].read_text())
        self.assertEqual((perf["chunks"], perf["stop"], perf["exit"], perf["batch"]), (8, "done", 0, 8))
        for f in (folder / "vec.db", folder / "model.json", folder / "coverage.json"):
            self.assertEqual(os.stat(str(f)).st_mode & 0o777, 0o600, f)
        self.assertEqual(os.stat(str(folder)).st_mode & 0o777, 0o700)
        # nothing missing: exits 0 without loading the model (no new perf file)
        time.sleep(1.1)
        code, err = w.embed("--model", "main", "--incremental")
        self.assertEqual(code, 0, err)
        self.assertIn("nothing to embed", err)
        self.assertEqual(len(list(folder.glob("perf-*.json"))), 1)
        self.assertFalse(G.owner(), "the lock is released")

    def test_a_mismatched_model_json_exits_3_and_the_server_refuses_it(self):
        w = self.w
        w.standard()
        self.assertEqual(w.embed("--model", "main")[0], 0)
        mj = M.vec_folder(M.MAIN) / "model.json"
        lock = json.loads(mj.read_text())
        lock["d_prompt"] = "document: "
        mj.write_text(json.dumps(lock))
        code, err = w.embed("--model", "main")
        self.assertEqual(code, 3, err)
        self.assertIn("doesn't match", err)
        w.server()
        r = w.search("churn")
        self.assertEqual((r["ok"], r["error"]), (False, "lock-mismatch"), r)

    def test_challenger_gets_its_own_folder_and_role(self):
        w = self.w
        w.standard()
        code, err = w.embed("--model", "challenger")
        self.assertEqual(code, 0, err)
        self.assertTrue(M.vec_folder(M.CHALLENGER).is_dir())
        self.assertFalse(M.vec_folder(M.MAIN).exists())
        self.assertEqual(json.loads(sorted(M.vec_folder(M.CHALLENGER).glob("perf-*.json"))[-1].read_text())["role"],
                         "challenger")

    def test_on_battery_at_start_exits_76_before_anything(self):
        w = self.w
        w.standard()
        code, err = w.embed("--model", "main", env_extra={"HAYFIND_FAKE_BATTERY": "1"})
        self.assertEqual(code, G.EXIT_ON_BATTERY, err)
        self.assertFalse((w.home / "vec").exists(), "nothing created, nothing loaded")
        self.assertFalse((w.gpu / "gpu.owner.json").exists())

    def _slow_run(self, extra=None):
        """An embed of ~400 texts at 0.15 s per encode call of 32: returns the process once it is encoding."""
        w = self.w
        w.bulk(400)
        env = {"HAYFIND_FAKE_ENCODE_S": "0.15"}
        env.update(extra or {})
        p = w.embed_bg("--model", "main", env_extra=env)
        self.assertTrue(w.wait_for(lambda: "texts to embed" in w.err(p)), w.err(p))
        time.sleep(0.5)                                   # a few encode calls in
        return p

    def test_a_yield_request_stops_it_within_one_call_with_progress_committed(self):
        w = self.w
        p = self._slow_run()
        t0 = time.monotonic()
        G._write_json(C.GPU.yield_req, {"pid": os.getpid(), "at": time.time()})
        self.assertEqual(p.wait(30), G.EXIT_YIELDED, w.err(p))
        self.assertLess(time.monotonic() - t0, 1.5, "within one encode call (0.15 s) plus commit")
        n = w.vid_count()
        self.assertTrue(0 < n < 400 and n % C.YIELD_EVERY == 0, n)
        self.assertTrue(G.wait_free(0), "the lock is released")
        self.assertIn("yielded", w.err(p))
        perf = json.loads(sorted(M.vec_folder(M.MAIN).glob("perf-*.json"))[-1].read_text())
        self.assertEqual((perf["stop"], perf["yields"], perf["exit"], perf["chunks"]), ("yielded", 1, 75, n))
        # resumable: the next run embeds only the rest
        code, err = w.embed("--model", "main")
        self.assertEqual(code, 0, err)
        self.assertEqual(w.vid_count(), 400)
        self.assertIn("%d texts to embed" % (400 - n), err)

    def test_battery_mid_run_exits_76_with_progress_committed_and_the_lock_released(self):
        w = self.w
        flag = w.t / "battery"
        flag.write_text("0")
        p = self._slow_run({"HAYFIND_FAKE_BATTERY": str(flag)})
        t0 = time.monotonic()
        flag.write_text("1")
        self.assertEqual(p.wait(30), G.EXIT_ON_BATTERY, w.err(p))
        self.assertLess(time.monotonic() - t0, 1.5)
        n = w.vid_count()
        self.assertTrue(0 < n < 400 and n % C.YIELD_EVERY == 0, n)
        self.assertTrue(G.wait_free(0))
        cov = json.loads((M.vec_folder(M.MAIN) / "coverage.json").read_text())
        self.assertEqual(cov["covered"], n)

    def test_deadline_and_max_minutes_stop_cleanly(self):
        w = self.w
        w.standard()
        past = (datetime.now(zone()) - timedelta(minutes=2)).strftime("%H:%M")
        if past > datetime.now(zone()).strftime("%H:%M"):                 # just after midnight
            self.skipTest("can't form a past HH:MM right after midnight")
        code, err = w.embed("--model", "main", "--deadline", past)
        self.assertEqual(code, 0, err)
        self.assertIn("deadline", err)
        self.assertFalse((w.home / "vec").exists())
        w.bulk(200)
        code, err = w.embed("--model", "main", "--max-minutes", "0.01",
                            env_extra={"HAYFIND_FAKE_ENCODE_S": "0.2"})
        self.assertEqual(code, 0, err)
        self.assertIn("max-minutes", err)
        self.assertLess(w.vid_count(), 208)

    def test_check_reports_coverage(self):
        w = self.w
        w.standard()
        w.embed("--model", "main")
        r = subprocess.run([PY, str(LIBEXEC / "hayfind-run"), "embed", "check", "--json"], env=w.env, capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = {x["key"]: x for x in json.loads(r.stdout)}
        self.assertEqual((rows[M.MAIN]["covered"], rows[M.MAIN]["missing"], rows[M.MAIN]["complete"]), (9, 0, True))
        self.assertTrue(rows[M.MAIN]["lock_ok"])
        self.assertEqual(rows[M.CHALLENGER]["problem"], "missing")

    def test_gc(self):
        from hayfind import embed as E
        w = self.w
        w.standard()
        self.assertEqual(w.embed("--model", "main")[0], 0)
        vec = w.home / "vec"
        old = time.time() - 8 * 86400
        for name, model in (("f2llm-v2-4b-deadbeef", "fake/x"), ("nemotron3-8b-0badc0de", "fake/y"),
                            ("nemotron3-8b-12345678", "nvidia/real")):
            d = vec / name
            d.mkdir()
            (d / "model.json").write_text(json.dumps({"model": model}))
            os.utime(str(d / "model.json"), (old, old))
        os.utime(str(vec / "nemotron3-8b-0badc0de" / "model.json"), None)      # touched today: kept
        # the note goes away; its vid ages past 30 days; another vid is old but still referenced
        db = sqlite3.connect(str(w.home / "index.db"))
        with db:
            db.execute("DELETE FROM chunks WHERE doc_id='note:N1'")
            db.execute("DELETE FROM documents WHERE doc_id='note:N1'")
        db.close()
        note_hash = C.sha256_text("Note: Garden · Notes · 2026-07-01\nwater the orchids every sunday morning")
        vdb = sqlite3.connect(str(M.vec_folder(M.MAIN) / "vec.db"))
        with vdb:
            vdb.execute("UPDATE vid SET last_ref=?", (zoned("2026-01-01T00:00:00"),))
        vdb.close()
        out = E.gc_run()
        self.assertEqual(out["folders_deleted"], ["f2llm-v2-4b-deadbeef"])
        self.assertTrue((vec / "nemotron3-8b-0badc0de").exists())
        self.assertTrue((vec / "nemotron3-8b-12345678").exists(), "a fake-model run never deletes a real folder")
        self.assertEqual(out["vids_deleted"], 1)
        vdb = sqlite3.connect(str(M.vec_folder(M.MAIN) / "vec.db"))
        hashes = {r[0] for r in vdb.execute("SELECT text_hash FROM vid")}
        vdb.close()
        self.assertNotIn(note_hash, hashes)
        self.assertEqual(len(hashes), 7)
        self.assertEqual(out["vacuumed"], [M.vec_folder(M.MAIN).name])

# ====================================================================== the fakes


@unittest.skipUnless(HAVE_VENV, "needs numpy")
class TestFakes(unittest.TestCase):

    def test_the_fakes_pass_the_real_sanity_checks(self):
        emb = M.load_embedder("main")
        self.assertIsInstance(emb, M.FakeEmbedder)
        ok, scores = M.sanity(emb)
        self.assertTrue(ok, scores)
        rr = M.load_reranker()
        self.assertIsInstance(rr, M.FakeReranker)
        ok, scores = M.rsanity(rr)
        self.assertTrue(ok, scores)
        self.assertNotIn("torch", sys.modules, "fakes never import torch")

    def test_encode_docs_checks_between_calls_and_stops_on_false(self):
        emb = M.FakeEmbedder(M.MAIN)
        seen = []
        v = emb.encode_docs(["text %d" % i for i in range(100)], on_batch=lambda n: seen.append(n) or n < 64)
        self.assertEqual(seen, [32, 64])
        self.assertEqual(v.shape, (64, M.FAKE_DIM))
        self.assertTrue(abs(float((v[0] ** 2).sum()) - 1.0) < 1e-5)
        self.assertEqual(emb.encode_docs([]).shape, (0, M.FAKE_DIM))

@unittest.skipUnless(HAVE_VENV, "needs numpy")
class TestFreeMemory(unittest.TestCase):
    """The reranker's memory check reads the kernel's available memory (kern.memorystatus_level × hw.memsize),
    not vm_stat's free + inactive, which left the reranker skipped on every real full search (2026-11-02)."""

    def setUp(self):
        from hayfind import server
        self.S = server
        p = mock.patch.dict(os.environ, {"HAYFIND_FAKE_FREE_GB": ""})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("HAYFIND_FAKE_MEMSIZE_GB", None)     # the real probes (tests/conftest.py fakes a machine)

    def run_with(self, sysctl_out, vm_out="Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                                         "Pages free:  65536.\nPages inactive:  65536.\n", sysctl_rc=0):
        def fake(argv, **kw):
            if argv[0] == "/usr/sbin/sysctl":
                return subprocess.CompletedProcess(argv, sysctl_rc, sysctl_out, "")
            return subprocess.CompletedProcess(argv, 0, vm_out, "")
        with mock.patch.object(self.S.subprocess, "run", fake):
            return self.S.free_gib()

    def test_kernel_level_times_memsize(self):
        self.assertAlmostEqual(self.run_with("57\n68719476736\n"), 0.57 * 64, places=3)

    def test_falls_back_to_vm_stat(self):
        self.assertAlmostEqual(self.run_with(""), 2.0, places=3)            # 131072 pages × 16 KiB
        self.assertAlmostEqual(self.run_with("x\ny\n"), 2.0, places=3)
        self.assertAlmostEqual(self.run_with("0\n68719476736\n"), 2.0, places=3)

# ====================================================================== the matrix


class TestMatrix(Base):

    def test_masks_and_top(self):
        from hayfind import embed as E
        w = self.w
        w.standard()
        self.assertEqual(w.embed("--model", "main")[0], 0)
        mx = E.load_matrix(M.MAIN)
        self.assertEqual((len(mx.chunk_ids), mx.total_chunks, mx.coverage), (9, 9, 1.0))
        self.assertEqual(len(mx.V), 8, "distinct texts")
        self.assertEqual(mx.tag, M.model_tag(M.MAIN))
        src = lambda m: {mx.sources[s] for s in mx.chunk_src[m]}                  # noqa: E731 (the matrix's codes)
        self.assertEqual(src(mx.mask(C.Scope(sources=["note", "page"]))), {"note", "page"})
        m = mx.mask({"ws": [HOME_WS]})
        self.assertEqual({mx.doc_ids[d] for d in mx.chunk_doc[m]},
                         {"convo:" + S1, "file:%s/appliances.md" % HOME_WS, "file:%s/_archive/appliances.md" % HOME_WS})
        m = mx.mask(C.Scope(since="2026-08-11", until="2026-08-31"))
        self.assertEqual(sorted(int(x) for x in mx.chunk_date[m]), [20260811, 20260820, 20260825])
        m = mx.mask(C.Scope(exclude_sessions=[S1]))
        self.assertNotIn("convo:" + S1, {mx.doc_ids[d] for d in mx.chunk_doc[m]})
        self.assertEqual(int(m.sum()), 7)
        m = mx.mask(None, cutoff=datetime(2026, 8, 10, 12, 0, tzinfo=zone()))     # replay's cutoff: ts, else born
        self.assertEqual({mx.doc_ids[d] for d in mx.chunk_doc[m]},
                         {"convo:" + S1, "note:N1", "page:https://example.com/pharmacy",
                          "file:%s/_archive/appliances.md" % HOME_WS})
        self.assertEqual(int(m.sum()), 4, "the second exchange (ts 08-11) of the same session is hidden")
        q = M.load_embedder(M.MAIN).encode_queries(["water the orchids"])[0]
        ids, scores = mx.top(q, mx.mask(C.Scope()), pool=3)
        self.assertEqual(len(ids), 3)
        self.assertEqual([scores[i] for i in ids], sorted(scores.values(), reverse=True))
        ix = C.open_index(readonly=True)
        self.assertEqual(ix.execute("SELECT doc_id FROM chunks WHERE chunk_id=?", (ids[0],)).fetchone()[0], "note:N1")
        ix.close()
        self.assertEqual(mx.top(q, mx.mask(C.Scope(sources=["purchase"]))), ([], {}))

    def test_fast_read_matches_the_virtual_table(self):
        # load_matrix reads vec0's shadow tables (a scan of `v` took 65 s for 80k vectors on 2026-11-03); the
        # result must equal the slow scan's, deleted vectors included, and a wrong fast read must fall back
        from hayfind import embed as E
        w = self.w
        w.standard()
        self.assertEqual(w.embed("--model", "main")[0], 0)
        vdb = E.open_vec(M.MAIN)
        with vdb:
            gone = vdb.execute("SELECT min(vid) FROM vid").fetchone()[0]
            vdb.execute("DELETE FROM v WHERE vid = ?", (gone,))           # leaves a cleared validity bit behind
        dim = int(E.read_lock(M.vec_folder(M.MAIN))["dim"])
        vids, V = E._read_vectors_fast(vdb, dim)
        self.assertNotIn(gone, vids)
        self.assertTrue(E._fast_matches(vdb, vids, V))
        V[len(vids) // 2, 0] += 1.0
        self.assertFalse(E._fast_matches(vdb, vids, V), "a changed vector fails the sample check")
        vdb.close()
        fast = E.load_matrix(M.MAIN)
        with mock.patch.object(E, "_read_vectors_fast", lambda vdb, dim: None):
            slow = E.load_matrix(M.MAIN)
        self.assertEqual(fast.chunk_ids.tolist(), slow.chunk_ids.tolist())
        self.assertTrue((fast.V[fast.chunk_row] == slow.V[slow.chunk_row]).all())
        real = E._read_vectors_fast
        with mock.patch.object(E, "_read_vectors_fast", lambda vdb, dim: (lambda r: (r[0], r[1] + 1.0))(real(vdb, dim))):
            off = E.load_matrix(M.MAIN)
        self.assertTrue((off.V[off.chunk_row] == slow.V[slow.chunk_row]).all(), "a wrong fast read falls back")

# ====================================================================== the server


class TestServer(Base):

    def test_ping_search_status_shutdown(self):
        w = self.w
        w.standard()
        self.assertEqual(w.embed("--model", "main")[0], 0)
        p = w.server()
        st = w.ask({"v": 1, "op": "status"})
        self.assertTrue(st["ok"])
        self.assertEqual(st["loaded"], {"embedder": None, "reranker": None}, "nothing loads before a search")
        self.assertIsNone(st["gpu_owner"])
        self.assertEqual(os.stat(w.sock).st_mode & 0o777, 0o600)
        r = w.search("which butter churn fits the pantry", mode="fast")
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["mode_used"], r["search_id"]), ("fast", 1001))
        self.assertEqual(r["results"][0]["doc_id"], "convo:" + S1)
        self.assertEqual(r["results"][0]["session"]["short"], "aaaaaaaa")
        self.assertIn("server not under launchd: running at the caller's priority", r["notes"])
        self.assertEqual(set(r["timings"]), {"load_ms", "embed_ms", "knn_ms", "total_ms"})
        self.assertEqual(r["index"]["coverage"], 1.0)
        files = [x for x in r["results"] if x["source"] == "file"]
        self.assertEqual(len(files), 1, "the two identical files fold into one hit")
        self.assertEqual(files[0]["path"], "%s/appliances.md" % HOME_WS, "the copy outside _archive first")
        self.assertEqual(len(files[0]["locations"]), 2)
        rems = [x for x in r["results"] if x["source"] == "reminder"]
        self.assertEqual(len(rems), 2, "identical reminders stay two hits")
        # full mode: the reranker reorders the top 20
        r = w.search("orchids sunday", mode="full", k=3)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["mode_used"], "full")
        self.assertEqual(r["results"][0]["doc_id"], "note:N1")
        self.assertIsNotNone(r["results"][0]["score_rr"])
        self.assertIn("rerank_ms", r["timings"])
        self.assertEqual(len(r["results"]), 3)
        # Thai through the fake's bigrams
        r = w.search("\u0e23\u0e49\u0e32\u0e19\u0e02\u0e32\u0e22\u0e22\u0e32\u0e17\u0e35\u0e48\u0e43\u0e01\u0e25\u0e49\u0e17\u0e35\u0e48\u0e2a\u0e38\u0e14\u0e2d\u0e22\u0e39\u0e48\u0e17\u0e35\u0e48\u0e44\u0e2b\u0e19")
        self.assertEqual(r["results"][0]["doc_id"], "page:https://example.com/pharmacy")
        # scope: sources, ws, the asking session
        r = w.search("churn", scope={"sources": ["reminder"]})
        self.assertEqual({x["source"] for x in r["results"]}, {"reminder"})
        r = w.search("churn pantry", scope={"exclude_sessions": [S1]})
        self.assertNotIn("convo:" + S1, [x["doc_id"] for x in r["results"]])
        r = w.search("churn", scope={"ws": [HOME_WS]}, log=False)
        self.assertTrue(r["results"] and all(x["source"] in ("file", "convo") for x in r["results"]))
        self.assertIsNone(r["search_id"])
        # the log rows
        rows = w.logged()
        self.assertEqual(len(rows), 5)
        first, full = rows[0], rows[1]
        for col in ("ts", "asker", "initiator", "session_id", "query", "mode", "mode_used", "scope", "k", "index_gen",
                    "vec_gen", "embed_model", "rerank_model", "qvec", "vec_top", "rr_top", "shown", "timings", "notes"):
            self.assertIn(col, first)
        self.assertEqual((first["asker"], first["initiator"], first["mode"], first["qvec"]), ("test", OWNER, "fast",
                                                                                              M.FAKE_DIM * 4))
        self.assertEqual(first["embed_model"], M.model_tag(M.MAIN))
        self.assertIsNone(first["rr_top"])
        self.assertIsNone(first["rerank_model"])
        vec_top = json.loads(first["vec_top"])
        self.assertEqual(vec_top[0][0], "convo:" + S1)
        self.assertEqual(json.loads(first["shown"])[0], "convo:" + S1)
        self.assertEqual(full["rerank_model"], M.model_tag(M.RERANK))
        self.assertEqual(json.loads(full["rr_top"])[0][0], "note:N1")
        self.assertEqual(C.Scope.from_json(rows[3]["scope"]).sources, ["reminder"])
        # status after: both loaded, the GPU held by the server
        st = w.ask({"v": 1, "op": "status"})
        self.assertEqual(st["loaded"], {"embedder": M.model_tag(M.MAIN), "reranker": M.model_tag(M.RERANK)})
        self.assertEqual((st["gpu_owner"]["role"], st["gpu_owner"]["pid"]), ("server", p.pid))
        self.assertEqual(st["gpu_owner"]["models"], [M.model_tag(M.MAIN), M.model_tag(M.RERANK)])
        self.assertEqual(st["matrix"]["coverage"], 1.0)
        self.assertEqual(w.ask({"v": 1, "op": "shutdown"}), {"ok": True, "bye": True})
        self.assertEqual(p.wait(10), 0, w.err(p))
        self.assertFalse(os.path.exists(w.sock), "its own socket is removed")
        self.assertTrue(G.wait_free(0), "the server's exit releases the GPU lock")
        self.assertFalse((w.home / "run" / "server.json").exists())

    def test_protocol_and_bad_requests(self):
        w = self.w
        w.standard()
        w.server()
        self.assertEqual(w.ask({"v": 2, "op": "ping"}), {"ok": False, "error": "protocol", "v": 1})
        self.assertEqual(w.ask({"v": 1, "op": "dance"})["error"], "unknown-op")
        self.assertEqual(w.ask({"v": 1, "op": "search", "query": "  "})["error"], "empty-query")
        self.assertEqual(w.ask({"v": 1, "op": "search", "query": "x", "mode": "slow"})["error"], "bad-request")
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(w.sock)
        s.sendall(b"{not json\n")
        self.assertEqual(json.loads(s.makefile().readline())["error"], "bad-request")
        s.close()
        self.assertEqual(w.search("churn")["error"], "no-vectors", "no vec folder yet")

    def test_a_silent_connection_is_dropped_after_the_read_timeout(self):
        w = self.w
        w.standard()
        w.server("--read-timeout", "1")
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(10)
        s.connect(w.sock)
        t0 = time.monotonic()
        self.assertEqual(s.recv(10), b"", "the server closed it")
        self.assertTrue(0.8 < time.monotonic() - t0 < 4, time.monotonic() - t0)
        s.close()
        self.assertTrue(w.ask({"v": 1, "op": "ping"})["ok"], "and serves the next one")

    def test_a_changed_tree_hash_exits_after_the_current_request(self):
        w = self.w
        w.standard()
        (w.home / "code").mkdir()
        dj = w.home / "code" / "DEPLOYED.json"
        dj.write_text(json.dumps({"tree_hash": "aaa"}))
        p = w.server()
        self.assertTrue(w.ask({"v": 1, "op": "ping"})["ok"])
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(s.close)
        s.settimeout(30)
        s.connect(w.sock)
        # More than the socket holds, so this returns once the server reads it: it looked at the hash after the request
        # before, and is at this one.
        s.sendall(b" " * 200_000)
        self.assertIsNone(p.poll(), "same hash: still running")
        dj.write_text(json.dumps({"tree_hash": "bbb"}))
        s.sendall(b'{"v": 1, "op": "ping"}\n')
        self.assertTrue(json.loads(s.makefile().readline())["ok"], "the current request is still answered")
        self.assertEqual(p.wait(10), 0)
        self.assertIn("new code deployed", w.err(p))

    def test_two_servers_cant_start(self):
        w = self.w
        w.standard()
        a = w.server()
        other = str(w.t / "o.sock")
        b = w.server(sock=other, wait=False)
        self.assertEqual(b.wait(20), 0)
        self.assertIn("already running (pid %d, bind)" % a.pid, w.err(b))
        self.assertFalse(os.path.exists(other), "the second never bound its socket")
        self.assertTrue(w.ask({"v": 1, "op": "ping"})["ok"])
        self.assertIsNone(a.poll())

    def test_idle_exit_releases_everything(self):
        w = self.w
        w.standard()
        w.embed("--model", "main")
        p = w.server("--idle", "1.5")
        self.assertTrue(w.search("churn")["ok"])
        self.assertEqual(G.owner()["role"], "server")
        self.assertEqual(p.wait(15), 0, w.err(p))
        self.assertIn("exiting: idle", w.err(p))
        self.assertTrue(G.wait_free(0))
        self.assertFalse(os.path.exists(w.sock))

    def test_an_embed_waits_while_the_server_holds_the_gpu(self):
        w = self.w
        w.standard()
        w.embed("--model", "main")
        p = w.server()
        self.assertTrue(w.search("churn")["ok"])
        w.bulk(10)
        t0 = time.monotonic()
        code, err = w.embed("--model", "main", "--wait-gpu", "0.03")            # 1.8 s
        self.assertEqual(code, 5, err)
        self.assertGreater(time.monotonic() - t0, 1.7)
        self.assertIn('"role": "server"', err)
        self.assertNotIn("texts to embed", err, "never loaded a model")
        e = w.embed_bg("--model", "main", "--wait-gpu", "1")
        time.sleep(1.0)
        self.assertIsNone(e.poll(), "still waiting")
        w.ask({"v": 1, "op": "shutdown"})
        self.assertEqual(p.wait(10), 0)
        self.assertEqual(e.wait(30), 0, w.err(e))
        self.assertEqual(w.vid_count(), 18)

    def test_a_search_makes_a_running_embed_yield(self):
        w = self.w
        w.standard()
        w.embed("--model", "main")
        w.bulk(1000)
        e = w.embed_bg("--model", "main", env_extra={"HAYFIND_FAKE_ENCODE_S": "0.15"})
        self.assertTrue(w.wait_for(lambda: "texts to embed" in w.err(e)), w.err(e))
        time.sleep(0.4)
        p = w.server()
        t0 = time.monotonic()
        r = w.search("orchids")
        self.assertTrue(r["ok"], r)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(e.wait(10), G.EXIT_YIELDED, w.err(e))
        self.assertGreater(w.vid_count(), 8, "the embed committed its progress before leaving")
        self.assertEqual(G.owner()["pid"], p.pid)
        self.assertFalse(C.GPU.yield_req.exists())

    def test_busy_when_the_bench_holds_the_gpu(self):
        w = self.w
        w.standard()
        w.embed("--model", "main")
        w.hold("bench")
        p = w.server("--gpu-wait", "1")
        r = w.search("churn")
        self.assertEqual((r["ok"], r["error"], r["owner"]["role"]), (False, "busy", "bench"), r)
        self.assertEqual(p.wait(10), 5, "exits after answering busy")
        self.assertFalse(C.GPU.yield_req.exists(), "the bench is never asked to yield")

    def test_the_reranker_is_skipped_when_memory_is_short(self):
        w = self.w
        w.standard()
        w.embed("--model", "main")
        w.server(env_extra={"HAYFIND_FAKE_FREE_GB": "8"})
        r = w.search("orchids", mode="full")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["mode_used"], "fast")
        self.assertIn("reranker skipped: memory", r["notes"])
        self.assertIsNone(w.ask({"v": 1, "op": "status"})["loaded"]["reranker"])
        row = w.logged()[0]
        self.assertEqual((row["mode"], row["mode_used"], row["rr_top"]), ("full", "fast", None))

    def test_partial_vectors_add_the_building_note(self):
        w = self.w
        w.standard()
        w.embed("--model", "main")
        w.bulk(40)
        w.server()
        r = w.search("orchids")
        self.assertTrue(r["ok"], r)
        self.assertIn("index building: 18% of chunks have vectors", r["notes"])
        self.assertEqual(r["results"][0]["doc_id"], "note:N1", "searches what has vectors")

    def test_the_matrix_reloads_when_vectors_change(self):
        w = self.w
        w.standard()
        w.embed("--model", "main")
        w.server()
        self.assertEqual(w.search("orchids")["index"]["vec_gen"], "1")
        w.index([("note:N2", "note", "Kitchen", "2026-07-02", zoned("2026-07-02T00:00:00"), None, "h-n2",
                  ["Note: Kitchen · Notes · 2026-07-02\ndescale the kettle with citric acid"], [], {}, None)])
        r = w.search("descale kettle citric")
        self.assertEqual(r["index"]["index_gen"], "2")
        self.assertNotEqual(r["results"][0]["doc_id"], "note:N2", "no vector yet")
        self.assertEqual(w.embed("--model", "main", "--wait-gpu", "0.02")[0], 5, "the server holds the GPU")
        w.ask({"v": 1, "op": "shutdown"})
        self.assertEqual(w.embed("--model", "main")[0], 0)
        w.server()
        r = w.search("descale kettle citric")
        self.assertEqual((r["results"][0]["doc_id"], r["index"]["vec_gen"]), ("note:N2", "2"))

    def test_launchd_mode_outside_launchd_refuses(self):
        w = self.w
        p = w.popen([PY, str(LIBEXEC / "hayfind-run"), "server", "serve", "--launchd"], name="launchd")
        self.assertEqual(p.wait(20), 4)
        self.assertIn("not started by launchd", w.err(p))
        self.assertFalse((w.home / "run" / "server.json").exists())


if __name__ == "__main__":
    unittest.main()
