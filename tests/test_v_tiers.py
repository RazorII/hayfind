"""test_v_tiers.py: the tiers on the venv: real locks, the move to a new vector space, the reranker, replay.

    scripts/run-tests.sh test_v_tiers

- The owner's MAIN and CHALLENGER keep their lock8 and tags on this interpreter too (the golden of
  test_s_tiers, from the frozen old side).
- A change of tier builds beside, never in place, and moves only at full coverage (fake models, end to end):
  embed builds MAIN and records it; set-tier names another embedder, which becomes `next`; an `embed run --model
  next` that stops before covering every chunk leaves MAIN where it is; `embed run --model main` refreshes MAIN
  only (a new space is the scheduler's heavy work); `--model next` finishes the new space in its own folder, and
  only once that covers every chunk is it recorded as MAIN. The old folder stays, its lock and vectors as they
  were. A MAIN stopped part way (an interrupted first build) is recorded all the same, so a set-tier after it
  keeps it and searches go on answering from it.
- embed: `--model next` with nothing being built, `--model main` on the exact tier and `--model challenger`
  with no challenger named do nothing (exit 0, no folder).
- The reranker: with a fake memsize and HAYFIND_FAKE_FREE_GB, 8, 16, 32 and 64 GiB pick tiers 1, 1, 2 and 3,
  and a full search loads the reranker only on tier 3 with its floor available; a tier without one adds no
  note.
- replay with no challenger and no reranker writes only the main space's vector rows and loads no model; with
  no embedder it does nothing.

Runs on the venv (numpy, sqlite-vec).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import LIBEXEC, SRC, require_temp_home, stub_module   # noqa: E402

require_temp_home("test_v_tiers")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")

import numpy as np        # noqa: E402
import sqlite_vec         # noqa: E402

from hayfind import common as C           # noqa: E402
from hayfind import searchlog   # noqa: E402

from test_s_tiers import GOLDEN, LOCKS, OWNER_SHAPED, RERANK   # noqa: E402  (data only)

PY39 = "/usr/bin/python3"
VPY = sys.executable
GIB = 2 ** 30


class World(object):
    """A notes folder, a state home and a profile; the CLI on /usr/bin/python3, embed on the venv."""

    def __init__(self, profile, n_files=40):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-vt-", dir="/tmp")))
        self.home, self.state, self.root = self.base / "h", self.base / "s", self.base / "notes"
        self.projects, self.gpu = self.base / "p", self.base / "g"
        for d in (self.home, self.state, self.root, self.projects, self.gpu):
            d.mkdir()
        for i in range(n_files):
            (self.root / ("note-%02d.md" % i)).write_text("# Note %d\n\nfiller paragraph number %d about the %s.\n"
                                                         % (i, i, "lantern" if i % 2 else "kayak"), encoding="utf-8")
        self.profile_path = self.base / "profile.json"
        self.profile_path.write_text(json.dumps(dict(profile, roots=[str(self.root)])), encoding="utf-8")
        self.vec = self.state / "vec"

    def close(self):
        shutil.rmtree(str(self.base), True)

    def env(self, **extra):
        """A clean environment (nothing of the runner's paths, so the profile's root is the one read)."""
        e = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
        e.update(HOME=str(self.home), HAYFIND_HOME=str(self.state), HAYFIND_PROFILE=str(self.profile_path),
                 HAYFIND_PROJECTS=str(self.projects), HAYFIND_GPU_DIR=str(self.gpu),
                 HAYFIND_FAKE_MODELS="1", HAYFIND_FAKE_BATTERY="0", HAYFIND_NO_AUTODEPLOY="1",
                 HAYFIND_NO_LAUNCHD="1", HAYFIND_DRY_MAIL="1", PYTHONDONTWRITEBYTECODE="1",
                 HAYFIND_FAKE_MEMSIZE_GB="64")                      # not this Mac's own; every tier's model runs
        e.update({k: str(v) for k, v in extra.items()})
        return e

    def cli(self, *args, **extra):
        return subprocess.run([PY39, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args), env=self.env(**extra),
                              capture_output=True, text=True, timeout=180)

    def embed(self, *args, **extra):
        return subprocess.run([VPY, "-I", "-B", str(LIBEXEC / "hayfind-run"), "embed"] + list(args),
                              env=self.env(**extra), capture_output=True, text=True, timeout=180, cwd=str(self.home))

    def ok(self, r):
        if r.returncode != 0:
            raise AssertionError("exit %d: %s" % (r.returncode, (r.stdout + r.stderr)[-2500:]))
        return r

    def show(self):
        return json.loads(self.ok(self.cli("models", "show", "--json")).stdout)

    def record(self):
        p = self.vec / "main.json"
        return json.loads(p.read_text()) if p.exists() else None

    def coverage(self, folder):
        return json.loads((self.vec / folder / "coverage.json").read_text())

    def vectors(self, folder):
        """{text_hash: vector bytes} of a folder's vec.db, read-only."""
        con = sqlite3.connect("file:%s?mode=ro" % (self.vec / folder / "vec.db"), uri=True)
        try:
            con.enable_load_extension(True)
            sqlite_vec.load(con)
            return {h: bytes(v) for h, v in con.execute("SELECT vid.text_hash, v.embedding FROM vid JOIN v "
                                                         "ON v.vid = vid.vid")}
        finally:
            con.close()

