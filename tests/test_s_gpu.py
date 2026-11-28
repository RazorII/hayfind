"""test_s_gpu.py: the GPU lock, and the parts of the models module that must work on /usr/bin/python3 (the rows,
vec_folder and its lock, weights_present).

    scripts/run-tests.sh test_s_gpu

The embed-side half of the GPU row (yield and battery exits mid-run, an embed waiting on the server) needs
numpy and sqlite-vec, so it lives in test_v_server.py. No real state, no network, no model: every lock
folder is a temp folder under /tmp/ls-d-*, and the old engine's real state folder is never created.
"""
from __future__ import annotations

import atexit
import json
import os
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import BENCH_DIR, HERE, LIBEXEC, PKG, require_temp_home, temp_tree, zone  # noqa: E402

from _harness import LEGACY_STATE  # noqa: E402  (the old engine's state folder, never spelled here)
_REAL_STATE = os.path.realpath(os.path.expanduser("~/" + os.path.basename(LEGACY_STATE)))
_REAL_EXISTED = os.path.lexists(_REAL_STATE)
_T = temp_tree("ls-d-")          # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
if os.path.realpath(os.environ["HAYFIND_HOME"]) == _REAL_STATE:
    raise SystemExit("test_s_gpu refuses to run against the real %s (the old engine's state folder)" % _REAL_STATE)
require_temp_home("test_s_gpu")

from hayfind import common as C            # noqa: E402
from hayfind import gpu as G               # noqa: E402
from hayfind import models as M            # noqa: E402

PY = sys.executable

HOLDER = r"""
import os, sys, time
sys.path.insert(0, sys.argv[1])
from hayfind import gpu as G
role, mode = sys.argv[2], sys.argv[3]
lk = G.GpuLock(role, ["test-model@00000000"])
if not lk.acquire(10):
    sys.exit(9)
print("held", flush=True)
if mode == "yield":                      # a batch role: check between "encode calls" of 50 ms
    while True:
        if lk.should_yield():
            lk.release()
            sys.exit(G.EXIT_YIELDED)
        time.sleep(0.05)
time.sleep(120)
"""


def mkdtemp():
    return os.path.realpath(tempfile.mkdtemp(prefix="ls-d-", dir="/tmp"))


