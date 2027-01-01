"""_schedule_checks.py: when hayfind works (schedule.big, schedule.new, the night hours, a pause, build-now and `run
now`), checked by test_s_schedule on /usr/bin/python3 and by test_v_schedule on the venv's Python.

The decision against 0.1.6's own (_decide_016.py) for every old policy and state; the night hours over midnight, over
the night the clocks change and over a sleep; what ends a step that runs; and the files in run/. Readings are given or
come from the HAYFIND_FAKE_* values, never from the Mac.
"""
from __future__ import annotations

import itertools
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import _decide_016 as OLD
from _harness import SRC
from _scheduler_checks import SchedulerChecks, healthy
from hayfind import config
from hayfind import scheduler as SC

PARIS = ZoneInfo("Europe/Paris")
KEY = config.defaults()["models"]["embedder"]


def settings(**schedule):
    """What the scheduler reads of a profile whose schedule object holds `schedule`."""
    data = {"contract": "profile", "contract_version": 1}
    if schedule:
        data["schedule"] = schedule
    env = {"HOME": "/nonexistent-home"}
    prof = config.loads(json.dumps(data).encode(), env=env)
    return SC.schedule_settings(config.effective(prof, env=env), prof)


def at(text, zone=PARIS, fold=0):
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=zone, fold=fold)