# ====================================================================== the golden, on this interpreter


class TestTheOwnersSpacesAreUnchanged(unittest.TestCase):
    def test_main_and_challenger_keep_their_lock8_and_tags(self):
        w = World(OWNER_SHAPED, n_files=1)
        self.addCleanup(w.close)
        r = w.ok(subprocess.run([VPY, "-I", "-B", "-c", LOCKS, str(SRC)], env=w.env(), capture_output=True,
                                text=True, timeout=60))
        out = json.loads(r.stdout)
        self.assertEqual(out["keys"], ["nemotron3-8b", "f2llm-v2-4b", RERANK, None])
        self.assertEqual(out["spaces"], GOLDEN)

# ====================================================================== a change of tier


class TestAChangeOfTier(unittest.TestCase):
    def setUp(self):
        self.w = World(OWNER_SHAPED)
        self.addCleanup(self.w.close)
        self.w.ok(self.w.cli("collect", "--source", "file", "--json"))

    def test_builds_beside_and_moves_only_at_full_coverage(self):
        w = self.w
        r = w.ok(w.embed("run", "--model", "main"))
        old = w.show()["spaces"]["main"]["folder"]
        self.assertTrue(old.startswith("nemotron3-8b-"))
        self.assertIn("nemotron3-8b: recorded as the space searches use (%s)" % old, r.stderr)
        self.assertEqual((w.record()["key"], w.record()["folder"], w.record()["dtype"]),
                         ("nemotron3-8b", old, "bfloat16"))
        lock_before = (w.vec / old / "model.json").read_bytes()
        vectors_before = w.vectors(old)
        self.assertEqual(w.coverage(old)["missing"], 0)

        w.ok(w.cli("profile", "set-tier", "medium"))
        s = w.show()
        self.assertEqual((s["main"], s["next"], s["main_from"]), ("nemotron3-8b", "f2llm-v2-4b", "record"))
        new = s["spaces"]["next"]["folder"]
        self.assertNotEqual(new, old)
        self.assertFalse((w.vec / new).exists())

        # A run that stops before every chunk has a vector: MAIN stays.
        r = w.ok(w.embed("run", "--model", "next", "--max-minutes", "0.001", HAYFIND_FAKE_ENCODE_S="0.2"))
        cov = w.coverage(new) if (w.vec / new / "coverage.json").exists() else None
        self.assertTrue(cov is None or cov["missing"] > 0, r.stderr)
        self.assertNotIn("promoted", r.stderr)
        self.assertEqual(w.record()["key"], "nemotron3-8b")
        self.assertEqual(w.show()["main"], "nemotron3-8b")

        # main refreshes MAIN only: the new space is never built on the hourly step.
        r = w.ok(w.embed("run", "--model", "main", "--incremental", "--max-minutes", "20"))
        self.assertIn("nemotron3-8b: every chunk has a vector; nothing to embed", r.stderr)
        self.assertNotIn("f2llm-v2-4b", r.stderr)
        self.assertEqual(w.record()["key"], "nemotron3-8b")

        # next finishes the new space; complete, it moves.
        r = w.ok(w.embed("run", "--model", "next", "--incremental", "--max-minutes", "20"))
        self.assertIn("f2llm-v2-4b: every chunk has a vector; promoted as the space searches use (%s)" % new, r.stderr)
        self.assertEqual(w.coverage(new)["missing"], 0)
        self.assertEqual((w.record()["key"], w.record()["folder"]), ("f2llm-v2-4b", new))
        s = w.show()
        self.assertEqual((s["main"], s["next"], s["main_from"]), ("f2llm-v2-4b", None, "record"))

        # The old space is where it was, its lock and its vectors untouched; the new one has its own lock.
        self.assertEqual((w.vec / old / "model.json").read_bytes(), lock_before)
        self.assertEqual(w.vectors(old), vectors_before)
        self.assertEqual(json.loads((w.vec / new / "model.json").read_text())["key"], "f2llm-v2-4b")
        self.assertEqual(set(w.vectors(new)), set(vectors_before), "the same texts, embedded again beside")

        r = w.ok(w.embed("run", "--model", "main"))
        self.assertNotIn("promoted", r.stderr)
        self.assertNotIn("recorded", r.stderr)

    def test_nothing_to_do(self):
        w = self.w
        r = w.ok(w.embed("run", "--model", "next"))
        self.assertIn("next: nothing to embed (no new vector space is being built)", r.stderr)
        self.assertFalse(w.vec.exists())
        w.ok(w.cli("profile", "set-tier", "exact"))
        r = w.ok(w.embed("run", "--model", "main"))
        self.assertIn("main: nothing to embed (exact search only", r.stderr)
        self.assertFalse(w.vec.exists())
        self.assertEqual(w.ok(w.embed("check")).stdout, "")
        w.ok(w.cli("profile", "set-tier", "small"))
        r = w.embed("run", "--model", "challenger")
        self.assertEqual(r.returncode, 0, "set-tier keeps the profile's challenger: " + r.stderr)
        w.profile_path.write_text(json.dumps({"contract": "profile", "contract_version": 1, "roots": [str(w.root)]}))
        r = w.embed("run", "--model", "challenger")
        self.assertEqual(r.returncode, 0, "no challenger is nothing to do, not a failed step: " + r.stderr)
        self.assertIn("challenger: nothing to embed (no challenger: the profile names none)", r.stderr)

    def test_a_partial_main_keeps_answering_after_a_change_of_tier(self):
        w = self.w
        # Each fake encode call takes 2 s: the sanity check's two calls end at about 4 s, the first call of 32
        # texts (of 40) at about 6 s, so a 5.5 s cap stops the run after it.
        r = w.ok(w.embed("run", "--model", "main", "--max-minutes", "0.092", HAYFIND_FAKE_ENCODE_S="2"))
        old = w.show()["spaces"]["main"]["folder"]
        cov = w.coverage(old)
        self.assertGreater(cov["missing"], 0, r.stderr)
        self.assertGreater(cov["covered"], 0, r.stderr)
        self.assertEqual(w.record()["folder"], old, "recorded although part way")
        self.addCleanup(w.cli, "server", "stop", HAYFIND_VENV_PYTHON=VPY)
        before = self.search()
        self.assertEqual((before["ok"], before["mode_used"]), (True, "fast"))
        w.ok(w.cli("server", "stop", HAYFIND_VENV_PYTHON=VPY))
        out = json.loads(w.ok(w.cli("profile", "set-tier", "medium", "--json")).stdout)
        self.assertEqual((out["pinned"], out["selection"]["main"], out["selection"]["main_folder"],
                          out["selection"]["next"]), (None, "nemotron3-8b", old, "f2llm-v2-4b"))
        after = self.search()
        self.assertEqual((after["ok"], after["mode_used"]), (True, "fast"), after)
        self.assertEqual([x["doc_id"] for x in after["results"]], [x["doc_id"] for x in before["results"]])
        self.assertEqual(w.record()["folder"], old)

    def search(self):
        r = self.w.cli("search", "lantern", "--fast", "-k", "3", "--json", "--no-log", HAYFIND_VENV_PYTHON=VPY)
        if r.returncode != 0:
            raise AssertionError("search exited %d: %s" % (r.returncode, (r.stdout + r.stderr)[-1500:]))
        d = json.loads(r.stdout)
        self.assertTrue(d["results"], d)
        return d