class GpuDir(object):
    """A fresh lock folder: common.GPU pointed at it in this process, and the env children need."""

    def __enter__(self):
        self.tmp = mkdtemp()
        self.dir = Path(self.tmp) / "run"
        self.dir.mkdir(mode=0o700)
        gpu = SimpleNamespace(lock=self.dir / "gpu.lock", owner=self.dir / "gpu.owner.json",
                              yield_req=self.dir / "yield.request")
        self.patches = [mock.patch.object(C, "GPU_DIR", self.dir), mock.patch.object(C, "GPU", gpu)]
        for p in self.patches:
            p.start()
        self.env = dict(os.environ, HAYFIND_GPU_DIR=str(self.dir), HAYFIND_FAKE_MODELS="1",
                        PYTHONDONTWRITEBYTECODE="1")
        self.children = []
        return self

    def hold(self, role, mode="sleep"):
        """A child process holding the lock in `role`; returns once it holds it."""
        p = subprocess.Popen([PY, "-c", HOLDER, str(PKG.parent), role, mode], env=self.env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.children.append(p)
        r, _, _ = select.select([p.stdout], [], [], 15)
        if not r or p.stdout.readline().strip() != "held":
            raise AssertionError("holder didn't get the lock: %s" % p.stderr.read() if p.poll() is not None else "")
        return p

    def __exit__(self, *a):
        for p in self.children:
            if p.poll() is None:
                p.kill()
            p.wait()
            for f in (p.stdout, p.stderr):
                f.close()
        for p in reversed(self.patches):
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestGpuLock(unittest.TestCase):

    def test_acquire_release_and_owner(self):
        with GpuDir() as g:
            lk = G.GpuLock("embed", ["nemotron3-8b@abcd1234"])
            self.assertTrue(lk.acquire(0))
            o = G.owner()
            self.assertEqual((o["pid"], o["role"], o["models"]), (os.getpid(), "embed", ["nemotron3-8b@abcd1234"]))
            for f in (C.GPU.lock, C.GPU.owner):
                self.assertEqual(stat.S_IMODE(os.stat(str(f)).st_mode), 0o600, f)
            self.assertTrue(lk.acquire(0), "a second acquire by the holder is a no-op")
            lk.release()
            self.assertIsNone(G.owner())
            self.assertFalse(C.GPU.owner.exists())
            lk.release()                                         # twice is harmless

    def test_unknown_role_is_refused(self):
        with self.assertRaises(ValueError):
            G.GpuLock("gamer", [])

    def test_a_second_holder_waits_and_the_kernel_frees_a_dead_one(self):
        with GpuDir() as g:
            p = g.hold("bench")
            lk = G.GpuLock("embed", [])
            t0 = time.monotonic()
            self.assertFalse(lk.acquire(0.5))
            self.assertGreaterEqual(time.monotonic() - t0, 0.45)
            o = G.owner()
            self.assertEqual((o["pid"], o["role"]), (p.pid, "bench"))
            p.kill()
            p.wait()
            self.assertIsNone(G.owner(), "a dead holder's owner.json isn't trusted")
            self.assertTrue(C.GPU.owner.exists(), "the stale label is still there; owner() ignores it")
            t0 = time.monotonic()
            self.assertTrue(lk.acquire(5))
            self.assertLess(time.monotonic() - t0, 1.0, "the kernel released the dead holder's flock")
            self.assertEqual(G.owner()["pid"], os.getpid())
            lk.release()

    def test_the_server_asks_a_batch_role_to_yield(self):
        with GpuDir() as g:
            p = g.hold("embed", "yield")
            lk = G.GpuLock("server", [])
            t0 = time.monotonic()
            self.assertTrue(lk.acquire(10, ask_yield=True))
            self.assertLess(time.monotonic() - t0, 3)
            self.assertEqual(p.wait(5), G.EXIT_YIELDED)
            self.assertFalse(C.GPU.yield_req.exists(), "an answered request is cleared")
            self.assertEqual(G.owner()["role"], "server")
            lk.release()

    def test_the_bench_and_others_are_never_asked(self):
        for role in ("bench", "smoke", "check"):
            with GpuDir() as g:
                g.hold(role)
                lk = G.GpuLock("server", [])
                self.assertFalse(lk.acquire(0.6, ask_yield=True))
                self.assertFalse(C.GPU.yield_req.exists(), role)

    def test_the_server_waits_for_short_holders_but_not_the_bench(self):
        # the bench holds the lock for hours and never yields: a search answers in exact mode at once rather than
        # after 90 s; smoke and check finish in minutes, so the wait can still pay off
        for role, waits in (("bench", False), ("smoke", True), ("check", True)):
            with GpuDir() as g:
                g.hold(role)
                t0 = time.monotonic()
                self.assertFalse(G.GpuLock("server", []).acquire(1.0, ask_yield=True))
                took = time.monotonic() - t0
                self.assertTrue(took >= 0.9 if waits else took < 0.5, "%s: %.2f s" % (role, took))
        with GpuDir() as g:
            g.hold("bench")
            t0 = time.monotonic()
            self.assertFalse(G.GpuLock("embed", []).acquire(0.6), "a batch role still waits its full time")
            self.assertGreaterEqual(time.monotonic() - t0, 0.55)

    def test_no_request_without_ask_yield(self):
        with GpuDir() as g:
            g.hold("embed", "yield")
            self.assertFalse(G.GpuLock("embed", []).acquire(0.5))
            self.assertFalse(C.GPU.yield_req.exists())

    def test_should_yield_only_for_a_request_newer_than_our_start(self):
        with GpuDir() as g:
            G._write_json(C.GPU.yield_req, {"pid": 1, "at": time.time() - 10})
            lk = G.GpuLock("replay", [])
            self.assertFalse(lk.should_yield(), "not held yet")
            self.assertTrue(lk.acquire(0))
            self.assertFalse(lk.should_yield(), "an old request is spent")
            G._write_json(C.GPU.yield_req, {"pid": 1, "at": time.time() + 0.01})
            self.assertTrue(lk.should_yield())
            C.GPU.yield_req.write_text("not json")
            self.assertFalse(lk.should_yield())
            lk.release()

    def test_wait_free(self):
        with GpuDir() as g:
            self.assertTrue(G.wait_free(0))
            p = g.hold("challenger")
            t0 = time.monotonic()
            self.assertFalse(G.wait_free(0.5))
            self.assertGreaterEqual(time.monotonic() - t0, 0.45)
            p.kill()
            p.wait()
            self.assertTrue(G.wait_free(5))

    def test_a_deadline_ends_the_wait(self):
        with GpuDir() as g:
            g.hold("bench")
            from datetime import datetime, timedelta
            dl = datetime.now(zone()) + timedelta(seconds=0.8)
            t0 = time.monotonic()
            self.assertFalse(G.GpuLock("embed", []).acquire(None, deadline=dl))
            self.assertLess(time.monotonic() - t0, 3)

    def test_the_lock_folder_needs_its_parent(self):
        with GpuDir() as g:
            missing = Path(g.tmp) / "nohome" / "run"
            with mock.patch.object(C, "GPU_DIR", missing), \
                    mock.patch.object(C, "GPU", SimpleNamespace(lock=missing / "gpu.lock",
                                                                owner=missing / "gpu.owner.json",
                                                                yield_req=missing / "yield.request")):
                with self.assertRaises(FileNotFoundError):
                    G.GpuLock("embed", []).acquire(0)
            self.assertFalse(missing.parent.exists(), "never creates the old state folder itself")

    def test_cli_owner_and_wait_free(self):
        with GpuDir() as g:
            run = lambda *a: subprocess.run([PY, str(LIBEXEC / "hayfind-run"), "gpu"] + list(a), env=g.env,  # noqa: E731
                                            capture_output=True, text=True, timeout=30)
            r = run("owner")
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "null"))
            p = g.hold("replay")
            r = run("owner")
            self.assertEqual(json.loads(r.stdout)["pid"], p.pid)
            self.assertEqual(run("wait-free", "--timeout", "0.3").returncode, 1)
            p.kill()
            p.wait()
            self.assertEqual(run("wait-free", "--timeout", "5").returncode, 0)


