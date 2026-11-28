"""test_v_replay.py: replay hides a chunk whose ts is after the search and a document born after it, uses the same
candidates for all four methods, skips exact searches, runs one model at a time, yields and stops on battery with
its finished rows committed; and report.compare prints what the benchmark the ranking came from prints, on fixed
inputs (its output frozen in fixtures/benchmark-outputs.json).

    scripts/run-tests.sh test_v_replay

The models and gpu modules are stubbed (deterministic bag-of-words embedders, a token-overlap reranker, a lock that
records what it was asked), so these tests pin replay's own logic. One more test runs replay on the real models,
gpu and embed modules with their fake models. No real model, no real state, no network.
"""
from __future__ import annotations

import argparse
import ast
import atexit
import contextlib
import hashlib
import importlib
import io
import json
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from _harness import BENCH_DIR, HERE, require_temp_home, stub_module, temp_tree, zoned  # noqa: E402

from _harness import LEGACY_STATE  # noqa: E402  (the old engine's state folder, never spelled here)
from _legacy_zone import in_zone  # noqa: E402
_REAL_STATE = os.path.realpath(os.path.expanduser("~/" + os.path.basename(LEGACY_STATE)))
_T = temp_tree("ls-ev-")          # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_FAKE_BATTERY"] = "0"
if os.path.realpath(os.environ["HAYFIND_HOME"]) == _REAL_STATE:
    raise SystemExit("test_v_replay refuses to run against the real %s (the old engine's state folder)" % _REAL_STATE)
require_temp_home("test_v_replay")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

import numpy as np        # noqa: E402
import sqlite_vec         # noqa: E402

from hayfind import common as C     # noqa: E402
from hayfind import searchlog             # noqa: E402
from hayfind import report          # noqa: E402

MAIN, CHALLENGER, RERANK = "nemotron3-8b", "f2llm-v2-4b", "nemotron35-rerank-8b"
DIMS = {MAIN: 64, CHALLENGER: 48}
EVENTS = []


def bow(text, dim):
    v = np.zeros(dim, dtype=np.float32)
    for t in re.findall(r"\w+", text.lower()):
        v[int(hashlib.sha1(t.encode()).hexdigest(), 16) % dim] += 1.0
    n = np.linalg.norm(v)
    return v / n if n else v


class StubEmbedder(object):
    def __init__(self, key):
        self.key, self.dim = key, DIMS[key]

    def encode_queries(self, texts):
        EVENTS.append("encode:%s" % self.key)
        return np.stack([bow(t, self.dim) for t in texts])


class StubReranker(object):
    def score(self, query, passages, batch_size=8):
        EVENTS.append("rerank")
        q = set(re.findall(r"\w+", query.lower()))
        return [float(len(q & set(re.findall(r"\w+", p.lower())))) for p in passages]


def stub_models():
    m = types.ModuleType("models")
    m.MAIN, m.CHALLENGER, m.RERANK = MAIN, CHALLENGER, RERANK
    m.MODELS = {MAIN: {"dim": DIMS[MAIN]}, CHALLENGER: {"dim": DIMS[CHALLENGER]}}
    m.RERANKERS = {RERANK: {"rev": "f88f8d9104726747791283ab156d2fcdb29e90a7"}}
    m.vec_folder = lambda key: C.P.vec_dir / ("%s-abcd1234" % key)
    m.model_tag = lambda key: "%s@%s" % (key, "f88f8d91" if key == RERANK else "abcd1234")

    def load_embedder(key):
        EVENTS.append("load_embedder:%s" % key)
        return StubEmbedder(key)

    def load_reranker(key=RERANK):
        EVENTS.append("load_reranker")
        return StubReranker()
    m.load_embedder, m.load_reranker = load_embedder, load_reranker
    m.mps_flush = lambda: EVENTS.append("flush")
    return m


class StubLock(object):
    grant = True
    yield_now = False
    acquired, released = [], [0]

    def __init__(self, role, models=None):
        self.role, self.models = role, models

    def acquire(self, wait_s, ask_yield=False, deadline=None):
        StubLock.acquired.append((self.role, wait_s, ask_yield))
        return StubLock.grant

    def release(self):
        StubLock.released[0] += 1

    def should_yield(self):
        return StubLock.yield_now


