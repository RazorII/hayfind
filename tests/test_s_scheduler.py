"""test_s_scheduler.py: the scheduler on /usr/bin/python3, the interpreter the job runs it on.

The checks shared with test_v_scheduler (the venv's Python) are in _scheduler_checks.py: reading the tools, the
decision table of docs/contracts.md 4.4, the clock in the index's zone, the GPU lock, a heavy step's watcher and
the command line. Here, too, what only the package as a whole can show: the scheduler finds the GPU lock where
common and gpu do, reads its owner as gpu.owner() does, and the job's runs row lists what the scheduler adds.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from _harness import require_temp_home
from _scheduler_checks import HOLDER, SchedulerChecks  # noqa: E402

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_s_scheduler")

from hayfind import common as C          # noqa: E402
from hayfind import config               # noqa: E402
from hayfind import embed    # noqa: E402
from hayfind import gpu as gpu_lock        # noqa: E402
from hayfind import scheduler as SC      # noqa: E402
from hayfind import sources as S         # noqa: E402

OLD_JOB_KEYS = ("steps_ok", "steps_failed", "embed_exit", "challenger_exit", "replay_exit", "deferred_battery",
                "deferred_gpu", "deployed")


class TestScheduler(SchedulerChecks, unittest.TestCase):
    pass


class TestWithThePackage(unittest.TestCase):
    def test_the_gpu_lock_is_where_common_puts_it(self):
        eff = dict(C.SETTINGS)
        self.assertEqual(SC.gpu_dir(dict(os.environ), eff), str(C.GPU_DIR))
        self.assertEqual(Path(SC.gpu_dir(dict(os.environ), eff)) / "gpu.lock", C.GPU.lock)
        self.assertEqual(Path(SC.gpu_dir(dict(os.environ), eff)) / "yield.request", C.GPU.yield_req)

    def test_a_space_remembers_when_it_was_first_whole(self):
        tmp = Path(tempfile.mkdtemp(prefix="hf-cov-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(tmp), True)
        p = tmp / "coverage.json"
        for old, covered, missing, want in (
                (None, 3, 6, {"completed": None}), (None, 9, 0, {"completed": "now"}), (None, 0, 0, {"completed": None}),
                ({"completed": None}, 5, 4, {"completed": None}), ({"completed": None}, 9, 0, {"completed": "now"}),
                ({"completed": "then"}, 9, 5, {"completed": "then"}),       # new text doesn't make it a first build
                ({"covered": 9}, 9, 5, {}), ({"covered": 9}, 14, 0, {"completed": "now"}), ("odd", 1, 1, {"completed": None})):
            if old is None:
                if p.exists():
                    p.unlink()
            else:
                p.write_text(json.dumps(old))
            self.assertEqual(embed._completed(p, covered, missing, "now"), want, (old, covered, missing))

    def test_the_owner_reads_as_gpu_reads_it(self):
        g = str(C.GPU_DIR)
        os.makedirs(g, exist_ok=True)
        self.assertEqual(SC.gpu_owner(g), gpu_lock.owner())
        tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-sco-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(tmp), True)
        (tmp / "holder.py").write_text(HOLDER)
        ready = tmp / "ready"
        p = subprocess.Popen(["/usr/bin/python3", "-I", "-B", str(tmp / "holder.py"), g, str(ready), "0", "embed"])
        try:
            for _ in range(1000):
                if ready.exists():
                    break
                time.sleep(0.02)
            self.assertTrue(ready.exists())
            mine, theirs = SC.gpu_owner(g), gpu_lock.owner()
            self.assertEqual(mine, theirs)
            self.assertEqual(mine["pid"], p.pid)
            lock = gpu_lock.GpuLock("server")
            self.assertFalse(lock.acquire(wait_s=0, ask_yield=True))   # the server asks the holder to yield
            self.assertEqual(p.wait(timeout=20), 75)                    # gpu.py's request works on the holder too
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
            for n in ("gpu.owner.json", "yield.request"):
                try:
                    os.unlink(os.path.join(g, n))
                except OSError:
                    pass

    def test_exit_codes_are_the_engines(self):
        self.assertEqual((SC.EXIT_YIELDED, SC.EXIT_ON_BATTERY), (gpu_lock.EXIT_YIELDED, gpu_lock.EXIT_ON_BATTERY))
        self.assertEqual(SC.EXIT_GPU_BUSY, embed.EXIT_BUSY)

    def test_the_job_row_lists_what_the_scheduler_adds(self):
        job = S.STAT_KEYS["job"]
        self.assertEqual(job[:len(OLD_JOB_KEYS)], OLD_JOB_KEYS)          # the old keys first, in their order
        self.assertEqual(job[len(OLD_JOB_KEYS):], ("mode", "reason", "deferred_user", "stopped"))
        self.assertIs(C.STAT_KEYS, S.STAT_KEYS)

    def test_the_status_shows_the_mode_and_reason(self):
        from hayfind import cmd_status
        st = {"home": "/h", "index": None, "runs": {"job": {
            "run_id": "job-1", "started": "s", "ended": "e", "ok": 1, "last_failed": None,
            "stats": {"mode": "light", "reason": "user_active", "deferred_user": 0, "steps_ok": 4}}},
              "redactions": {}, "pages": {}, "vectors": {}, "server": {}, "gpu": None, "log": None,
              "unconfigured_purchase_files": None, "readers": {}}
        text = cmd_status.render_status(st)
        self.assertIn("mode light", text)
        self.assertIn("reason user_active", text)

    def test_the_default_profile_schedules_by_idle(self):
        s = SC.schedule_settings(config.effective(config.Profile(config.defaults()), env={"HOME": "/nonexistent"}))
        self.assertEqual((s["policy"], s["idle_min_s"], s["heavy_needs_ac"], s["light_on_battery"], s["thermal_max"],
                          s["pressure_max"], s["quiet_hours"]), ("idle", 300, True, False, "nominal", "normal", None))
        self.assertIn(s["policy"], SC.POLICIES)


if __name__ == "__main__":
    unittest.main()