class TestFixedLockPath(unittest.TestCase):
    """The lock lives in the profile's gpu.lock_dir (else <state>/run) whatever HAYFIND_HOME says; moving it with
    HAYFIND_GPU_DIR needs fake models."""

    def child(self, env_extra, drop=()):
        t = mkdtemp()
        try:
            env = {k: v for k, v in os.environ.items() if not k.startswith("HAYFIND_")}
            env.update(HAYFIND_HOME=os.path.join(t, "home"), PYTHONDONTWRITEBYTECODE="1")
            env.update(env_extra)
            for k in drop:
                env.pop(k, None)
            return subprocess.run([PY, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from hayfind import gpu, common;"
                                   "print(common.GPU.lock)", str(PKG.parent)],
                                  env=env, capture_output=True, text=True, timeout=30)
        finally:
            shutil.rmtree(t, ignore_errors=True)

    def test_gpu_dir_is_refused_without_fake_models(self):
        r = self.child({"HAYFIND_GPU_DIR": "/tmp/ls-d-elsewhere"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("HAYFIND_GPU_DIR is refused", r.stderr)

    def test_gpu_dir_moves_only_with_fake_models(self):
        r = self.child({"HAYFIND_GPU_DIR": "/tmp/ls-d-elsewhere", "HAYFIND_FAKE_MODELS": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "/tmp/ls-d-elsewhere/gpu.lock")

    def test_the_default_lock_ignores_a_scratch_home(self):
        # The default lock folder is the profile's gpu.lock_dir: a scratch HAYFIND_HOME doesn't move it. With no
        # lock folder in the profile it is the state home's run/ folder.
        t = mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        prof = os.path.join(t, "profile.json")
        with open(prof, "w") as f:
            f.write('{"contract": "profile", "contract_version": 1, "gpu": {"lock_dir": "~/gpu-lock-for-a-test"}}')
        r = self.child({"HAYFIND_PROFILE": prof})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), os.path.join(os.path.expanduser("~"), "gpu-lock-for-a-test", "gpu.lock"))
        r = self.child({}, drop=("HAYFIND_PROFILE",))      # no profile: the scratch home's own run/ folder
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.strip().endswith(os.path.join("home", "run", "gpu.lock")), r.stdout)
        self.assertEqual(os.path.lexists(_REAL_STATE), _REAL_EXISTED, "importing never creates the old state folder")