def stub_gpu():
    g = types.ModuleType("gpu")
    g.EXIT_YIELDED, g.EXIT_ON_BATTERY = 75, 76
    g.GpuLock = StubLock
    return g


STUBS = {"hayfind.models": stub_models(), "hayfind.gpu": stub_gpu()}
with contextlib.ExitStack() as _stubs:              # leave sys.modules as found; each test installs the stubs
    for _k, _v in STUBS.items():
        _stubs.enter_context(stub_module(_k, _v))
    from hayfind import replay as R      # noqa: E402

SA = "aaaaaaaa-0000-0bde-03a8-a8d9a8bb98fb"         # a session that went on after the search
SB = "bbbbbbbb-0000-07cd-0e5f-c8c8d4dcf69d"         # the asking session
T = in_zone("2026-09-01T05:00:00Z")                 # the search: between the two exchanges of SA below
BEFORE, AFTER = zoned("2026-08-01T10:00:00"), zoned("2026-09-02T10:00:00")


def wipe_home():
    for p in C.HOME.iterdir():
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(str(p))
        else:
            p.unlink()


def add_doc(db, doc_id, source, texts, born, date="2026-09-01", ts=None, ws=()):
    now = C.now_iso()
    db.execute("INSERT INTO documents(doc_id, source, title, date, born, path, content_hash, source_key, first_seen, "
               "last_seen, n_chunks) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               (doc_id, source, doc_id, date, born, doc_id, C.sha256_text(doc_id), "k", now, now, len(texts)))
    for t in ws:
        db.execute("INSERT INTO doc_tags VALUES (?, 'ws', ?)", (doc_id, t))
    ids = []
    for i, text in enumerate(texts):
        cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,?,?,?,?,?)",
                         (doc_id, i, date, ts[i] if ts else None, text, C.sha256_text(text)))
        ids.append(cur.lastrowid)
    return ids


def build_vec(key, embed):
    """vec/<key>-abcd1234/vec.db in the vector folders' layout, every chunk text embedded."""
    folder = C.P.vec_dir / ("%s-abcd1234" % key)
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(folder / "vec.db"))
    con.enable_load_extension(True)
    sqlite_vec.load(con)
    con.executescript("CREATE TABLE state(key TEXT PRIMARY KEY, value TEXT NOT NULL);"
                      "CREATE TABLE vid(vid INTEGER PRIMARY KEY, text_hash TEXT UNIQUE NOT NULL, created TEXT NOT NULL, "
                      "last_ref TEXT NOT NULL);"
                      "CREATE VIRTUAL TABLE v USING vec0(vid INTEGER PRIMARY KEY, embedding float[%d] "
                      "distance_metric=cosine);" % DIMS[key])
    ix = C.open_index(readonly=True)
    texts = dict(ix.execute("SELECT text_hash, text FROM chunks").fetchall())
    ix.close()
    for h, t in sorted(texts.items()):
        cur = con.execute("INSERT INTO vid(text_hash, created, last_ref) VALUES (?, 'x', 'x')", (h,))
        con.execute("INSERT INTO v(vid, embedding) VALUES (?, ?)", (cur.lastrowid, embed(t).astype(np.float32).tobytes()))
    con.commit()
    con.close()


