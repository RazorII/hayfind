"""test_s_job_goes_on.py: the scheduled job goes on past a collect that skipped the sources it couldn't read, and
the collects it starts carry the job's run id.

    scripts/run-tests.sh test_s_job_goes_on

The job runs in test_s_cli's World: a fake $HOME with stub Pythons, a stub CLI and a stub launchctl. stdlib only;
runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_job_goes_on")

from test_s_cli import PREFIX, World     # noqa: E402


class TestRunJob(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def test_collects_6_goes_on_to_pages_embed_and_the_later_steps(self):
        """collect exits 6 when its only failure is a source it skipped (denied, or missing where that fails the
        run) and it alerted itself: the job counts the step done and runs every later step of the tick; the run is
        ok and "index job failed" isn't sent."""
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=6)
        self.assertEqual(r.returncode, 0, r.stderr + self.w.job_log())
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["steps_failed"]), (1, 0))
        calls, v = self.w.calls(), self.w.venv_calls()
        self.assertIn(["pages", "fetch", "--new", "--max", "60", "--retry"], calls)
        self.assertIn(["collect", "--source", "page"], calls)
        self.assertIn(["gc"], calls)
        self.assertTrue(any(l.endswith("hayfind-run embed run --model main --incremental --wait-gpu 20 --max-minutes 60")
                            for l in v), v)
        log = self.w.job_log()
        self.assertIn("step collect: exit 6\n", log)
        self.assertIn("] collect: skipped the sources it couldn't read (alerted); the run goes on\n", log)
        self.assertLess(log.index("step collect: exit 6"), log.index("collect: skipped the sources"))
        self.assertNotIn("FAILED: collect", log)
        self.assertNotIn("collect failed: the run stops here", log)
        self.assertFalse(any(a["subject"] == PREFIX + "index job failed" for a in self.w.alerts()), self.w.alerts())

    def test_a_6_from_the_page_collect_is_a_failed_step(self):
        """Only step 2's collect maps 6: from `collect --source page` (or any other step) it is a failed step,
        and the run goes on to the embed and alerts."""
        r = self.w.run("run_job.sh", STUB_COLLECT_PAGE_RC=6)
        self.assertEqual(r.returncode, 1, r.stderr + self.w.job_log())
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["steps_failed"]), (0, 1))
        log = self.w.job_log()
        self.assertIn("FAILED: collect-pages exit 6", log)
        self.assertNotIn("collect: skipped the sources", log)
        self.assertTrue(any(l.endswith("hayfind-run embed run --model main --incremental --wait-gpu 20 --max-minutes 60")
                            for l in self.w.venv_calls()), self.w.venv_calls())
        self.assertTrue(any(a["subject"] == PREFIX + "index job failed" and "collect-pages(exit 6)" in a["body"]
                            for a in self.w.alerts()), self.w.alerts())

    def test_the_jobs_collect_names_the_jobs_run(self):
        """The job exports its run id as _HAYFIND_JOB_RUN once it has one, so the collect it starts carries the
        same id the job's runs row has."""
        r = self.w.run("run_job.sh")
        self.assertEqual(r.returncode, 0, r.stderr + self.w.job_log())
        rows = [json.loads(l) for l in (self.w.ls / "runs.jsonl").read_text().splitlines()]
        run_id = rows[-1][rows[-1].index("--run-id") + 1]
        self.assertRegex(run_id, r"^job-[0-9]{8}-[0-9]{6}$")
        calls = [json.loads(l) for l in (self.w.ls / "calls.jsonl").read_text().splitlines()]
        step2 = [c for c in calls if c["argv"][:2] == ["collect", "--incremental"]]
        self.assertEqual(len(step2), 1, calls)
        self.assertEqual(step2[0]["job_run"], run_id)

    def test_the_page_collect_carries_the_jobs_run_too(self):
        """The job exports its run id once, before any step, over whatever the caller's environment held, so
        step 2's collect and step 3's `collect --source page` both carry the id the job's runs row has."""
        r = self.w.run("run_job.sh", _HAYFIND_JOB_RUN="job-20000101-000000")
        self.assertEqual(r.returncode, 0, r.stderr + self.w.job_log())
        rows = [json.loads(l) for l in (self.w.ls / "runs.jsonl").read_text().splitlines()]
        run_id = rows[-1][rows[-1].index("--run-id") + 1]
        self.assertNotEqual(run_id, "job-20000101-000000")
        calls = [json.loads(l) for l in (self.w.ls / "calls.jsonl").read_text().splitlines()]
        page = [c for c in calls if c["argv"] == ["collect", "--source", "page"]]
        self.assertEqual(len(page), 1, calls)
        self.assertEqual({c["job_run"] for c in calls if c["argv"][:1] == ["collect"]}, {run_id})

    def test_collects_6_on_a_tick_with_no_scheduler_answer_goes_on(self):
        """With no usable answer from the scheduler the tick runs collect and pages only, and fails for the
        scheduler. A 6 from collect there still lets pages and the page collect run, and the alert names the
        scheduler, not collect."""
        (self.w.pkg / "scheduler.py").unlink()                           # a deploy from before the scheduler
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=6)
        log = self.w.job_log()
        self.assertEqual(r.returncode, 1, r.stderr + log)
        self.assertIn("step collect: exit 6\n", log)
        self.assertIn("] collect: skipped the sources it couldn't read (alerted); the run goes on\n", log)
        self.assertNotIn("collect failed: the run stops here", log)
        calls = self.w.calls()
        self.assertIn(["pages", "fetch", "--new", "--max", "60", "--retry"], calls)
        self.assertIn(["collect", "--source", "page"], calls)
        self.assertEqual(self.w.venv_calls(), [])
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["reason"], s["stats"]["steps_failed"]), (0, "scheduler_error", 1))
        failed = [a["body"] for a in self.w.alerts() if a["subject"] == PREFIX + "index job failed"]
        self.assertTrue(failed and "scheduler(exit" in failed[-1] and "collect(exit" not in failed[-1], failed)

    def test_collects_6_on_a_yield_tick_goes_on(self):
        """On a tick that yields the GPU to a search, a 6 from collect still lets the steps without the GPU run;
        the embed is deferred, and the run is ok."""
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=6, HAYFIND_FAKE_SEARCH="1")
        log = self.w.job_log()
        self.assertEqual(r.returncode, 0, r.stderr + log)
        self.assertIn("] collect: skipped the sources it couldn't read (alerted); the run goes on\n", log)
        self.assertIn(["collect", "--source", "page"], self.w.calls())
        self.assertEqual(self.w.venv_calls(), [])
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["mode"], s["stats"]["steps_failed"], s["stats"]["deferred_gpu"]),
                         (1, "yield", 0, 1))
        self.assertFalse(any(a["subject"] == PREFIX + "index job failed" for a in self.w.alerts()), self.w.alerts())

    def test_collects_6_on_a_verify_run_goes_on(self):
        """A `verify` manual run passes --verify-access to collect; a 6 from that collect goes on as a
        scheduled tick's does."""
        (self.w.ls / "run").mkdir(mode=0o700)
        (self.w.ls / "run" / "manual-run").write_text("verify\n")
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=6, HAYFIND_FAKE_NOW="20:00")
        log = self.w.job_log()
        self.assertEqual(r.returncode, 0, r.stderr + log)
        calls = self.w.calls()
        self.assertIn(["collect", "--incremental", "--verify-access"], calls)
        self.assertIn("] collect: skipped the sources it couldn't read (alerted); the run goes on\n", log)
        self.assertIn(["collect", "--source", "page"], calls)
        v = self.w.venv_calls()
        self.assertTrue(any("hayfind-run embed run --model main " in l for l in v), v)
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["steps_failed"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