class TestModelsStdlib(unittest.TestCase):

    def test_import_needs_neither_torch_nor_numpy(self):
        r = subprocess.run([PY, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from hayfind import models; import os;"
                            "print('torch' in sys.modules, 'numpy' in sys.modules, os.environ['HF_HUB_OFFLINE'],"
                            "os.environ['TRANSFORMERS_OFFLINE'], os.environ['TOKENIZERS_PARALLELISM'])", str(PKG.parent)],
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"), capture_output=True, text=True,
                           timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ["False", "False", "1", "1", "false"])

    def test_rows_are_the_pinned_ones(self):
        self.assertEqual((M.MAIN, M.CHALLENGER, M.RERANK), ("nemotron3-8b", "f2llm-v2-4b", "nemotron35-rerank-8b"))
        self.assertTrue(M.MODELS[M.MAIN]["rev"].startswith("d1f2f257"))
        self.assertTrue(M.RERANKERS[M.RERANK]["rev"].startswith("f88f8d91"))
        self.assertTrue(M.MODELS[M.CHALLENGER]["rev"].startswith("3e565254"))
        self.assertEqual((M.MODELS[M.MAIN]["dim"], M.MODELS[M.CHALLENGER]["dim"]), (4096, 2560))

    @unittest.skipUnless((BENCH_DIR / "models.py").exists(), "the benchmark folder isn't here")
    def test_rows_equal_the_bench(self):
        self.assertEqual(M.bench_drift(BENCH_DIR), [])
        with mock.patch.dict(M.MODELS[M.MAIN], q="query:"):
            self.assertTrue(any("nemotron3-8b.q" in d for d in M.bench_drift(BENCH_DIR)))

    def test_vec_folder_follows_the_lock(self):
        base = M.vec_folder(M.MAIN)
        self.assertEqual(base.parent, C.P.vec_dir)
        self.assertRegex(base.name, r"^nemotron3-8b-[0-9a-f]{8}$")
        for field, value in (("rev", "0" * 40), ("q", "query:"), ("d", "passage:"), ("id", "nvidia/Other")):
            with mock.patch.dict(M.MODELS[M.MAIN], {field: value}):
                self.assertNotEqual(M.vec_folder(M.MAIN), base, field)
        with mock.patch.object(C, "MAX_TOKENS", 512):
            self.assertNotEqual(M.vec_folder(M.MAIN), base, "max_tokens")
        with mock.patch.object(C, "PAD_MULTIPLE", 32):
            self.assertNotEqual(M.vec_folder(M.MAIN), base, "pad_multiple")
        self.assertEqual(M.vec_folder(M.MAIN), base, "deterministic")
        self.assertNotEqual(M.vec_folder(M.CHALLENGER).name.split("-")[-1], base.name.split("-")[-1])

    def test_fake_and_real_locks_never_share_a_folder(self):
        fake = M.vec_folder(M.MAIN)
        env = {k: v for k, v in os.environ.items() if k != "HAYFIND_FAKE_MODELS"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(C, "FAKE_MODELS", False):
            real = M.vec_folder(M.MAIN)
            row = M.lock_row(M.MAIN)
        self.assertNotEqual(fake, real)
        self.assertEqual((row["model"], row["dim"], row["dtype"], row["max_tokens"], row["pad_multiple"]),
                         ("nvidia/Nemotron-3-Embed-8B-BF16", 4096, "bfloat16", 1024, 64))
        self.assertEqual((row["q_prompt"], row["d_prompt"], row["encode_kw"]), ("query: ", "passage: ", {}))

    def test_lock_matches_ignores_built_and_key_only(self):
        lock = dict(M.lock_row(M.MAIN), built="2026-11-02 12:00", key=M.MAIN)
        self.assertTrue(M.lock_matches(lock, M.MAIN))
        self.assertFalse(M.lock_matches(dict(lock, d_prompt="passage:"), M.MAIN))
        self.assertFalse(M.lock_matches(dict(lock, dim=lock["dim"] + 1), M.MAIN))
        self.assertFalse(M.lock_matches(None, M.MAIN))
        self.assertFalse(M.lock_matches(M.lock_row(M.CHALLENGER), M.MAIN))

    def test_model_tags(self):
        self.assertEqual(M.model_tag(M.MAIN), "nemotron3-8b@" + M.lock8(M.MAIN))
        self.assertEqual(M.model_tag(M.RERANK), "nemotron35-rerank-8b@f88f8d91")
        self.assertEqual(M.resolve_key("main"), M.MAIN)
        self.assertEqual(M.resolve_key("challenger"), M.CHALLENGER)
        with self.assertRaises(KeyError):
            M.resolve_key("nope")

    def test_footprint_is_measured(self):
        cur, peak = M.footprint_mb()
        self.assertGreater(cur, 1)
        self.assertGreaterEqual(peak, cur * 0.5)

    def test_mps_flush_never_imports_torch(self):
        had = "torch" in sys.modules
        M.mps_flush()
        self.assertEqual("torch" in sys.modules, had)


class TestWeightsPresent(unittest.TestCase):
    """A fake hub cache with the hub's own layout: snapshots/<rev>/<file> are links into blobs/."""

    def setUp(self):
        self.tmp = mkdtemp()
        self.hub = Path(self.tmp) / "hub"
        row = M.MODELS[M.MAIN]
        self.repo = self.hub / ("models--" + row["id"].replace("/", "--"))
        self.snap = self.repo / "snapshots" / row["rev"]
        (self.snap / "1_Pooling").mkdir(parents=True)
        (self.repo / "blobs").mkdir()
        shards = ["model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"]
        self.link("config.json", b'{"model_type": "x"}')
        self.link("model.safetensors.index.json", json.dumps({"weight_map": {"a": shards[0], "b": shards[1]}}).encode())
        for s in shards:
            self.link(s, b"\0" * 64)
        self.link("1_Pooling/config.json", b"{}")
        self.env = mock.patch.dict(os.environ, {"HF_HUB_CACHE": str(self.hub)})
        self.env.start()

    def link(self, rel, data):
        blob = self.repo / "blobs" / ("b%d" % len(os.listdir(str(self.repo / "blobs"))))
        blob.write_bytes(data)
        dst = self.snap / rel
        os.symlink(os.path.relpath(str(blob), str(dst.parent)), str(dst))
        return blob

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_complete_snapshot(self):
        ok, why = M.weights_present(M.MAIN)
        self.assertTrue(ok, why)
        self.assertIn("2 weight files", why)

    def test_no_snapshot(self):
        ok, why = M.weights_present(M.CHALLENGER)
        self.assertFalse(ok)
        self.assertIn("hayfind setup --models", why)

    def test_missing_shard(self):
        os.unlink(str(self.snap / "model-00002-of-00002.safetensors"))
        ok, why = M.weights_present(M.MAIN)
        self.assertFalse(ok)
        self.assertIn("shards missing", why)

    def test_dangling_link(self):
        os.unlink(os.path.realpath(str(self.snap / "model-00001-of-00002.safetensors")))
        ok, why = M.weights_present(M.MAIN)
        self.assertFalse(ok)
        self.assertIn("doesn't resolve", why)

    def test_empty_blob(self):
        Path(os.path.realpath(str(self.snap / "config.json"))).write_bytes(b"")
        ok, why = M.weights_present(M.MAIN)
        self.assertFalse(ok)
        self.assertIn("config.json is empty", why)

    def test_dataless_blob(self):
        real = os.stat

        def fake(p):
            st = real(p)
            if p.endswith("00002.safetensors"):
                return SimpleNamespace(st_size=st.st_size, st_flags=C.SF_DATALESS)
            return st
        with mock.patch.object(M, "_stat", fake):
            ok, why = M.weights_present(M.MAIN)
        self.assertFalse(ok)
        self.assertIn("evicted", why)

    def test_hf_home_is_honoured(self):
        with mock.patch.dict(os.environ, {"HF_HOME": self.tmp}):
            os.environ.pop("HF_HUB_CACHE", None)
            self.assertEqual(M.hub_cache(), self.hub)
            self.assertTrue(M.weights_present(M.MAIN)[0])


class TestCompile(unittest.TestCase):
    """The stdlib-safe modules must compile on /usr/bin/python3 3.9 (the selftest also does this)."""

    @unittest.skipUnless(os.path.exists("/usr/bin/python3"), "no system python")
    def test_py_compile_on_the_system_python(self):
        t = mkdtemp()
        try:
            for f in ("gpu.py", "models.py", "embed.py", "server.py", "test_s_gpu.py"):
                r = subprocess.run(["/usr/bin/python3", "-m", "py_compile", str((HERE if f.startswith("test_") else PKG) / f)],
                                   env=dict(os.environ, PYTHONPYCACHEPREFIX=t), capture_output=True, text=True,
                                   timeout=60)
                self.assertEqual(r.returncode, 0, "%s: %s" % (f, r.stderr))
        finally:
            shutil.rmtree(t, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