class Base(unittest.TestCase):
    def setUp(self):
        wipe_home()
        EVENTS[:] = []
        StubLock.grant, StubLock.yield_now = True, False
        StubLock.acquired[:] = []
        StubLock.released[0] = 0
        stubs = contextlib.ExitStack()
        for k, v in STUBS.items():
            stubs.enter_context(stub_module(k, v))
        self.addCleanup(stubs.close)
        db = C.open_index()
        self.a = add_doc(db, "convo:" + SA, "convo",
                         ["Session: Planning · 2026-09-01\nAlex: kiwi orchard planning",
                          "Session: Planning · 2026-09-01\nAlex: zebra crossing answer is the striped one"],
                         born=in_zone("2026-09-01T04:00:00Z"), ts=["2026-09-01T04:00:00Z", "2026-09-01T06:00:00Z"])
        self.b = add_doc(db, "convo:" + SB, "convo", ["Session: Mine · 2026-09-01\nAlex: zebra crossing guide zebra"],
                         born=in_zone("2026-09-01T03:00:00Z"), ts=["2026-09-01T03:00:00Z"])
        self.old = add_doc(db, "file:old.md", "file", ["File: old.md › Guide\nzebra crossing guide for pedestrians"],
                           born=BEFORE, date="2026-08-01", ws=["Home"])
        self.new = add_doc(db, "file:new.md", "file", ["File: new.md › X\nzebra crossing guide zebra crossing guide"],
                           born=AFTER, date="2026-09-02", ws=["Home"])
        add_doc(db, "note:N1", "note", ["Note: Shopping · Notes · 2026-08-01\nbuy kiwi and bread"], born=BEFORE)
        add_doc(db, "rem:x:R1", "reminder", ["Reminder · list Home · open · created 2026-08-01\nzebra paint for the crossing"],
                born=BEFORE)
        C.meta_set(db, "index_gen", "3")
        db.commit()
        db.close()
        for key in (MAIN, CHALLENGER):
            build_vec(key, lambda t, k=key: bow(t, DIMS[k]))

    def search(self, query, answers, mode="full", tag=MAIN + "@abcd1234", qvec=True, found=None):
        scope = C.Scope(exclude_sessions=[SB])
        sid = searchlog.record_search({"ts": T, "asker": "claude-session", "initiator": searchlog.OWNER_INITIATOR, "session_id": SB,
                                    "query": query, "mode": mode, "mode_used": mode, "scope": scope, "k": 8,
                                    "qvec": bow(query, DIMS[MAIN]) if qvec and mode != "exact" else None,
                                    "embed_model": tag, "vec_top": [], "shown": answers})
        if answers:
            searchlog.mark(sid, "used", ["1"], by="test")
        if found:
            searchlog.mark(sid, "not-it", found=found, by="test")
        return sid

    def replays(self):
        db = searchlog.open_log(readonly=True)
        try:
            return {(r[0], r[1]): {"rank": r[2], "rr": r[3], "n_cand": r[4], "models": json.loads(r[5])}
                    for r in db.execute("SELECT search_id, method, rank, rr, n_cand, models FROM replays")}
        finally:
            db.close()

    def run_replay(self, **kw):
        out = []
        rc = R.run(out=out.append, **kw)
        return rc, "\n".join(out)