# ====================================================================== the reranker


class TestTheReranker(unittest.TestCase):
    CHILD = r"""
import json, sys, types
sys.path.insert(0, sys.argv[1])
from hayfind import models as M, server as S
srv = types.SimpleNamespace(rr=None, gpu=None)
notes = []
loaded = S.Server.ensure_reranker(srv, notes)
print(json.dumps({"tier": M.SELECTION["tier"], "reranker": M.RERANK, "loaded": loaded, "notes": notes,
                  "floor": S.reranker_floor_gib(), "free": S.free_gib(),
                  "rr": type(srv.rr).__name__ if srv.rr is not None else None}))
"""

    def setUp(self):
        self.w = World({"contract": "profile", "contract_version": 1}, n_files=1)
        self.addCleanup(self.w.close)

    def child(self, **extra):
        r = self.w.ok(subprocess.run([VPY, "-I", "-B", "-c", self.CHILD, str(SRC)], env=self.w.env(**extra),
                                     capture_output=True, text=True, timeout=60))
        return json.loads(r.stdout)

    def test_8_16_32_64_gib(self):
        got = []
        for gib in (8, 16, 32, 64):
            fake = dict(HAYFIND_FAKE_MEMSIZE_GB=gib, HAYFIND_FAKE_FREE_GB=gib * 0.6)
            self.w.ok(self.w.cli("profile", "set-tier", "auto", **fake))
            got.append(self.child(**fake))
        self.assertEqual([g["tier"] for g in got], [1, 1, 2, 3])
        self.assertEqual([g["loaded"] for g in got], [False, False, False, True])
        self.assertEqual([g["notes"] for g in got], [[]] * 4, "a tier without a reranker adds no note")
        self.assertEqual((got[3]["reranker"], got[3]["rr"], got[3]["floor"]), (RERANK, "FakeReranker", 24.0))
        self.assertAlmostEqual(got[3]["free"], 38.4, places=3)

    def test_a_tier_three_mac_short_of_memory_skips_it(self):
        self.w.ok(self.w.cli("profile", "set-tier", "large"))
        out = self.child(HAYFIND_FAKE_FREE_GB=16)
        self.assertEqual((out["loaded"], out["notes"], out["rr"]), (False, ["reranker skipped: memory"], None))
        prof = json.loads(self.w.profile_path.read_text())
        prof["memory"] = {"reranker_min_free_gib": 12}
        self.w.profile_path.write_text(json.dumps(prof))
        out = self.child(HAYFIND_FAKE_FREE_GB=16)
        self.assertEqual((out["loaded"], out["floor"]), (True, 12.0), "the profile's floor wins")