class ScheduleChecks(object):
    """Mixed into a unittest.TestCase by the two test files."""

    setUp, tearDown = SchedulerChecks.setUp, SchedulerChecks.tearDown
    env, fakes, profile, eff, tick = (SchedulerChecks.env, SchedulerChecks.fakes, SchedulerChecks.profile,
                                      SchedulerChecks.eff, SchedulerChecks.tick)
    index, holder, wait_for, space = (SchedulerChecks.index, SchedulerChecks.holder, SchedulerChecks.wait_for,
                                      SchedulerChecks.space)

    # ------------------------------------------------------------------ the old settings

    def test_an_untouched_profile_decides_as_016_did(self):
        """Every old policy, every pair of old settings, every state a tick can find, manual or not, during a heavy
        run or not: state, code, reason and whether the GPU may be used are 0.1.6's."""
        said = set()
        schedules = [dict(zip(("policy", "light_on_battery", "heavy_needs_ac", "quiet_hours", "idle_min_s"), v))
                     for v in itertools.product((None, "idle", "light", "off"), (False, True), (False, True),
                                                (None, "22:00-07:00"), (300, 0))]
        schedules += [{"policy": p, "thermal_max": "fair", "pressure_max": "warn"} for p in ("idle", "light", "off")]
        states = [dict(zip(("on_battery", "idle_s", "thermal", "pressure", "free_gib", "floor_gib", "search",
                            "local_hm"), v))
                  for v in itertools.product((False, True, None), (3600.0, 5.0, None),
                                             ("nominal", "fair", "critical", "unknown"),
                                             ("normal", "warn", "unknown"), (40.0, 2.0, None), (8.0, None),
                                             (False, True), ("12:00", "23:30"))]
        for sch in schedules:
            sch = {k: v for k, v in sch.items() if v is not None}
            new = settings(**sch)
            old = {k: new[k] for k in config.defaults()["schedule"]}
            for snap in states:
                for manual, during in ((False, False), (False, True), (True, False), (True, True)):
                    want = OLD.decide(old, snap, manual=manual, during_heavy=during)
                    got = SC.decide(new, dict(snap, low_power=False, night_left=0, paused=False), manual=manual,
                                    during_heavy=during)
                    if {k: got[k] for k in want} != want:
                        self.fail("%r %r manual=%r during=%r: %r, 0.1.6 said %r" % (sch, snap, manual, during, got, want))
                    self.assertEqual(got["embed_main"], want["gpu"])
                    said.add((want["state"], want["reason"]))
        self.assertGreater(len(said), 20, said)                 # the table really holds different answers

    def test_what_the_old_values_mean(self):
        self.assertEqual([SC.when(settings(**s)) for s in ({}, {"policy": "idle"}, {"policy": "light"},
                                                           {"policy": "off"})],
                         [("idle", "now"), ("idle", "now"), ("never", "now"), ("off", "off")])
        self.assertEqual(SC.when(settings(big="never")), ("never", "now"))
        s = settings(policy="idle", big="never", new="now")     # changed in 0.1.6 after going back: the old key counts
        self.assertEqual((SC.when(s), s["why"]), (("idle", "now"), "changed back"))

    # ------------------------------------------------------------------ the new ones

    def said(self, sch, snap=None, **kw):
        d = SC.decide(sch, dict(healthy(night_left=0, paused=False), **(snap or {})), **kw)
        return d["state"], d["reason"], d["gpu"]

    def sched(self, big, new, **over):
        s = settings()
        s.update({"big": big, "new": new, "why": "new"}, **over)
        return s

    def test_big_jobs_and_new_text_each_have_their_own_time(self):
        night, busy = {"night_left": 60}, {"idle_s": 3}
        for big, new, snap, want in (
                ("night", "now", {}, ("light", "night_hours", True)),
                ("night", "now", night, ("heavy", "night", True)),
                ("night", "night", {}, ("light", "night_hours", False)),
                ("night", "night", dict(night, **busy), ("heavy", "night", True)),      # the user doesn't stop it
                ("never", "now", night, ("light", "policy_light", True)),
                ("never", "night", {}, ("light", "policy_light", False)),
                ("never", "night", night, ("light", "policy_light", True)),
                ("never", "idle", {}, ("light", "policy_light", True)),
                ("never", "idle", busy, ("light", "policy_light", False)),
                ("idle", "night", {}, ("heavy", "idle", True)),
                ("idle", "night", busy, ("light", "user_active", False)),
                ("idle", "idle", busy, ("light", "user_active", False)),
                ("off", "off", night, ("defer", "policy_off", False))):
            with self.subTest(big=big, new=new, snap=snap):
                self.assertEqual(self.said(self.sched(big, new), snap), want)
        d = SC.decide(self.sched("idle", "night"), healthy(night_left=0))
        self.assertFalse(d["embed_main"])                       # heavy work may run, new text still waits
        self.assertTrue(SC.decide(self.sched("idle", "night"), healthy(night_left=0, building=True))["embed_main"])

    def test_no_first_build_in_small_pieces_by_day(self):
        for big, why, gpu in (("night", "new", False), ("never", "new", False), ("idle", "new", True),
                              ("never", "old", True)):
            s = self.sched(big, "now", why=why)
            self.assertEqual(self.said(s, {"building": True, "idle_s": 3})[2], gpu, (big, why))

    LIMITS = (("paused", {"paused": True}, {}), ("battery", {"on_battery": True}, {}),
              ("low_power", {"low_power": True}, {}), ("quiet_hours", {}, {"quiet_hours": "00:00-23:59"}),
              ("thermal", {"thermal": "fair"}, {}), ("pressure", {"pressure": "warn"}, {}))

    def test_a_limit_holds_whatever_was_asked_for(self):
        for (reason, snap, over), big, new, build, left in itertools.product(
                self.LIMITS, ("idle", "night", "never"), ("now", "idle", "night"), (False, True), (0, 60)):
            s = self.sched(big, new, **over)
            snap = dict(snap, build_now=build, night_left=left, building=True)
            d = SC.decide(s, dict(healthy(), **snap))
            self.assertEqual((d["state"], d["reason"], d["gpu"], d["embed_main"]), ("defer", reason, False, False),
                             (big, new, build, left))
            for kind in ("heavy", "light"):
                self.assertEqual(SC.stop_cause(s, dict(healthy(), **snap), kind), reason)

    def test_off_and_only_off(self):
        s = self.sched("off", "off")
        self.assertTrue(SC.decide(s, healthy())["only_off"])
        for reason, snap, over in self.LIMITS:
            d = SC.decide(self.sched("off", "off", **over), healthy(**snap))
            self.assertEqual((d["state"], d["only_off"]), ("defer", False), reason)
        self.assertFalse(SC.decide(self.sched("idle", "now"), healthy(on_battery=True))["only_off"])
        self.assertEqual(SC.stop_cause(s, healthy(build_now=True), "heavy"), "policy_off")

    def test_build_now_runs_beside_the_user_and_ends_with_power_or_memory(self):
        s = self.sched("night", "night")
        busy = {"idle_s": 1, "build_now": True, "building": True}
        self.assertEqual(self.said(s, busy), ("heavy", "build_now", True))
        self.assertEqual(self.said(self.sched("never", "now"), busy), ("heavy", "build_now", True))
        self.assertEqual(self.said(s, dict(busy, free_gib=2.0))[:2], ("light", "memory"))
        self.assertEqual(self.said(dict(s, light_on_battery=True), dict(busy, on_battery=True))[0], "light")
        self.assertIsNone(SC.stop_cause(s, healthy(**busy), "heavy"))
        self.assertEqual(SC.stop_cause(dict(s, light_on_battery=True), healthy(**dict(busy, on_battery=True)), "heavy"),
                         "battery")

    def test_run_now_goes_on_battery_and_in_quiet_hours_but_not_past_a_pause_heat_or_memory(self):
        s = self.sched("off", "off", quiet_hours="00:00-23:59")
        snap = {"on_battery": True, "low_power": True, "idle_s": 1, "search": False}
        self.assertEqual(self.said(s, snap, run_now=True), ("heavy", "run_now", True))
        self.assertIsNone(SC.stop_cause(s, healthy(**snap), "heavy", run_now=True))
        for reason, more in (("paused", {"paused": True}), ("thermal", {"thermal": "fair"}),
                             ("pressure", {"pressure": "warn"})):
            snap2 = healthy(**dict(snap, **more))
            self.assertEqual(SC.decide(s, snap2, run_now=True)["reason"], reason)
            self.assertEqual(SC.decide(s, snap2, run_now=True)["state"], "defer")
            self.assertEqual(SC.stop_cause(s, snap2, "heavy", run_now=True), reason)
        self.assertEqual(self.said(s, dict(snap, free_gib=1.0), run_now=True)[:2], ("light", "memory"))
        self.assertEqual(SC.stop_cause(s, healthy(**dict(snap, asker=False)), "light", run_now=True), "stopped")

    def test_what_ends_a_running_step(self):
        heavy = [(("idle", "now"), {"idle_s": 5}, "user_returned"), (("idle", "now"), {"idle_s": 60}, None),
                 (("night", "now"), {"idle_s": 5, "night_left": 9}, None),
                 (("night", "now"), {"night_left": 0}, "night_over"), (("never", "now"), {}, "policy_light")]
        light = [(("night", "now"), {"idle_s": 5}, None), (("never", "night"), {"night_left": 0}, "night_over"),
                 (("never", "night"), {"night_left": 4, "idle_s": 5}, None),
                 (("never", "idle"), {"idle_s": 5}, "user_returned"), (("never", "idle"), {"idle_s": 60}, None)]
        for kind, table in (("heavy", heavy), ("light", light)):
            for (big, new), snap, want in table:
                self.assertEqual(SC.stop_cause(self.sched(big, new), dict(healthy(night_left=0), **snap), kind), want,
                                 (kind, big, new, snap))

    def test_new_text_that_waits_for_the_night_stops_with_it_on_a_big_jobs_tick_too(self):
        s, over = self.sched("idle", "night"), healthy(night_left=0)
        self.assertEqual(SC.stop_cause(s, over, "heavy", text="new"), "night_over")
        self.assertIsNone(SC.stop_cause(s, over, "heavy"))                       # a new model's build goes on
        self.assertIsNone(SC.stop_cause(s, over, "heavy", text="first"))         # so does the first index
        self.assertIsNone(SC.stop_cause(s, healthy(night_left=1), "heavy", text="new"))

    def test_new_text_that_waits_until_the_person_is_away_stops_when_they_return_at_night_too(self):
        s, back = self.sched("night", "idle"), healthy(night_left=9, idle_s=5)
        self.assertEqual(SC.stop_cause(s, back, "heavy", text="new"), "user_returned")
        self.assertIsNone(SC.stop_cause(s, back, "heavy"))                       # a big job keeps to the night alone
        self.assertIsNone(SC.stop_cause(s, back, "heavy", text="first"))
        self.assertIsNone(SC.stop_cause(s, healthy(night_left=9), "heavy", text="new"))

    def test_the_first_index_in_light_steps_stops_with_the_night(self):
        for new in ("now", "idle"):
            s = self.sched("night", new)
            self.assertEqual(SC.stop_cause(s, healthy(night_left=0), "light", text="first"), "night_over", new)
            self.assertIsNone(SC.stop_cause(s, healthy(night_left=0), "light", text="new"), new)
        for covered, missing, more, said in ((3, 6, {"completed": None}, "first"), (3, 6, {"completed": "x"}, "new"),
                                             (9, 0, {"completed": "x"}, "new")):
            self.coverage(covered, missing, **more)
            with mock.patch.object(SC.Probes, "selection", lambda *a: self.CHOSEN):      # the job hands it to watch
                self.assertEqual(self.tick(self.fakes())["main_text"], said, more)

    def test_a_running_big_job_stops_where_it_couldnt_start(self):
        s = self.sched("night", "now", light_on_battery=True, heavy_needs_ac=False, thermal_max="serious",
                       pressure_max="warn")
        self.assertEqual(SC.stop_cause(s, healthy(night_left=0, build_now=True, on_battery=True), "heavy"), "night_over")
        for asked in ({}, {"run_now": True}, {"manual": True}):
            self.assertEqual(SC.stop_cause(s, healthy(night_left=9, thermal="fair"), "heavy", **asked), "thermal", asked)
        self.assertEqual(SC.stop_cause(s, healthy(night_left=9, pressure="warn"), "heavy"), "pressure")
        self.assertIsNone(SC.stop_cause(s, healthy(night_left=9, thermal="fair", pressure="warn"), "light"))

    def test_a_broken_file_in_run_neither_hangs_the_job_nor_ends_it(self):
        eff, now = self.eff(self.fakes()), time.time()
        SC.pause(eff, now + 60)
        path = SC._run_file(eff, SC.PAUSE)
        for text in ('{"at": 1, "until": %s, "length": 1}' % ("9" * 400), "[" * 100000, "", "[1]",
                     '{"at": %r, "until": 9e9, "length": NaN}' % now, '{"at": NaN, "until": 9e9, "length": 9e9}'):
            with open(path, "w") as f:
                f.write(text)
            self.assertAlmostEqual(SC.pause_until(eff), os.lstat(path).st_mtime + 86400, 0, text[:20])
        for until in (now + 9e9, float("inf"), 1e300):                           # it ends when its length is over
            with open(path, "w") as f:
                json.dump({"at": now, "until": until, "length": 60}, f)
            self.assertAlmostEqual(SC.pause_until(eff), now + 60, 0)
        with open(path, "w") as f:
            json.dump({"at": now, "until": now + 9e9, "length": 9e9}, f)
        self.assertAlmostEqual(SC.pause_until(eff), now + SC.PAUSE_MAX_S, 0)
        os.unlink(path)
        os.mkfifo(path)
        self.assertIsNone(SC._read_json(path))
        held = os.open(path, os.O_RDWR)          # and one that somebody has open and wrote to
        try:
            os.write(held, b"[1]")
            self.assertIsNone(SC._read_json(path))
        finally:
            os.close(held)
        env, prof = self.fakes(HAYFIND_FAKE_IDLE=1), {}
        os.unlink(path)
        self.space(KEY, covered=3, missing=6)
        for old in ('{"covered": "x", "since": 1}', '{"covered": 3, "since": "x"}', "[" * 100000):
            with open(SC._run_file(eff, SC.WAITING), "w") as f:
                f.write(old)
            SC.note_waiting(eff, *(lambda r: (r["schedule"], r))(self.tick(env, prof)))
            self.assertEqual(SC._read_json(SC._run_file(eff, SC.WAITING))["covered"], 3)

    # ------------------------------------------------------------------ the night hours

    def test_night_hours_over_midnight(self):
        for now, left in (("2026-12-23 23:30", 390), ("2026-12-24 05:59", 1), ("2026-12-24 06:00", 0),
                          ("2026-12-23 22:59", 0), ("2026-12-23 23:00", 420), ("2026-12-23 12:00", 0)):
            self.assertEqual(SC.night_left("23:00-06:00", at(now)), left, now)
        start, end = SC.night_window("23:00-06:00", at("2026-12-24 05:59"))
        self.assertEqual((start.day, end.day), (23, 24))        # dated: the end is this morning's, not tomorrow's
        start, _ = SC.night_window("23:00-06:00", at("2026-12-24 06:00"))
        self.assertEqual((start.day, start.hour), (24, 23))
        self.assertEqual(SC.night_left("23:00-06:00", at("2026-12-24 05:59") + timedelta(seconds=30)), 0)

    def test_the_nights_the_clocks_change(self):
        spring, autumn = "2027-03-28", "2026-10-25"             # Paris: 02:00 -> 03:00, and 03:00 -> 02:00
        self.assertEqual(SC.night_left("01:00-06:00", at(spring + " 01:00")), 240)
        self.assertEqual(SC.night_left("01:00-06:00", at(autumn + " 01:00")), 360)
        self.assertEqual(SC.night_left("01:00-06:00", at(autumn + " 02:30", fold=0)), 270)
        self.assertEqual(SC.night_left("01:00-06:00", at(autumn + " 02:30", fold=1)), 210)
        self.assertEqual(SC.night_left("00:00-02:30", at(autumn + " 02:15", fold=1)), 0)     # it ended the first time
        self.assertGreater(SC.night_left("02:15-02:45", at("2027-03-27 02:20")), 0)
        start, end = SC.night_window("02:15-02:45", at(spring + " 00:10"))
        self.assertLess(start.timestamp(), end.timestamp())

    def test_no_step_outlasts_the_night_by_its_budget(self):
        prof = {"schedule": {"big": "night", "new": "night", "night": "23:00-06:00"}}
        self.space(KEY, covered=5, missing=3)
        for hm, embed, wait in (("23:30", 60, 20), ("05:15", 45, 20), ("05:59", 1, 1)):
            r = self.tick(self.fakes(HAYFIND_FAKE_NOW=hm, HAYFIND_FAKE_IDLE=1), prof)
            self.assertEqual((r["state"], r["reason"], r["embed_minutes"], r["wait_gpu"], r["rederive_minutes"]),
                             ("heavy", "night", embed, wait, wait), hm)
        r = self.tick(self.fakes(HAYFIND_FAKE_NOW="06:00"), prof)
        self.assertEqual((r["state"], r["reason"], r["gpu"], r["embed_main"]), ("light", "night_hours", 0, 0))

    def test_the_night_is_in_the_profiles_zone(self):
        env = self.env()
        eff = self.eff(env, timezone="Asia/Tokyo")
        now = SC.local_now(eff, SC.Probes(env), "Europe/Paris")
        self.assertEqual(now.utcoffset(), timedelta(hours=9))

    # ------------------------------------------------------------------ a running step

    def ask(self, env, prof, kind="heavy", asker=None, manual=False):
        eff = self.eff(env, **prof)
        return SC._still(eff, config.load(env=env), SC.Probes(env), env, kind, asker, manual)

    NIGHT = {"schedule": {"big": "night", "new": "now", "night": "23:00-06:00"}}

    def test_a_step_ends_when_its_night_does_whatever_the_clock_did(self):
        """The end is judged by the time there is at each look, so a step that slept past it, or whose clock was set
        on, ends at the next look; it holds no time it was given at its start."""
        clock = self.tmp / "now"
        clock.write_text("05:58")
        env = self.fakes(HAYFIND_FAKE_NOW=clock, HAYFIND_FAKE_IDLE=1)
        ask = self.ask(env, self.NIGHT)
        self.assertIsNone(ask()[0])
        clock.write_text("07:40")                              # slept, or the clock was changed
        self.assertEqual(ask()[0], "night_over")
        clock.write_text("05:30")                              # set back: the night is still on
        self.assertIsNone(ask()[0])

    def test_a_changed_profile_counts_at_the_next_look(self):
        env = self.fakes(HAYFIND_FAKE_NOW="02:00")
        ask = self.ask(env, self.NIGHT)
        self.assertIsNone(ask()[0])
        self.profile(schedule={"policy": "off"})
        self.assertEqual(ask()[0], "policy_off")
        (self.tmp / "profile.json").write_text("{ not json")
        self.assertEqual(ask()[0], "policy_off")               # what can't be read changes nothing
        self.profile(schedule={"big": "night", "new": "now", "night": "03:00-06:00"})
        self.assertEqual(ask()[0], "night_over")

    def test_the_mac_getting_hot_ends_a_running_step(self):
        """The whole watcher, against a real process that holds the GPU lock: it yields; the mark says why."""
        for name, kw, reason in (("HAYFIND_FAKE_THERMAL", "serious", "thermal"), ("HAYFIND_FAKE_PRESSURE", "warn", "pressure"),
                                 ("HAYFIND_FAKE_LOW_POWER", "1", "low_power"), ("HAYFIND_FAKE_BATTERY", "1", "battery")):
            with self.subTest(reason):
                reading = self.tmp / "reading"
                reading.write_text({"HAYFIND_FAKE_THERMAL": "nominal", "HAYFIND_FAKE_PRESSURE": "normal"}.get(name, "0"))
                env = self.fakes(HAYFIND_FAKE_NOW="02:00", HAYFIND_FAKE_IDLE=1, **{name: reading})
                self.profile(**self.NIGHT)
                env["HAYFIND_PROFILE"] = str(self.tmp / "profile.json")
                p, ready = self.holder()
                self.wait_for(ready)
                mark = self.tmp / ("mark-" + reason)
                w = subprocess.Popen([sys.executable, "-I", "-B", "-c", RUN, str(SRC), "watch", "--pid", str(p.pid),
                                      "--mark", str(mark), "--poll", "0.05"], env=env, stderr=subprocess.DEVNULL)
                self.procs.append(w)
                time.sleep(0.6)
                self.assertIsNone(p.poll())
                reading.write_text(kw)
                self.assertEqual(p.wait(timeout=20), 75)
                self.assertEqual(json.loads(mark.read_text())["reason"], reason)
                w.wait(timeout=20)

    def test_a_step_still_waiting_for_the_gpu_is_ended(self):
        ended = []
        def alive(pid):
            return not ended
        got = SC.watch(999999, str(self.tmp / "m"), None, str(self.gdir), 0, poll_s=0, sleep=lambda s: None,
                       alive=alive, ask=lambda: ("night_over", 1.0), end=ended.append)
        self.assertTrue(got)
        self.assertEqual(ended, [999999])
        self.assertFalse((self.gdir / "yield.request").exists())

    def test_a_step_that_yielded_may_finish_its_records(self):
        looks, ended, owners = [], [], [{"pid": 999999, "started_epoch": 1.0}]
        def ask():
            looks.append(1)
            return "thermal", 1.0
        with mock.patch.object(SC, "gpu_owner", lambda g: owners.pop() if owners else None):
            SC.watch(999999, str(self.tmp / "m"), None, str(self.gdir), 0, poll_s=0, sleep=lambda s: None,
                     alive=lambda pid: not ended, ask=ask, end=ended.append)
        self.assertEqual((len(looks), ended), (1 + SC.LEAVE_LOOKS + 1, [999999]))

    # ------------------------------------------------------------------ a pause

    def test_a_pause_ends_by_itself_and_survives_a_changed_clock(self):
        eff = self.eff(self.fakes())
        now = time.time()
        self.assertIsNone(SC.pause_until(eff))
        SC.pause(eff, now + 3600, now=now)
        self.assertEqual(SC.pause_until(eff, now + 10), now + 3600)
        self.assertIsNone(SC.pause_until(eff, now + 3600))
        self.assertAlmostEqual(SC.pause_until(eff, now - 86400), now - 86400 + 3600)     # set back a day: still an hour
        self.assertIsNone(SC.pause_until(eff, now - 86400 + 3601))
        SC.pause(eff, now + 3600, now=now)
        SC.pause(eff, None, now=now + 10)
        for t in (now + 10, now + 20, now - 86400, now + 1, now - 9 * 86400):    # ended for good, whatever the clock does
            self.assertIsNone(SC.pause_until(eff, t), t)
        SC.pause(eff, None, now=now)
        path = self.state / "run" / "pause"
        path.write_text("garbage")
        self.assertGreater(SC.pause_until(eff), now)            # unreadable: quiet for a day, not for ever
        self.assertIsNone(SC.pause_until(eff, now + 2 * 86400))
        self.assertEqual(self.tick(self.fakes())["reason"], "paused")

    # ------------------------------------------------------------------ what waits, and a build asked for

    CHOSEN = {"exact_only": False, "main": KEY, "main_from": "record", "next": None, "challenger": None}

    def coverage(self, covered, missing, **more):
        self.space(KEY, covered=covered, missing=missing)
        p = self.state / "vec" / (KEY + "-0123abcd") / "coverage.json"
        p.write_text(json.dumps(dict({"covered": covered, "missing": missing}, **more)))

    def test_a_build_now_lasts_until_the_build_is_done(self):
        prof = {"schedule": {"big": "night", "new": "now", "night": "01:00-06:00"}}
        env = self.fakes(HAYFIND_FAKE_IDLE=1, HAYFIND_FAKE_NOW="12:00")
        eff = self.eff(env, **prof)
        SC.start_build(eff)
        for covered, missing in ((0, 9), (3, 6), (7, 2)):
            self.coverage(covered, missing, completed=None)
            self.assertEqual((self.decide(env)["state"], SC.build_now(eff)), ("heavy", True), covered)
        self.coverage(9, 0, completed="2026-12-23T10:00:00+01:00")
        r = self.decide(env)
        self.assertEqual((r["state"], r["reason"]), ("light", "night_hours"))
        self.assertFalse(SC.build_now(eff))                     # gone with the build it was for
        SC.start_build(eff)
        SC.stop_build(eff)
        self.coverage(3, 6, completed=None)
        self.assertEqual(self.decide(env)["state"], "light")

    def files(self, left, docs, chats=0, kind="collect"):
        """The index after one more run that left `left` files to read."""
        db = sqlite3.connect(str(self.state / "index.db"))
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS documents(doc_id TEXT PRIMARY KEY, source TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, kind TEXT)")
            db.execute("INSERT OR REPLACE INTO meta VALUES ('file:left', ?)", (json.dumps(list(left)),))
            db.execute("DELETE FROM documents")
            db.executemany("INSERT INTO documents VALUES (?, ?)", [("d%d" % i, "file" if i < docs else "claude_transcripts")
                                                                    for i in range(docs + chats)])
            db.execute("INSERT INTO runs SELECT 'r' || COUNT(*), ? FROM runs", (kind,))
        db.close()

    def built(self):
        """A build asked for, with an index that's whole: (what a tick said, whether the build goes on)."""
        self.coverage(9, 0, completed="2026-12-23T10:00:00+01:00")
        env = self.fakes(HAYFIND_FAKE_IDLE=1, HAYFIND_FAKE_NOW="12:00")
        eff = self.eff(env, schedule={"big": "night", "new": "night", "night": "01:00-06:00"})
        SC.start_build(eff)
        return eff, lambda: (self.decide(env)["reason"], SC.build_now(eff))

    def test_a_build_now_goes_on_until_no_file_is_left_to_read(self):
        _eff, tick = self.built()
        for left, docs in (("abcdef", 3), ("cdef", 5), ("cdefgh", 7), ("h", 9)):
            self.files(left, docs)
            self.assertEqual(tick(), ("build_now", True), left)
        for docs in range(10, 11 + SC.LEFT_STILL):          # as many left each time, but others were read
            self.files("h", docs)
            self.assertEqual(tick(), ("build_now", True), docs)
        self.files("", 10)
        self.assertEqual(tick(), ("night_hours", False))

    def test_a_build_now_ends_when_the_files_left_stay_the_same(self):
        _eff, tick = self.built()
        self.files("ab", 3)
        self.assertEqual(tick(), ("build_now", True))
        for _ in range(5):                                  # ticks in which no run over every folder came to its end
            self.files("ab", 3, kind="collect-folder")
            self.assertEqual(tick(), ("build_now", True))
        for _ in range(SC.LEFT_STILL - 1):
            self.files("ba", 3)
            self.assertEqual(tick(), ("build_now", True))
        self.files("b", 3)                                  # one of them was read: the count begins again
        self.assertEqual(tick(), ("build_now", True))
        for n in range(SC.LEFT_STILL - 1):
            self.files("b", 3, chats=n)                     # new chats are no file that was read
            self.assertEqual(tick(), ("build_now", True))
        self.files("b", 3, chats=SC.LEFT_STILL)
        self.assertEqual(tick(), ("night_hours", False))

    def test_a_build_now_ends_a_week_after_it_was_asked_for(self):
        """Whatever happened in between: another file read in every run, no run at all, a file it can't write, one that
        holds nothing, a build that never gets done. It tries for one more hour then, and only once."""
        day, eff, now = 86400, self.built()[0], time.time()
        path = SC._run_file(eff, SC.BUILD_NOW)

        def ends(step=lambda n: None, write=True, start=None):
            """How many days it lasts, looked at every hour."""
            SC._keep(eff, SC.BUILD_NOW, {"at": now}) if start is None else start()
            for n in range(9 * 24):
                step(n)
                r = SC.build_goes_on(eff, now + n * 3600)
                if r is None:
                    return n / 24.0
                if write:
                    self.assertTrue(SC._renew_build(eff, r))

        def unreadable():
            with open(path, "w") as f:
                f.write("[")
            os.utime(path, (now, now))
        self.files("a", 3)
        self.assertEqual(ends(), 7 + 1 / 24.0)                      # no run
        self.assertEqual(ends(start=unreadable), 7 + 1 / 24.0)
        self.assertEqual(ends(lambda n: self.files("a", 3 + n)), 7 + 1 / 24.0)
        self.assertEqual(ends(lambda n: self.files("a", 3)), SC.LEFT_STILL / 24.0)
        with mock.patch.object(SC.sqlite3, "connect", side_effect=sqlite3.OperationalError("database is locked")):
            self.assertEqual(ends(), 7 + 1 / 24.0)
        SC._keep(eff, SC.BUILD_NOW, {"at": now})
        os.chmod(path, 0o400)
        self.assertEqual(ends(lambda n: self.files("a", 3), False, lambda: None), 7)
        os.chmod(path, 0)
        os.utime(path, (now, now))
        self.assertEqual(ends(lambda n: self.files("a", 3), False, lambda: None), 7)
        os.unlink(path)
        (self.state / "index.db").write_text("no index")
        SC._keep(eff, SC.BUILD_NOW, {"at": now})
        self.assertIsNone(SC.build_goes_on(eff, now + 1))
        self.coverage(3, 6, completed=None)                         # a first index that isn't done
        env = self.fakes(HAYFIND_FAKE_IDLE=1, HAYFIND_FAKE_NOW="12:00")
        self.eff(env, schedule={"big": "night", "new": "night", "night": "01:00-06:00"})
        for back, said in ((0, ("build_now", True)), (7 * day + 5, ("build_now", True)), (0, ("build_now", True))):
            if back:
                SC._keep(eff, SC.BUILD_NOW, {"at": time.time() - back})
            self.assertEqual((self.decide(env)["reason"], SC.build_now(eff)), said, back)
        SC._keep(eff, SC.BUILD_NOW, dict(SC._read_json(path), last=time.time() - 3601))
        self.assertEqual((self.decide(env)["reason"], os.path.exists(path)), ("night_hours", False))

    def test_a_build_now_outlasts_a_sleep_and_a_clock_set_back(self):
        """A Mac that slept for days, also for more than the week, tries before the build ends; and so it is when the
        clock was wrong while somebody asked for it."""
        eff, now, day = self.built()[0], time.time(), 86400
        self.files("ab", 3)
        for away in (2, 10):
            SC._keep(eff, SC.BUILD_NOW, {"at": now})
            self.assertTrue(SC._renew_build(eff, SC.build_goes_on(eff, now)))
            woke = now + away * day
            for minutes in (0, 15, 45):
                r = SC.build_goes_on(eff, woke + minutes * 60)
                self.assertTrue(r, (away, minutes))
                self.assertTrue(SC._renew_build(eff, r))
            self.assertEqual(SC.build_goes_on(eff, woke + 3600) is None, away == 10)
        for back in (2 * 3600, 400 * day):
            SC._keep(eff, SC.BUILD_NOW, {"at": now, "last": now})
            then = now - back
            self.assertTrue(SC.build_goes_on(eff, then), back)
            self.assertTrue(SC.build_goes_on(eff, then + 7 * day - 60), back)
            self.assertTrue(SC.build_goes_on(eff, then + 7 * day), back)
            self.assertIsNone(SC.build_goes_on(eff, then + 7 * day + 3600), back)

    def test_a_build_now_stopped_while_a_tick_looks_stays_stopped(self):
        eff, _tick = self.built()
        self.files("ab", 3)
        env = self.fakes()
        path = SC._run_file(eff, SC.BUILD_NOW)
        chosen = mock.patch.object(SC.Probes, "selection", lambda *a: self.CHOSEN)
        chosen.start()
        self.addCleanup(chosen.stop)
        for again in (False, True):                         # stopped, and stopped and asked for anew
            SC.start_build(eff)
            r = SC.tick(eff, SC.Probes(env), env)
            self.assertEqual(r["reading"]["left"]["n"], 2)
            SC.stop_build(eff)
            if again:
                SC._keep(eff, SC.BUILD_NOW, {"at": 5})
            SC.note_waiting(eff, r["schedule"], r)
            self.assertEqual(SC._read_json(path), {"at": 5} if again else None)
        SC.start_build(eff)
        r, was = SC.tick(eff, SC.Probes(env), env), os.stat(path).st_ino
        SC.note_waiting(eff, r["schedule"], r)              # still there: written, into the same file
        self.assertEqual((SC._read_json(path)["left"]["n"], os.stat(path).st_ino), (2, was))
        r["reading"] = {"at": r["reading"]["at"]}
        SC.note_waiting(eff, r["schedule"], r)
        self.assertEqual(SC._read_json(path), r["reading"])     # nothing of the longer one is left behind

    def test_more_files_left_than_are_noted(self):
        """The list is full, so its length says nothing: other files in it mean that some were read."""
        eff, _tick = self.built()
        from hayfind.readers import files
        self.assertEqual(SC.LEFT_MOST, files._Waits.MOST)
        with mock.patch.object(SC, "LEFT_MOST", 3):
            for left in ("abc", "bcd", "cde", "def", "efg", "fgh"):
                self.files(left, 3)
                SC._keep(eff, SC.BUILD_NOW, SC.build_goes_on(eff))
                self.assertEqual(SC._read_json(SC._run_file(eff, SC.BUILD_NOW))["left"]["still"], 0)

    def test_a_build_now_stays_when_the_models_couldnt_be_read_once(self):
        """Then the tick doesn't know whether a new model's index waits, so it can't know that the build is done."""
        new = "bge-m3"
        self.assertNotEqual(new, KEY)
        self.coverage(9, 0, completed="2026-12-23T10:00:00+01:00")
        env = self.fakes()
        eff = self.eff(env)
        SC.start_build(eff)
        for chosen, what, stays in ((dict(self.CHOSEN, next=new), "next", True), (None, None, True),
                                    (dict(self.CHOSEN, next=new), "next", True), (self.CHOSEN, None, False)):
            with mock.patch.object(SC.Probes, "selection", lambda *a: chosen):
                r = SC.tick(eff, SC.Probes(env), env)
            SC.note_waiting(eff, r["schedule"], r)
            self.assertEqual((r["waiting"]["what"], SC.build_now(eff)), (what, stays), chosen)

    def decide(self, env):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", RUN, str(SRC), "decide"], env=env, capture_output=True,
                           text=True)
        self.assertIn(r.returncode, (0, 75, 76), r.stderr)
        return dict(l.split("=", 1) for l in r.stdout.splitlines())

    def test_the_wait_is_counted_from_the_last_progress(self):
        env = self.fakes(HAYFIND_FAKE_IDLE=1, HAYFIND_FAKE_NOW="12:00")
        path = self.state / "run" / SC.WAITING
        self.profile(schedule={"big": "night", "new": "now", "night": "01:00-06:00"})
        env["HAYFIND_PROFILE"] = str(self.tmp / "profile.json")

        def noted(back=0):
            self.decide(env)
            w = json.loads(path.read_text())
            if back:
                path.write_text(json.dumps(dict(w, since=w["since"] - back)))
            return w
        self.coverage(3, 6, completed=None)
        first = noted(back=5000)
        self.assertEqual((first["what"], first["covered"]), ("first", 3))
        self.assertAlmostEqual(noted()["since"], first["since"] - 5000, delta=1)
        SC.pause(config.effective(config.load(env=env), env=env), time.time() + 60)
        self.assertGreater(noted()["since"], first["since"] - 1)                # a pause isn't a wait
        SC.pause(config.effective(config.load(env=env), env=env), None)
        noted(back=5000)
        self.coverage(4, 5, completed=None)
        self.assertGreater(noted(back=5000)["since"], first["since"] - 1)      # it moved on
        self.profile(schedule={"big": "idle", "new": "now", "night": "01:00-06:00"})
        self.assertGreater(noted()["since"], first["since"] - 1)                # another schedule
        self.coverage(9, 0, completed="x")
        self.decide(env)
        self.assertFalse(path.exists())

    def chunks(self, *docs):
        """An index whose documents hold that many chunks each, written after the ones that are there."""
        path = str(self.state / "index.db")
        db = sqlite3.connect(path)
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS chunks(chunk_id INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT)")
            for doc, n in docs:
                db.execute("DELETE FROM chunks WHERE doc_id=?", (doc,))
                db.executemany("INSERT INTO chunks(doc_id) VALUES (?)", [(doc,)] * n)
            gen = int((db.execute("SELECT value FROM meta WHERE key='index_gen'").fetchone() or ("0",))[0]) + 1
            db.execute("INSERT OR REPLACE INTO meta VALUES ('index_gen', ?)", (str(gen),))
        db.close()

    def test_an_edited_file_waits_though_the_index_has_as_many_chunks_as_before(self):
        env = self.fakes()
        eff = self.eff(env)
        self.chunks(("a", 3), ("b", 2))
        self.coverage(5, 0, index_gen="1", last_chunk=5, missing_docs=0, completed="2026-12-01T01:00:00+00:00")
        self.assertIsNone(self.tick(env)["waiting"]["what"])
        self.chunks(("b", 2))
        w = SC.tick(eff, SC.Probes(env), env)["waiting"]
        self.assertEqual((w["what"], w["missing"], w["docs"]), ("new", 2, 1))
        self.chunks(("c", 1))
        w = SC.tick(eff, SC.Probes(env), env)["waiting"]
        self.assertEqual((w["what"], w["missing"], w["docs"]), ("new", 3, 2))
        self.chunks(("file:x.zip", 1), ("file:x.zip//a.md", 2), ("file:x.zip//in.zip//a.md", 2))
        w = SC.tick(eff, SC.Probes(env), env)["waiting"]
        self.assertEqual((w["what"], w["missing"], w["docs"]), ("new", 8, 3))        # an archive with all in it is one

    def test_the_coverage_of_016_still_says_how_much_is_missing(self):
        env = self.fakes()
        self.chunks(("a", 3), ("b", 2))
        self.coverage(3, 0, index_gen="0")
        w = self.tick(env)["waiting"]
        self.assertEqual((w["what"], w["missing"], w["docs"]), ("new", 2, None))

    def test_low_power_mode_from_recorded_output(self):
        for text, want in ((PMSET_G % 1, True), (PMSET_G % 0, False), (PMSET_G % 2, False),
                           (" lowpowermode         1\n", True), (" lowpowermode         0\n", False),
                           (" sleep                1\n", None), (None, None),
                           (" powermode            0\n lowpowermode         1\n", True),       # either says so
                           (" lowpowermode         0\n powermode            1\n", True)):
            self.assertIs(SC.parse_low_power(text), want)


RUN = "import sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind import scheduler\nsys.exit(scheduler.main(sys.argv[2:]))"
PMSET_G = """System-wide power settings:
Currently in use:
 standby              1
 Sleep On Power Button 1
 powermode            %d
 womp                 1
 displaysleep         10
 sleep                0 (sleep prevented by powerd, caffeinate)
"""