class TestReplay(Base):
    def test_four_methods_over_the_same_candidates(self):
        s1 = self.search("zebra crossing guide", ["file:old.md"])
        s2 = self.search("zebra crossing answer", [], mode="fast", found="convo:" + SA)
        s3 = self.search("zebra", ["file:old.md"], mode="exact")
        s4 = self.search("zebra crossing guide", ["file:old.md"], tag=MAIN + "@deadbeef")
        rc, out = self.run_replay()
        self.assertEqual(rc, 0, out)
        rows = self.replays()
        names = report.method_names()
        for sid in (s1, s2):
            got = {m: rows[(sid, m)] for m in names.values()}
            self.assertEqual(len({r["n_cand"] for r in got.values()}), 1, got)        # one candidate set
        self.assertFalse(any(k[0] in (s3, s4) for k in rows))                        # exact / other model: not replayed
        self.assertIn("other_model 1", out)
        self.assertEqual(rows[(s1, names["rr_main"])]["models"], [MAIN + "@abcd1234", RERANK + "@f88f8d91"])
        self.assertEqual(rows[(s1, names["vec_ch"])]["models"], [CHALLENGER + "@abcd1234"])
        self.assertEqual(StubLock.acquired, [("replay", 20 * 60, False)])
        self.assertEqual(StubLock.released[0], 1)

    def test_born_after_and_the_asking_session_are_hidden(self):
        s1 = self.search("zebra crossing guide", ["file:old.md"])
        self.assertEqual(self.run_replay()[0], 0)
        names = report.method_names()
        for m in names.values():
            self.assertEqual(self.replays()[(s1, m)]["rank"], 1, m)        # new.md and the session's own text gone
        ix = C.open_index(readonly=True)
        table = R.Table(ix)
        cand = table.mask(C.Scope(exclude_sessions=[SB]), C.parse_ts(T).timestamp())
        ids = set(int(x) for x in table.chunk_id[cand])
        ix.close()
        self.assertNotIn(self.new[0], ids)
        self.assertNotIn(self.b[0], ids)
        self.assertIn(self.old[0], ids)
        self.assertEqual(self.replays()[(s1, names["vec_main"])]["n_cand"], len(ids))

    def test_an_exchange_after_the_search_is_hidden(self):
        s2 = self.search("zebra crossing answer", [], mode="fast", found="convo:" + SA)
        self.assertEqual(self.run_replay()[0], 0)
        ix = C.open_index(readonly=True)
        table = R.Table(ix)
        cand = table.mask(C.Scope(exclude_sessions=[SB]), C.parse_ts(T).timestamp())
        ids = set(int(x) for x in table.chunk_id[cand])
        main = R.load_space(MAIN)
        groups = R.vec_rank(ix, table, cand, table.rows_in(main), main, bow("zebra crossing answer", DIMS[MAIN]))
        ix.close()
        self.assertIn(self.a[0], ids)
        self.assertNotIn(self.a[1], ids)                                       # 06:00 UTC, after the 05:00 search
        g = [g for g in groups if "convo:" + SA in g["docs"]][0]
        self.assertEqual(g["best_chunk"], self.a[0])
        self.assertGreater(self.replays()[(s2, report.method_names()["vec_main"])]["rank"], 1)

    def test_one_model_at_a_time(self):
        self.search("zebra crossing guide", ["file:old.md"])
        self.run_replay()
        self.assertEqual([e for e in EVENTS if not e.startswith(("encode", "rerank"))],
                         ["load_embedder:" + CHALLENGER, "flush", "load_reranker", "flush"])
        self.assertNotIn("load_embedder:" + MAIN, EVENTS)                       # the logged vector is enough

    def test_yield_commits_what_is_done_and_exits_75(self):
        s1 = self.search("zebra crossing guide", ["file:old.md"])
        StubLock.yield_now = True
        rc, out = self.run_replay()
        self.assertEqual(rc, 75)
        self.assertIn("yielded to a search", out)
        self.assertEqual(sorted(m for (sid, m) in self.replays()), [report.method_names()["vec_main"]])
        self.assertEqual(StubLock.released[0], 1)
        self.assertEqual(EVENTS, [])                                            # stopped before any model
        StubLock.yield_now = False
        self.assertEqual(self.run_replay()[0], 0)                               # the next run completes it
        self.assertEqual(len([k for k in self.replays() if k[0] == s1]), 4)

    def test_on_battery_exits_76_before_loading_anything(self):
        self.search("zebra crossing guide", ["file:old.md"])
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_BATTERY": "1"}):
            rc, out = self.run_replay()
        self.assertEqual(rc, 76)
        self.assertEqual((EVENTS, StubLock.acquired, self.replays()), ([], [], {}))

    def test_gpu_busy_is_exit_5(self):
        self.search("zebra crossing guide", ["file:old.md"])
        StubLock.grant = False
        self.assertEqual(self.run_replay(wait_gpu=0.01)[0], 5)
        self.assertEqual(EVENTS, [])

    def test_no_search_log_yet_is_exit_0(self):
        """Before the first search there is no log.db; the daily step must pass, not fail every hourly job
        from 03:33 on."""
        self.assertFalse(C.P.log_db.exists())
        rc, out = self.run_replay()
        self.assertEqual((rc, out), (0, "replay: no searches logged yet"))
        self.assertEqual((EVENTS, StubLock.acquired), ([], []))
        self.assertEqual(searchlog.found_searches(), [])
        self.assertFalse(C.P.log_db.exists())

    def test_only_new_or_changed_searches_are_replayed(self):
        s1 = self.search("zebra crossing guide", ["file:old.md"])
        self.run_replay()
        EVENTS[:] = []
        rc, out = self.run_replay()
        self.assertIn("0 to replay", out)
        self.assertEqual(EVENTS, [])
        searchlog.mark(s1, "used", ["rem:x:R1"], by="test")                        # the answer set changed
        self.run_replay()
        self.assertIn("load_reranker", EVENTS)
        db = searchlog.open_log(readonly=True)
        ans = db.execute("SELECT DISTINCT answer FROM replays WHERE search_id=?", (s1,)).fetchall()
        db.close()
        self.assertEqual(ans, [(json.dumps(["file:old.md", "rem:x:R1"]),)])

    def test_an_answer_no_longer_indexed_drops_the_search(self):
        self.search("zebra crossing guide", ["file:gone.md"])
        rc, out = self.run_replay()
        self.assertEqual(rc, 0)
        self.assertIn("no longer indexed", out)
        self.assertEqual(self.replays(), {})

    def test_without_a_challenger_index_only_the_main_methods(self):
        shutil.rmtree(str(C.P.vec_dir / (CHALLENGER + "-abcd1234")))
        s1 = self.search("zebra crossing guide", ["file:old.md"])
        rc, out = self.run_replay()
        self.assertEqual(rc, 0)
        names = report.method_names()
        self.assertEqual(sorted(m for (sid, m) in self.replays()), sorted([names["vec_main"], names["rr_main"]]))
        self.assertNotIn("load_embedder:" + CHALLENGER, EVENTS)

    def test_rerank_orders_the_top_20_and_keeps_the_rest(self):
        ix = C.open_index(readonly=True)
        groups = [{"rep": d, "docs": [d], "best_chunk": c, "score": 1.0 - i / 10}
                  for i, (d, c) in enumerate([("note:N1", None), ("file:old.md", self.old[0])])]
        groups[0]["best_chunk"] = ix.execute("SELECT chunk_id FROM chunks WHERE doc_id='note:N1'").fetchone()[0]
        out = R.rerank(ix, StubReranker(), "zebra crossing guide", groups)
        self.assertEqual([g["rep"] for g in out], ["file:old.md", "note:N1"])
        many = [dict(groups[0], rep="x%d" % i) for i in range(25)]
        out = R.rerank(ix, StubReranker(), "q", many)
        self.assertEqual([g["rep"] for g in out[20:]], ["x%d" % i for i in range(20, 25)])
        ix.close()