# ====================================================================== replay


DIM = 16


def bow(text):
    v = np.zeros(DIM, dtype=np.float32)
    for t in re.findall(r"\w+", text.lower()):
        v[int(hashlib.sha1(t.encode()).hexdigest(), 16) % DIM] += 1.0
    n = np.linalg.norm(v)
    return v / n if n else v


class StubLock(object):
    def __init__(self, role, models=None):
        self.role, self.models = role, models
        StubLock.made.append((role, list(models or [])))

    def acquire(self, wait_s, ask_yield=False, deadline=None):
        return True

    def release(self):
        pass

    def should_yield(self):
        return False


def stub_models(main, events):
    m = types.ModuleType("hayfind.models")
    m.MAIN, m.CHALLENGER, m.RERANK = main, None, None
    m.MODELS = {main: {"dim": DIM}} if main else {}
    m.RERANKERS = {}
    m.vec_folder = lambda key: C.P.vec_dir / ("%s-abcd1234" % key)
    m.model_tag = lambda key: "%s@abcd1234" % key
    m.load_embedder = lambda key: events.append("load_embedder:%s" % key)
    m.load_reranker = lambda key=None: events.append("load_reranker")
    m.mps_flush = lambda: events.append("flush")
    return m


def stub_gpu():
    g = types.ModuleType("hayfind.gpu")
    g.EXIT_YIELDED, g.EXIT_ON_BATTERY = 75, 76
    g.GpuLock = StubLock
    return g


