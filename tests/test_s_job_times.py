"""test_s_job_times.py: what the job does at which time, and what ends its steps (schedule.big, schedule.new, the
night hours, a pause, build-now, `hayfind run now`), with test_s_job_schedule's made-up deploy: job_steps.sh runs whole,
its readings are HAYFIND_FAKE_* values, and its priority and wake tools are recording stand-ins.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import time
import unittest

from _harness import require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_s_job_times")

import test_s_job_schedule as J     # noqa: E402

NIGHT = {"big": "night", "new": "now", "night": "23:00-06:00"}
COLLECT = ["collect", "--incremental"]
CAFFEINATE = """#!/bin/bash
# like the real one with -w: it lives as long as the process it was given
echo "$$ $*" >> "%s"
while kill -0 "$3" 2>/dev/null; do /bin/sleep 0.05; done
"""


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def below(pid):
    """The processes `pid` started, and those they started (pgrep runs inside a sandbox)."""
    r = subprocess.run(["/usr/bin/pgrep", "-P", str(pid)], stdout=subprocess.PIPE, text=True, timeout=20)
    kids = [int(x) for x in r.stdout.split()]
    return kids + [y for x in kids for y in below(x)]


class TestTimes(unittest.TestCase):
    def setUp(self):
        self.d = J.Deploy()
        self.addCleanup(self.d.close)
        self.d.space("fake-emb")

    tick = J.Base.tick

    def embeds(self):
        return [l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()]

    def test_a_mac_that_embeds_only_at_night_collects_by_day(self):
        self.d.profile(schedule=dict(NIGHT, new="night"))
        for hm, idle in (("12:00", "3600"), ("12:15", "0"), ("06:00", "3600")):
            self.d.reset()
            self.d.idle.write_text(idle)
            _, run = self.tick(HAYFIND_FAKE_NOW=hm)
            self.assertEqual((run["ok"], run["stats"]["mode"], run["stats"]["embed_exit"]), (1, "light", None), hm)
            self.assertIn(COLLECT, self.d.calls())
            self.assertEqual(self.embeds(), [])
        self.d.reset()
        _, run = self.tick(HAYFIND_FAKE_NOW="23:30")            # the user is busy: the night is theirs too
        self.assertEqual((run["stats"]["mode"], run["stats"]["reason"]), ("heavy", "night"))
        self.assertEqual(self.embeds()[0], J.HEAVY_EMBED)

    def test_the_budget_is_what_is_left_of_the_night(self):
        self.d.profile(schedule=NIGHT)
        self.tick(HAYFIND_FAKE_NOW="05:48")
        self.assertEqual(self.embeds()[0], "embed run --model main --incremental --wait-gpu 12 --max-minutes 12")

        self.d.reset()
        self.d.profile(schedule={"big": "idle", "new": "night", "night": "23:00-06:00"})
        _, run = self.tick(HAYFIND_FAKE_NOW="05:48")             # heavy because the Mac is idle, but new text
        self.assertEqual((run["stats"]["mode"], self.embeds()[0]),
                         ("heavy", "embed run --model main --incremental --wait-gpu 12 --max-minutes 12"))

    def test_never_and_off(self):
        self.d.profile(schedule=dict(NIGHT, big="never"))
        _, run = self.tick(HAYFIND_FAKE_NOW="02:00")
        self.assertEqual((run["stats"]["mode"], self.embeds()), ("light", [J.LIGHT_EMBED]))
        self.d.reset()
        self.d.profile(schedule={"policy": "off"})
        _, run = self.tick(HAYFIND_FAKE_NOW="02:00")
        self.assertEqual((run["stats"]["mode"], run["stats"]["reason"]), ("defer", "policy_off"))
        self.assertNotIn(COLLECT, self.d.calls())

    def test_low_power_mode_defers_everything(self):
        _, run = self.tick(HAYFIND_FAKE_LOW_POWER="1")
        self.assertEqual((run["stats"]["mode"], run["stats"]["reason"]), ("defer", "low_power"))
        self.assertNotIn(COLLECT, self.d.calls())

    def step_ends(self, reading, name, value, code, cause, mode=None, **env):
        """A step that holds the GPU lock runs; the reading changes; the job ends it and says so, and never as a
        failure."""
        p = subprocess.Popen(self.d.argv(), env=self.d.env(**dict({name: str(reading), "_STUB_HOLD": str(self.d.holder)},
                                                                  **env)),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for _ in range(1500):
                if (self.d.state / "held").exists():
                    break
                time.sleep(0.02)
            self.assertTrue((self.d.state / "held").exists(), self.d.log())
            reading.write_text(value)
            p.communicate(timeout=60)
        finally:
            if p.poll() is None:
                p.kill()
                p.communicate()
        (self.d.state / "held").unlink()
        run = self.d.runs()[-1]
        self.assertEqual((run["ok"], run["stats"]["embed_exit"], run["stats"]["stopped"], run["stats"]["steps_failed"]),
                         (1, code, cause, 0), self.d.log())
        self.assertIn(mode, (None, run["stats"]["mode"]))
        self.assertEqual(self.d.derived_calls(), ["check"])     # nothing heavy after it
        self.d.reset()

    def test_what_ends_a_running_step(self):
        self.d.profile(schedule=NIGHT)
        r = self.d.root / "reading"
        for name, before, value, code, cause in (
                ("HAYFIND_FAKE_THERMAL", "nominal", "serious", 78, "thermal"),
                ("HAYFIND_FAKE_PRESSURE", "normal", "critical", 78, "pressure"),
                ("HAYFIND_FAKE_BATTERY", "0", "1", 76, "battery"),
                ("HAYFIND_FAKE_NOW", "05:30", "06:01", 78, "night_over")):
            with self.subTest(cause):
                r.write_text(before)
                self.d.idle.write_text("3")
                self.step_ends(r, name, value, code, cause, **({} if name.endswith("NOW") else
                                                               {"HAYFIND_FAKE_NOW": "02:00"}))

    def test_a_light_embed_ends_too(self):
        r = self.d.root / "reading"
        r.write_text("nominal")
        self.d.idle.write_text("3")
        self.step_ends(r, "HAYFIND_FAKE_THERMAL", "serious", 78, "thermal")

    def test_the_main_embed_ends_with_the_night_that_let_it_start(self):
        """Its text belongs to the night on a tick that isn't there because of the night: new text while big jobs may run
        now (the Mac is idle), and a first index in light steps (somebody uses the Mac) that big jobs keep for the night."""
        r = self.d.root / "reading"
        cov = self.d.state / "vec" / "fake-emb-0123abcd" / "coverage.json"
        for schedule, idle, completed, free, mode in (
                ({"big": "idle", "new": "night", "night": "23:00-06:00"}, "3600", "x", "64", "heavy"),
                (NIGHT, "3", None, "1", "light")):
            with self.subTest(mode):
                self.d.profile(schedule=schedule)
                cov.write_text(json.dumps({"covered": 3, "missing": 7, "completed": completed}))
                (self.d.state / "vec" / "main.json").write_text(json.dumps({"key": "fake-emb", "lock8": "0123abcd"}))
                r.write_text("05:30")
                self.d.idle.write_text(idle)
                self.step_ends(r, "HAYFIND_FAKE_NOW", "06:01", 78, "night_over", HAYFIND_FAKE_FREE_GIB=free, mode=mode)

    def test_the_first_index_that_collect_begins_isnt_new_text(self):
        """The tick was decided on an empty index; what collect has read by the time main is embedded is the first
        index, a big job, and those run while the Mac is idle: the night hours of new text don't end it."""
        self.d.profile(schedule={"big": "idle", "new": "night", "night": "23:00-06:00"})
        cov = self.d.state / "vec" / "fake-emb-0123abcd" / "coverage.json"
        cov.write_text(json.dumps({"covered": 0, "missing": 0, "completed": None}))
        first = json.dumps({"covered": 0, "missing": 9, "completed": None})
        _, run = self.tick(HAYFIND_FAKE_NOW="12:00", _STUB_MAIN_S="2", _STUB_ON_COLLECT=json.dumps({str(cov): first}))
        self.assertEqual((run["stats"]["mode"], self.embeds()[0]), ("heavy", J.HEAVY_EMBED))
        self.assertEqual((run["stats"]["embed_exit"], run["stats"]["stopped"]), (0, ""), self.d.log())

    def test_what_a_killed_run_left_is_cleared(self):
        run_dir = self.d.state / "run"
        run_dir.mkdir(mode=0o700, exist_ok=True)
        old, kept = ("scheduler-4711.err", "stop.4711"), ("stop-list", "scheduler.err")
        for name in old + kept:
            (run_dir / name).write_text("{}")
        self.tick(HAYFIND_FAKE_BATTERY="1")                       # a run that defers clears them too
        self.assertEqual([n for n in old + kept if (run_dir / n).exists()], list(kept))

    def test_a_pause_during_collect_is_the_end_of_the_run(self):
        run_dir = self.d.state / "run"
        run_dir.mkdir(mode=0o700, exist_ok=True)
        pause = json.dumps({"at": time.time() - 1, "until": time.time() + 3600, "length": 3600})
        _, run = self.tick(_STUB_ON_COLLECT=json.dumps({str(run_dir / "pause"): pause}))
        self.assertEqual((run["ok"], run["stats"]["stopped"], self.embeds()), (1, "paused", []))
        self.assertFalse([c for c in self.d.calls() if c[0] == "pages"])

    def test_a_build_now_runs_beside_the_user_and_nothing_but_the_build(self):
        self.d.profile(schedule=NIGHT)
        d = self.d.state / "vec" / "fake-emb-0123abcd" / "coverage.json"
        d.write_text(json.dumps({"covered": 3, "missing": 7, "completed": None}))
        run_dir = self.d.state / "run"
        run_dir.mkdir(mode=0o700, exist_ok=True)
        (run_dir / "build-now").write_text("{}")
        self.d.idle.write_text("0")
        for _ in range(2):                                       # as many ticks as it takes
            self.d.reset()
            _, run = self.tick(HAYFIND_FAKE_NOW="12:00")
            self.assertEqual((run["stats"]["mode"], run["stats"]["reason"]), ("heavy", "build_now"))
            self.assertEqual((self.embeds(), self.d.derived_calls()), ([J.HEAVY_EMBED], ["check"]))
        self.d.reset()
        _, run = self.tick(HAYFIND_FAKE_NOW="12:00", HAYFIND_FAKE_BATTERY="1")
        self.assertEqual((run["stats"]["reason"], (run_dir / "build-now").exists()), ("battery", True))
        d.write_text(json.dumps({"covered": 10, "missing": 0, "completed": "x"}))
        self.d.reset()
        _, run = self.tick(HAYFIND_FAKE_NOW="12:00")
        self.assertEqual((run["stats"]["reason"], (run_dir / "build-now").exists()), ("night_hours", False))

    def test_run_now_embeds_on_battery_and_stops_with_the_command(self):
        self.d.profile(schedule={"policy": "off"})
        self.d.idle.write_text("0")
        me = str(os.getpid())
        _, run = self.tick(_HAYFIND_RUN_NOW=me, HAYFIND_FAKE_BATTERY="1")
        self.assertEqual((run["stats"]["mode"], run["stats"]["reason"]), ("heavy", "run_now"))
        self.assertEqual((self.embeds(), self.d.derived_calls()), ([J.HEAVY_EMBED + " --on-battery"], ["check"]))
        self.d.reset()
        gone = subprocess.Popen(["/usr/bin/true"])
        gone.wait()
        _, run = self.tick(_HAYFIND_RUN_NOW=str(gone.pid))
        self.assertEqual((run["stats"]["mode"], run["stats"]["reason"], self.embeds()), ("defer", "stopped", []))

    def test_the_mac_stays_awake_while_a_tick_works_and_no_longer(self):
        calls = self.d.root / "caffeinate.txt"
        tool = self.d.root / "caffeinate"
        J.write_exec(tool, CAFFEINATE % calls)
        self.tick(_HAYFIND_CAFFEINATE=str(tool), HAYFIND_FAKE_BATTERY="1")
        self.assertFalse(calls.exists())                          # a deferred tick keeps nobody awake
        self.tick(_HAYFIND_CAFFEINATE=str(tool))
        pid, *args = calls.read_text().split()
        self.assertEqual(args[:2], ["-i", "-w"])
        self.assertFalse(alive(int(pid)))
        calls.unlink()                                            # and when the job dies without a word
        p = subprocess.Popen(self.d.argv(), env=self.d.env(_HAYFIND_CAFFEINATE=str(tool), _STUB_HOLD=str(self.d.holder)))
        try:
            for _ in range(1500):
                if (self.d.state / "held").exists():
                    break
                time.sleep(0.02)
            pid = int(calls.read_text().split()[0])
            self.assertTrue(alive(pid))
            self.assertEqual(calls.read_text().split()[3], str(p.pid))
            left = below(p.pid)
            self.assertIn(pid, left)
            self.assertIn(json.loads((self.d.gpu / "gpu.owner.json").read_text())["pid"], left)
        finally:
            p.send_signal(signal.SIGKILL)
            p.wait()
            (self.d.state / "held.stop").write_text("")          # the orphaned step ends by itself
        for _ in range(200):
            if not any(map(alive, left)):                        # what it started too: nothing outlives the test
                break
            time.sleep(0.05)
        self.assertEqual([x for x in left if alive(x)], [])


if __name__ == "__main__":
    unittest.main()