class TestRealModules(Base):
    """Replay on the real models, gpu and embed modules with their fake models (skipped should they not import
    with the interface replay relies on)."""

    def test_replay_with_package_d(self):
        import hayfind
        names = ("hayfind.models", "hayfind.gpu", "hayfind.embed")
        saved = {k: (sys.modules.pop(k, None), hayfind.__dict__.pop(k.rpartition(".")[2], None)) for k in names}
        try:
            try:
                M = importlib.import_module("hayfind.models")
                G = importlib.import_module("hayfind.gpu")
                E = importlib.import_module("hayfind.embed")
            except Exception as e:                    # noqa: BLE001
                self.skipTest("the models, gpu and embed modules don't import: %s" % e)
            for need in ("model_tag", "vec_folder", "load_embedder", "load_reranker", "mps_flush", "MAIN"):
                self.assertTrue(hasattr(M, need), need)
            if not all(hasattr(x, n) for x, n in ((E, "open_vec"), (E, "commit_vectors"), (G, "GpuLock"))):
                self.skipTest("embed/gpu_lock lack open_vec, commit_vectors or GpuLock")
            shutil.rmtree(str(C.P.vec_dir))
            ix = C.open_index(readonly=True)
            texts = dict(ix.execute("SELECT text_hash, text FROM chunks").fetchall())
            ix.close()
            for key in (M.MAIN, M.CHALLENGER):
                emb = M.load_embedder(key)
                hashes = sorted(texts)
                vecs = emb.encode_docs([texts[h] for h in hashes])
                vdb = E.open_vec(key, create=True)
                E.commit_vectors(vdb, hashes, vecs, C.now_iso())
                vdb.close()
            q = "zebra crossing guide"
            qv = M.load_embedder(M.MAIN).encode_queries([q])[0]
            sid = searchlog.record_search({"ts": T, "asker": "test", "initiator": searchlog.OWNER_INITIATOR, "session_id": SB, "query": q,
                                        "mode": "full", "mode_used": "full", "scope": C.Scope(exclude_sessions=[SB]),
                                        "k": 8, "qvec": qv, "embed_model": M.model_tag(M.MAIN), "vec_top": [],
                                        "shown": ["file:old.md"]})
            searchlog.mark(sid, "used", ["1"], by="test")
            with stub_module("hayfind.models", M), stub_module("hayfind.gpu", G):
                rc, out = self.run_replay()
            self.assertEqual(rc, 0, out)
            self.assertEqual(len([k for k in self.replays() if k[0] == sid]), 4, out)
            self.assertFalse(C.GPU.lock.exists() and G.owner())                 # released
        finally:
            for k, (mod, attr) in saved.items():
                if mod is not None:
                    sys.modules[k] = mod
                if attr is not None:
                    setattr(hayfind, k.rpartition(".")[2], attr)