class TestReplayWithoutAChallengerOrAReranker(unittest.TestCase):
    def setUp(self):
        for p in list(C.HOME.iterdir()):
            shutil.rmtree(str(p)) if p.is_dir() and not p.is_symlink() else p.unlink()
        self.addCleanup(lambda: [shutil.rmtree(str(p)) if p.is_dir() and not p.is_symlink() else p.unlink()
                                 for p in list(C.HOME.iterdir())])
        StubLock.made = []
        self.events = []
        env = mock.patch.dict(os.environ, {"HAYFIND_FAKE_BATTERY": "0"})
        env.start()
        self.addCleanup(env.stop)

    def world(self, main):
        db = C.open_index()
        now = C.now_iso()
        texts = {"file:a.md": "File: a.md › Boats\nthe red kayak lives in the shed",
                 "file:b.md": "File: b.md › Garden\nwater the orchids every sunday"}
        for doc_id, text in texts.items():
            db.execute("INSERT INTO documents(doc_id, source, title, date, born, path, content_hash, source_key, "
                       "first_seen, last_seen, n_chunks) VALUES (?,?,?,?,?,?,?,?,?,?,1)",
                       (doc_id, "file", doc_id, "2026-08-01", "2026-08-01T00:00:00+00:00", doc_id,
                        C.sha256_text(doc_id), "k", now, now))
            db.execute("INSERT INTO chunks(doc_id, seq, date, text, text_hash) VALUES (?,?,?,?,?)",
                       (doc_id, 0, "2026-08-01", text, C.sha256_text(text)))
        C.meta_set(db, "index_gen", "2")
        db.commit()
        db.close()
        if main:
            folder = C.P.vec_dir / ("%s-abcd1234" % main)
            folder.mkdir(parents=True)
            con = sqlite3.connect(str(folder / "vec.db"))
            con.enable_load_extension(True)
            sqlite_vec.load(con)
            con.executescript("CREATE TABLE state(key TEXT PRIMARY KEY, value TEXT NOT NULL);"
                              "CREATE TABLE vid(vid INTEGER PRIMARY KEY, text_hash TEXT UNIQUE NOT NULL, "
                              "created TEXT NOT NULL, last_ref TEXT NOT NULL);"
                              "CREATE VIRTUAL TABLE v USING vec0(vid INTEGER PRIMARY KEY, embedding float[%d] "
                              "distance_metric=cosine);" % DIM)
            for text in texts.values():
                cur = con.execute("INSERT INTO vid(text_hash, created, last_ref) VALUES (?, 'x', 'x')",
                                  (C.sha256_text(text),))
                con.execute("INSERT INTO v(vid, embedding) VALUES (?, ?)", (cur.lastrowid, bow(text).tobytes()))
            con.commit()
            con.close()
        sid = searchlog.record_search({"ts": "2026-09-01T05:00:00+00:00", "asker": "cli", "initiator": "claude",
                                    "session_id": None, "query": "red kayak", "mode": "full", "mode_used": "fast",
                                    "scope": C.Scope(), "k": 8, "qvec": bow("red kayak"),
                                    "embed_model": "%s@abcd1234" % main, "vec_top": [], "shown": ["file:a.md"]})
        searchlog.mark(sid, "used", ["1"], by="test")
        return sid

    def replay(self, main):
        out = []
        with contextlib.ExitStack() as st:
            st.enter_context(stub_module("hayfind.models", stub_models(main, self.events)))
            st.enter_context(stub_module("hayfind.gpu", stub_gpu()))
            from hayfind import replay as R
            rc = R.run(out=out.append)
        return rc, "\n".join(out)

    def rows(self):
        db = searchlog.open_log(readonly=True)
        try:
            return [(r[0], r[1], r[2], json.loads(r[3]))
                    for r in db.execute("SELECT search_id, method, rank, models FROM replays ORDER BY method")]
        finally:
            db.close()

    def test_only_the_main_vector_rows(self):
        sid = self.world("m-key")
        rc, out = self.replay("m-key")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.rows(), [(sid, "vec:m-key", 1, ["m-key@abcd1234"])])
        self.assertEqual(self.events, [], "no model is loaded")
        self.assertEqual(StubLock.made, [("replay", ["m-key@abcd1234"])])
        self.assertIn("(vec:m-key)", out)
        self.assertIn("replay: 1 searches replayed", out)

    def test_no_embedder_nothing_to_replay(self):
        self.world(None)
        rc, out = self.replay(None)
        self.assertEqual(rc, 0, out)
        self.assertIn("no embedder (exact search only): nothing to replay", out)
        self.assertEqual((self.rows(), self.events, StubLock.made), ([], [], []))


if __name__ == "__main__":
    unittest.main()