# ------------------------------------------------------------------ compare ≡ the benchmark's compare report

FROZEN = json.loads((HERE / "fixtures" / "benchmark-outputs.json").read_text(encoding="utf-8"))


def _eval_compare():
    """eval_a2.cmd_compare and the group tables it reads, lifted by ast (the bench is never imported)."""
    src = (BENCH_DIR / "eval_a2.py").read_text()
    keep = [n for n in ast.parse(src).body
            if (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "SCOPES"          # and every *GROUPS table
                                                  or getattr(t, "id", "").endswith("GROUPS") for t in n.targets))
            or (isinstance(n, ast.FunctionDef) and n.name == "cmd_compare")]
    import math
    import pathlib
    import statistics
    ns = {"json": json, "math": math, "pathlib": pathlib, "random": random, "statistics": statistics,
          "RESULTS": None}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "eval_a2_compare", "exec"), ns)
    return ns["cmd_compare"]


class TestCompareMatchesEvalA2(unittest.TestCase):
    """report.compare's 'all' line equals the benchmark's for each case: its lines are frozen in the fixture, and
    where the benchmark itself is here (_HAYFIND_TEST_BENCH_DIR) they are checked against it too."""
    def cases(self):
        rnd = random.Random(7)
        ranks = [1, 2, 3, 5, 8, 20, None]
        out = []
        for n in (12, 60, 290):
            a = [rnd.choice(ranks) for _ in range(n)]
            b = [r if rnd.random() < 0.6 else rnd.choice(ranks) for r in a]
            out.append((a, b))
        out.append(([1] * 40, [2] * 40))                       # A clearly better
        out.append(([3] * 30 + [1] * 10, [3] * 40))
        return out

    def test_the_all_line_is_identical(self):
        cases = self.cases()
        self.assertEqual(len(FROZEN["compare_all_lines"]), len(cases))

        def m(r):
            rr = 1.0 / r if r else 0.0
            return {"rank": r, "rr": rr, "r1": int(r == 1), "r5": int(bool(r and r <= 5)), "r10": 0}

        for (a, b), ref in zip(cases, FROZEN["compare_all_lines"]):
            c = report.compare([m(x)["rr"] for x in a], [m(y)["rr"] for y in b])
            self.assertEqual(report.format_compare("all", c), ref)
        if not (BENCH_DIR / "eval_a2.py").is_file():
            return
        cmd_compare = _eval_compare()
        d = Path(tempfile.mkdtemp(prefix="ls-ev-cmp-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(d), True)

        def m(r):
            rr = 1.0 / r if r else 0.0
            return {"rank": r, "rr": rr, "r1": int(r == 1), "r5": int(bool(r and r <= 5)), "r10": 0}

        for a, b in self.cases():
            rows = {str(i): {"group": "named", "set": "a2", "src": "convo", "m": {"A": m(x), "B": m(y)}}
                    for i, (x, y) in enumerate(zip(a, b))}
            f = d / "score.json"
            f.write_text(json.dumps({"rows": rows}))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cmd_compare(argparse.Namespace(score=str(f), a="A", b="B"))
            ref = [l for l in buf.getvalue().splitlines() if l.startswith("all ")][0]
            self.assertIn(ref, FROZEN["compare_all_lines"], "the frozen lines are the benchmark's")
            c = report.compare([m(x)["rr"] for x in a], [m(y)["rr"] for y in b])
            self.assertEqual(report.format_compare("all", c), ref)


if __name__ == "__main__":
    unittest.main()
