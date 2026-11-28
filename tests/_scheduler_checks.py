"""_scheduler_checks.py: the scheduler (hayfind/scheduler.py), checked by test_s_scheduler on /usr/bin/python3 and by
test_v_scheduler on the venv's Python.

How the tools' answers are read (from text in the shapes the Mac's own tools print), the decision table over
made-up readings (docs/contracts.md 4.4), the clock in the index's zone, the GPU lock read as gpu.py writes it, a
heavy step's watcher, and the command line. No real tool runs: the readings are given, or come from stand-ins and
the HAYFIND_FAKE_* values, and every check that holds the GPU lock does so in a temp folder of its own.
"""
from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import time
import types
from datetime import datetime
from pathlib import Path

from _harness import SRC, stub_module
from hayfind import config
from hayfind import scheduler as SC

try:
    from zoneinfo import ZoneInfo
except ImportError:                                      # pragma: no cover - 3.9 and later have it
    ZoneInfo = None

# What the tools print, in their own shapes (pmset's and sysctl's formats as their binaries spell them).
IOREG = textwrap.dedent('''\
    +-o Root  <class IORegistryEntry, id 0x100000100, retain 20>
      +-o IOResources  <class IOResources, id 0x100000101>
      | +-o IOHIDSystem  <class IOHIDSystem, id 0x100000420>
      | | {
      | |   "HIDIdleTime" = 61234567890123
      | |   "HIDParameters" = {"HIDIdleTime"=1,"HIDKeyRepeat"=83333333}
      | | }
      | +-o IOHIDSystem  <class IOHIDSystem, id 0x100000421>
      |     {
      |       "HIDIdleTime" = 2500000000
      |     }
    ''')
BATT_AC = "Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t100%; charged; 0:00 remaining present: true\n"
BATT_BATT = "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t80%; discharging; 5:00 remaining\n"
BATT_UPS = "Now drawing from 'UPS Power'\n"
THERM_NONE = ("Note: No thermal warning level has been recorded\nNote: No performance warning level has been recorded\n"
              "Note: No CPU power status has been recorded\n")


def therm(level=None, perf=None, speed=None, sched=None):
    out = ["Thermal Warning Level = %d" % level if level is not None else
           "Note: No thermal warning level has been recorded"]
    out.append("Performance Warning Level = %d" % perf if perf is not None else
               "Note: No performance warning level has been recorded")
    if speed is None and sched is None:
        out.append("Note: No CPU power status has been recorded")
    else:
        out += ["CPU_Scheduler_Limit \t= %d" % (100 if sched is None else sched), "CPU_Available_CPUs \t= 10",
                "CPU_Speed_Limit \t= %d" % (100 if speed is None else speed)]
    return "\n".join(out) + "\n"


def healthy(**over):
    """Readings under which a tick goes heavy with the default schedule."""
    s = {"on_battery": False, "idle_s": 3600.0, "thermal": "nominal", "pressure": "normal", "free_gib": 40.0,
         "floor_gib": 8.0, "floor_note": "x", "search": False, "local_hm": "12:00"}
    s.update(over)
    return s


def sched(**over):
    """The default schedule block (as config.effective gives it), with `over` in place."""
    eff = config.effective(config.Profile(config.defaults()), env={"HOME": "/nonexistent-home"})
    s = SC.schedule_settings(eff)
    s.update(over)
    return s


HOLDER = textwrap.dedent('''\
    import fcntl, json, os, sys, time
    gdir, ready, delay, role = sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4]
    time.sleep(delay)
    fd = os.open(os.path.join(gdir, "gpu.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    started = time.time()
    with open(os.path.join(gdir, "gpu.owner.json"), "w") as f:
        json.dump({"pid": os.getpid(), "role": role, "models": ["m"], "started": "x", "started_epoch": started}, f)
    open(ready, "w").close()
    t0 = time.time()
    while time.time() - t0 < 30:
        try:
            with open(os.path.join(gdir, "yield.request")) as f:
                req = json.load(f)
            if float(req.get("at", 0)) > started:
                os.unlink(os.path.join(gdir, "gpu.owner.json"))
                sys.exit(75)
        except (OSError, ValueError):
            pass
        if os.path.exists(ready + ".stop"):
            sys.exit(0)
        time.sleep(0.05)
    sys.exit(0)
''')


class SchedulerChecks(object):
    """Mixed into a unittest.TestCase by the two test files."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-sch-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.home = self.tmp / "home"
        self.state = self.tmp / "state"
        self.gdir = self.tmp / "gpu"
        for d in (self.home, self.state, self.gdir):
            d.mkdir(mode=0o700)
        self.procs = []
        # No tiers module unless a check gives one (stub_tiers): the same answers before and after it ships.
        cm = stub_module("hayfind.tiers", None)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()

    # ------------------------------------------------------------------ helpers

    def env(self, **kw):
        e = {"HOME": str(self.home), "HAYFIND_HOME": str(self.state), "PATH": "/usr/bin:/bin",
             "HAYFIND_FAKE_MODELS": "1", "HAYFIND_GPU_DIR": str(self.gdir)}
        e.update({k: str(v) for k, v in kw.items() if v is not None})
        return e

    def fakes(self, **kw):
        base = {"HAYFIND_FAKE_IDLE": 3600, "HAYFIND_FAKE_BATTERY": 0, "HAYFIND_FAKE_THERMAL": "nominal",
                "HAYFIND_FAKE_PRESSURE": "normal", "HAYFIND_FAKE_FREE_GIB": 40, "HAYFIND_FAKE_PEAK_GIB": 4,
                "HAYFIND_FAKE_SEARCH": 0}
        base.update(kw)
        return self.env(**base)

    def profile(self, **over):
        p = self.tmp / "profile.json"
        data = {"contract": "profile", "contract_version": 1}
        data.update(over)
        p.write_text(json.dumps(data))
        return str(p)

    def eff(self, env, **over):
        prof = self.profile(**over)
        env["HAYFIND_PROFILE"] = prof
        return config.effective(config.load(env=env), env=env)

    def tick(self, env, profile=None, **kw):
        eff = self.eff(env, **(profile or {}))
        return SC.tick(eff, SC.Probes(env), env, **kw)

    def index(self, zone):
        db = sqlite3.connect(str(self.state / "index.db"))
        db.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        if zone is not None:
            db.execute("INSERT INTO meta VALUES ('timezone', ?)", (zone,))
        db.commit()
        db.close()

    def holder(self, delay=0.0, role="embed"):
        """A process that takes the GPU lock in self.gdir (after `delay` s), labels itself `role`, and exits 75 once
        a yield request newer than its start appears (0 on its own after 30 s, or when <ready>.stop exists)."""
        script = self.tmp / "holder.py"
        script.write_text(HOLDER)
        ready = self.tmp / ("ready-%d" % len(self.procs))
        p = subprocess.Popen(["/usr/bin/python3", "-I", "-B", str(script), str(self.gdir), str(ready), str(delay), role])
        self.procs.append(p)
        return p, ready

    def wait_for(self, path, timeout=20):
        t0 = time.time()
        while not Path(path).exists():
            if time.time() - t0 > timeout:
                raise AssertionError("%s never appeared" % path)
            time.sleep(0.02)

    def stand_in(self, name, out, rc=0):
        p = self.tmp / name
        rec = self.tmp / (name + ".calls")
        p.write_text("#!/bin/bash\necho \"$*\" >> %s\nprintf '%%s' %s\nexit %d\n"
                     % (shlex_quote(str(rec)), shlex_quote(out), rc))
        p.chmod(0o755)
        return str(p), rec

    # ------------------------------------------------------------------ reading the tools

    def test_idle_is_the_smallest_hid_idle_time_in_seconds(self):
        self.assertAlmostEqual(SC.parse_idle(IOREG), 2.5)
        self.assertAlmostEqual(SC.parse_idle('    | |     "HIDIdleTime" = 61234567890123\n'), 61234.567890123)
        for text in (None, "", "no such class", '"HIDIdleTime" = -5', '"HIDParameters" = {"HIDIdleTime"=1}'):
            self.assertIsNone(SC.parse_idle(text), text)

    def test_power_is_the_first_lines_source(self):
        self.assertIs(SC.parse_battery(BATT_AC), False)
        self.assertIs(SC.parse_battery(BATT_BATT), True)
        self.assertIs(SC.parse_battery(BATT_UPS), False)
        self.assertIs(SC.parse_battery("Now drawing from 'AC Power'\n'Battery Power' in a later line\n"), False)
        for text in (None, "", "  \n"):
            self.assertIsNone(SC.parse_battery(text))

    def test_thermal_states(self):
        cases = [(THERM_NONE, "nominal"), (therm(), "nominal"), (therm(level=0, speed=100, sched=100), "nominal"),
                 (therm(level=5), "serious"), (therm(level=100), "serious"), (therm(level=42), "serious"),
                 (therm(level=10), "critical"), (therm(level=110), "critical"), (therm(level=120), "critical"),
                 (therm(level=255), "unknown"), (therm(perf=1), "fair"), (therm(perf=0), "nominal"),
                 (therm(speed=80), "fair"), (therm(sched=50), "fair"), (therm(level=0, perf=3), "fair"),
                 (therm(level=5, perf=3, speed=60), "serious"), (therm(level=10, speed=60), "critical"),
                 (None, "unknown"), ("", "unknown"), ("garbage\n", "unknown"),
                 ("Error:Failed to get thermal warning level with error code 0xe00002c2\n", "unknown")]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(SC.parse_thermal(text), want)

    def test_memory_pressure_levels(self):
        for text, want in (("1\n", "normal"), ("2", "warn"), ("4\n", "critical"), ("3", "unknown"), ("", "unknown"),
                           (None, "unknown"), ("normal", "unknown")):
            self.assertEqual(SC.parse_pressure(text), want, text)

    def test_quiet_hours(self):
        q = SC.in_quiet_hours
        for spec, hm, want in (("22:00-07:00", "23:30", True), ("22:00-07:00", "06:59", True),
                               ("22:00-07:00", "07:00", False), ("22:00-07:00", "21:59", False),
                               ("22:00-07:00", "22:00", True), ("09:00-17:00", "12:00", True),
                               ("09:00-17:00", "17:00", False), ("09:00-17:00", "08:59", False),
                               ("10:00-10:00", "10:00", False), (None, "12:00", False), ("", "12:00", False),
                               ("25:00-07:00", "23:00", False), ("22:00-07:00", "bad", False)):
            self.assertEqual(q(spec, hm), want, (spec, hm))

    def test_the_states_and_levels_are_the_profiles(self):
        self.assertEqual(SC.THERMAL, ("nominal", "fair", "serious", "critical"))
        self.assertEqual(SC.PRESSURE, ("normal", "warn", "critical"))
        self.assertEqual(sorted(sched()), sorted(config.defaults()["schedule"]))

    # ------------------------------------------------------------------ the decision table (contracts 4.4)

    TABLE = [
        # name, schedule, readings, manual, during_heavy, (state, code, reason)
        ("idle and on power: heavy", {}, {}, False, False, ("heavy", 0, "idle")),
        ("the user is busy: light only", {}, {"idle_s": 12}, False, False, ("light", 0, "user_active")),
        ("on battery: deferred, 76", {}, {"on_battery": True}, False, False, ("defer", 76, "battery")),
        ("on battery with light_on_battery: light", {"light_on_battery": True}, {"on_battery": True}, False, False,
         ("light", 0, "battery")),
        ("on battery, heavy allowed off power", {"light_on_battery": True, "heavy_needs_ac": False},
         {"on_battery": True}, False, False, ("heavy", 0, "idle")),
        ("a thermal warning: deferred", {}, {"thermal": "fair"}, False, False, ("defer", 0, "thermal")),
        ("serious under a serious limit: light, heavy needs nominal", {"thermal_max": "serious"},
         {"thermal": "serious"}, False, False, ("light", 0, "thermal_not_nominal")),
        ("fair under a fair limit: light", {"thermal_max": "fair"}, {"thermal": "fair"}, False, False,
         ("light", 0, "thermal_not_nominal")),
        ("critical under a critical limit: light", {"thermal_max": "critical"}, {"thermal": "critical"}, False,
         False, ("light", 0, "thermal_not_nominal")),
        ("mid-heavy, serious under a serious limit: stop", {"thermal_max": "serious"}, {"thermal": "serious"},
         False, True, ("light", 0, "thermal_not_nominal")),
        ("critical over a serious limit: deferred", {"thermal_max": "serious"}, {"thermal": "critical"}, False,
         False, ("defer", 0, "thermal")),
        ("pressure above normal: deferred", {}, {"pressure": "warn"}, False, False, ("defer", 0, "pressure")),
        ("pressure warn under a warn limit: light, heavy needs normal", {"pressure_max": "warn"},
         {"pressure": "warn"}, False, False, ("light", 0, "pressure_not_normal")),
        ("pressure critical under a critical limit: light", {"pressure_max": "critical"}, {"pressure": "critical"},
         False, False, ("light", 0, "pressure_not_normal")),
        ("mid-heavy, pressure warn under a warn limit: stop", {"pressure_max": "warn"}, {"pressure": "warn"},
         False, True, ("light", 0, "pressure_not_normal")),
        ("quiet hours over midnight: deferred", {"quiet_hours": "22:00-07:00"}, {"local_hm": "23:30"}, False, False,
         ("defer", 0, "quiet_hours")),
        ("outside quiet hours: heavy", {"quiet_hours": "22:00-07:00"}, {"local_hm": "12:00"}, False, False,
         ("heavy", 0, "idle")),
        ("a live search: yield, 75", {}, {"search": True}, False, False, ("yield", 75, "search")),
        ("a search while busy: yield", {}, {"search": True, "idle_s": 1}, False, False, ("yield", 75, "search")),
        ("battery wins over a search", {}, {"search": True, "on_battery": True}, False, False,
         ("defer", 76, "battery")),
        ("the user returns mid-heavy: 77", {}, {"idle_s": 4}, False, True, ("light", 77, "user_returned")),
        ("the charger is pulled mid-heavy: 76", {}, {"on_battery": True}, False, True, ("defer", 76, "battery")),
        ("mid-heavy on battery, light allowed: 76", {"light_on_battery": True}, {"on_battery": True}, False, True,
         ("light", 76, "battery")),
        ("mid-heavy, a search: 75", {}, {"search": True}, False, True, ("yield", 75, "search")),
        ("mid-heavy, all well: go on", {}, {}, False, True, ("heavy", 0, "idle")),
        ("mid-heavy, memory short: stop", {}, {"free_gib": 2.0}, False, True, ("light", 0, "memory")),
        ("no measured peak: light", {}, {"floor_gib": None}, False, False, ("light", 0, "floor_unknown")),
        ("free memory unknown: light", {}, {"free_gib": None}, False, False, ("light", 0, "memory_unknown")),
        ("under the floor: light", {}, {"free_gib": 7.9}, False, False, ("light", 0, "memory")),
        ("idle unknown: light", {}, {"idle_s": None}, False, False, ("light", 0, "idle_unknown")),
        ("heat unknown: light, never deferred", {}, {"thermal": "unknown"}, False, False,
         ("light", 0, "thermal_unknown")),
        ("pressure unknown: light, never deferred", {}, {"pressure": "unknown"}, False, False,
         ("light", 0, "pressure_unknown")),
        ("power unknown counts as on power", {}, {"on_battery": None}, False, False, ("heavy", 0, "idle")),
        ("no idle needed: heavy at once", {"idle_min_s": 0}, {"idle_s": None}, False, False, ("heavy", 0, "idle")),
        ("idle exactly the minimum: heavy", {}, {"idle_s": 300}, False, False, ("heavy", 0, "idle")),
        ("policy light: never heavy", {"policy": "light"}, {}, False, False, ("light", 0, "policy_light")),
        ("policy off: deferred", {"policy": "off"}, {}, False, False, ("defer", 0, "policy_off")),
        ("an unknown policy: deferred", {"policy": "sometimes"}, {}, False, False, ("defer", 0, "unknown_policy")),
        ("a manual run on battery: light", {}, {"on_battery": True}, True, False, ("light", 0, "manual")),
        ("a manual run in quiet hours: light", {"quiet_hours": "00:00-23:59"}, {}, True, False,
         ("light", 0, "manual")),
        ("a manual run when all is well: heavy", {}, {}, True, False, ("heavy", 0, "idle")),
        ("a manual run, a search: yield", {}, {"search": True}, True, False, ("yield", 75, "search")),
        ("a manual heavy run on battery stops", {}, {"on_battery": True}, True, True, ("defer", 76, "battery")),
        ("a manual run, too hot: light without the GPU", {}, {"thermal": "critical"}, True, False,
         ("light", 0, "manual_thermal")),
        ("a manual run, memory pressure: light without the GPU", {}, {"pressure": "critical"}, True, False,
         ("light", 0, "manual_pressure")),
        ("a manual run, policy off and too hot: the heat counts", {"policy": "off"}, {"thermal": "fair"}, True,
         False, ("light", 0, "manual_thermal")),
        ("a manual run on battery and under pressure: no GPU", {}, {"on_battery": True, "pressure": "warn"}, True,
         False, ("light", 0, "manual_pressure")),
    ]

    def test_the_decision_table(self):
        for name, sch, snap, manual, during, want in self.TABLE:
            with self.subTest(name):
                got = SC.decide(sched(**sch), healthy(**snap), manual=manual, during_heavy=during)
                self.assertEqual((got["state"], got["code"], got["reason"]), want)

    def test_heavy_only_when_every_heavy_condition_holds(self):
        """Over a grid of readings and schedules: whenever the answer is heavy, every heavy condition holds; the
        exit code is always one the contract names; a light answer never carries a defer reason."""
        vals = {"on_battery": (False, True, None), "idle_s": (None, 0.0, 299.0, 300.0, 9999.0),
                "thermal": ("nominal", "fair", "serious", "unknown"), "pressure": ("normal", "warn", "critical",
                                                                               "unknown"),
                "free_gib": (None, 5.0, 50.0), "floor_gib": (None, 8.0), "search": (False, True)}
        schedules = [sched(), sched(light_on_battery=True), sched(heavy_needs_ac=False, light_on_battery=True),
                     sched(thermal_max="fair", pressure_max="warn"), sched(policy="light"),
                     sched(thermal_max="critical", pressure_max="critical", heavy_needs_ac=False,
                           light_on_battery=True)]
        keys = sorted(vals)
        n_heavy = 0
        for s in schedules:
            for combo in itertools.product(*(vals[k] for k in keys)):
                snap = healthy(**dict(zip(keys, combo)))
                for during in (False, True):
                    got = SC.decide(s, snap, during_heavy=during)
                    self.assertIn(got["state"], SC.STATES)
                    self.assertIn(got["code"], (0, 75, 76, 77))
                    if got["state"] != "heavy":
                        continue
                    n_heavy += 1
                    self.assertNotEqual(s["policy"], "light")
                    self.assertFalse(snap["search"])
                    self.assertTrue(snap["on_battery"] is not True or not s["heavy_needs_ac"])
                    self.assertTrue(snap["idle_s"] is not None and snap["idle_s"] >= s["idle_min_s"])
                    self.assertEqual(snap["thermal"], "nominal")       # 4.4: whatever thermal_max allows
                    self.assertEqual(snap["pressure"], "normal")       # and whatever pressure_max allows
                    self.assertTrue(snap["floor_gib"] is not None and snap["free_gib"] is not None
                                    and snap["free_gib"] >= snap["floor_gib"])
                    self.assertEqual(got["code"], 0)
                    self.assertTrue(got["gpu"])
        self.assertGreater(n_heavy, 0)

    def test_budgets(self):
        self.assertEqual(SC.LIGHT["embed_minutes"], 10)              # 4.4: up to 10 minutes
        self.assertGreater(SC.HEAVY["embed_minutes"], SC.LIGHT["embed_minutes"])
        self.assertEqual(SC.TICK_S, 900)                              # 4.4: every 15 minutes
        self.assertEqual(SC.AGENT_KEYS, {"StartInterval": 900, "RunAtLoad": False})
        self.assertIn("StartCalendarInterval", SC.AGENT_ABSENT_KEYS)
        self.assertEqual((SC.EXIT_YIELDED, SC.EXIT_ON_BATTERY, SC.EXIT_USER_RETURNED, SC.EXIT_GPU_BUSY),
                         (75, 76, 77, 5))
        self.assertEqual(SC._minutes(SC.DAILY_AFTER), 180)

    # ------------------------------------------------------------------ one tick, from the fakes

    def test_a_tick_from_the_fakes(self):
        heavy = self.tick(self.fakes())
        self.assertEqual((heavy["state"], heavy["code"], heavy["embed_minutes"], heavy["wait_gpu"]),
                         ("heavy", 0, SC.HEAVY["embed_minutes"], SC.HEAVY["wait_gpu"]))
        light = self.tick(self.fakes(HAYFIND_FAKE_IDLE=5))
        self.assertEqual((light["state"], light["reason"], light["embed_minutes"], light["wait_gpu"]),
                         ("light", "user_active", 10, SC.LIGHT["wait_gpu"]))
        self.assertEqual(self.tick(self.fakes(HAYFIND_FAKE_BATTERY=1))["code"], 76)
        self.assertEqual(self.tick(self.fakes(HAYFIND_FAKE_SEARCH=1))["state"], "yield")
        self.assertEqual(self.tick(self.fakes(HAYFIND_FAKE_THERMAL="serious"))["reason"], "thermal")
        self.assertEqual(self.tick(self.fakes(HAYFIND_FAKE_PRESSURE="critical"))["reason"], "pressure")
        self.assertEqual(self.tick(self.fakes(HAYFIND_FAKE_PEAK_GIB="none"))["reason"], "floor_unknown")
        self.assertEqual(self.tick(self.fakes(HAYFIND_FAKE_FREE_GIB=7))["reason"], "memory")   # 4 + 4 = 8 needed
        self.assertEqual(self.tick(self.fakes(), manual=True)["state"], "heavy")
        self.assertEqual(self.tick(self.fakes(HAYFIND_FAKE_IDLE=5), during_heavy=True)["code"], 77)

    def test_the_profile_schedule_is_read(self):
        env = self.fakes(HAYFIND_FAKE_NOW="23:15")
        res = self.tick(env, profile={"schedule": {"quiet_hours": "23:00-06:00"}})
        self.assertEqual((res["state"], res["reason"]), ("defer", "quiet_hours"))
        res = self.tick(self.fakes(HAYFIND_FAKE_IDLE=100), profile={"schedule": {"idle_min_s": 60}})
        self.assertEqual(res["state"], "heavy")
        res = self.tick(self.fakes(HAYFIND_FAKE_BATTERY=1), profile={"schedule": {"light_on_battery": True}})
        self.assertEqual((res["state"], res["code"]), ("light", 0))

    def test_a_fake_may_name_a_file_and_change_under_a_running_job(self):
        f = self.tmp / "idle"
        f.write_text("3600\n")
        probes = SC.Probes(self.env(HAYFIND_FAKE_IDLE=str(f)))
        self.assertEqual(probes.idle_s(), 3600.0)
        f.write_text("2")
        self.assertEqual(probes.idle_s(), 2.0)
        f.unlink()
        self.assertIsNone(probes.idle_s())

    def test_the_floor_is_the_largest_measured_peak_plus_the_margin(self):
        peaks = {"small-one": 3.0, "big-one": 20.0}
        self.assertEqual(SC.floor_gib(["small-one"], peaks.get), (7.0, "small-one 3.0 + 4"))
        self.assertEqual(SC.floor_gib(["small-one", "big-one", "small-one"], peaks.get)[0], 24.0)
        self.assertEqual(SC.floor_gib(["small-one", "unmeasured"], peaks.get),
                         (None, "no measured indexing peak for unmeasured"))
        self.assertEqual(SC.floor_gib([], peaks.get)[0], None)
        self.assertEqual(SC.floor_gib([], peaks.get, exact_only=True)[0], SC.HEAVY_MARGIN_GIB)   # tier 0: no model

    def test_the_peak_comes_from_tiers_when_it_is_there(self):
        tiers = types.ModuleType("hayfind.tiers")
        tiers.index_peak_gib = lambda key: {"tiny-embedder": 3.2}.get(key)
        env = self.fakes(HAYFIND_FAKE_PEAK_GIB=None)
        env.pop("HAYFIND_FAKE_PEAK_GIB", None)
        with stub_module("hayfind.tiers", tiers):
            res = self.tick(env, profile={"models": {"embedder": "tiny-embedder"}})
            self.assertEqual(res["state"], "heavy")
            self.assertAlmostEqual(res["readings"]["floor_gib"], 7.2)
            res = self.tick(env, profile={"models": {"embedder": "never-measured"}})
            self.assertEqual(res["reason"], "floor_unknown")
        with stub_module("hayfind.tiers", None):                    # not installed: unknown, and the log says why
            res = self.tick(env, profile={"models": {"embedder": "tiny-embedder"}})
            self.assertEqual(res["reason"], "floor_unknown")
            self.assertIn("tiers not importable", res["detail"])
        broken = types.ModuleType("hayfind.tiers")

        def boom(key):
            raise KeyError(key)
        broken.index_peak_gib = boom
        with stub_module("hayfind.tiers", broken):
            self.assertIsNone(SC.tiers_peak_gib("x"))
        for bad in (True, -1, 0, float("inf"), "3"):
            odd = types.ModuleType("hayfind.tiers")
            odd.index_peak_gib = lambda key, v=bad: v
            with stub_module("hayfind.tiers", odd):
                self.assertIsNone(SC.tiers_peak_gib("x"), bad)

    # ------------------------------------------------------------------ no real tool under test

    def test_without_fakes_only_stand_ins_run(self):
        calls = []

        def run(argv, timeout):
            calls.append(argv[0])
            return None
        probes = SC.Probes(self.env(), run=run)
        snap = (probes.idle_s(), probes.on_battery(), probes.thermal(), probes.pressure(), probes.free_gib())
        self.assertEqual(snap, (None, None, "unknown", "unknown", None))
        self.assertTrue(calls)
        self.assertEqual(set(calls), {"/usr/bin/false"})
        real = self.env(_HAYFIND_IOREG=SC.TOOLS["ioreg"], _HAYFIND_PMSET="pmset", _HAYFIND_SYSCTL="relative/x")
        for name in SC.TOOLS:
            self.assertEqual(SC.tool_path(name, real), "/usr/bin/false", name)
        link = self.tmp / "pmset-link"
        link.symlink_to(SC.TOOLS["pmset"])
        self.assertEqual(SC.tool_path("pmset", self.env(_HAYFIND_PMSET=str(link))), "/usr/bin/false")

    def test_off_fake_models_the_real_tools_and_no_fakes(self):
        calls = []

        def run(argv, timeout):
            calls.append(argv)
            return None
        env = self.fakes()
        env.pop("HAYFIND_FAKE_MODELS")
        env.pop("HAYFIND_GPU_DIR")
        probes = SC.Probes(env, run=run)
        probes.idle_s(), probes.on_battery(), probes.thermal(), probes.pressure(), probes.free_gib()
        self.assertEqual(probes.now_hm(), None)
        self.assertEqual([c[0] for c in calls], [SC.TOOLS[n] for n in ("ioreg", "pmset", "pmset", "sysctl", "sysctl",
                                                                         "sysctl")])
        self.assertIn(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"], calls)
        with self.assertRaises(RuntimeError):
            SC.gpu_dir({"HAYFIND_GPU_DIR": "/tmp/x"}, {"state_home": "/tmp/s"})

    def test_a_stand_in_is_read_like_the_tool(self):
        pmset, rec = self.stand_in("pmset", BATT_BATT)
        sysctl, _ = self.stand_in("sysctl", "2\n")
        ioreg, _ = self.stand_in("ioreg", IOREG)
        probes = SC.Probes(self.env(_HAYFIND_PMSET=pmset, _HAYFIND_SYSCTL=sysctl, _HAYFIND_IOREG=ioreg))
        self.assertIs(probes.on_battery(), True)
        self.assertEqual(probes.pressure(), "warn")
        self.assertAlmostEqual(probes.idle_s(), 2.5)
        self.assertEqual(rec.read_text().split("\n")[0], "-g batt")
        failing, _ = self.stand_in("pmset2", BATT_BATT, rc=1)        # a tool that fails says nothing
        self.assertIsNone(SC.Probes(self.env(_HAYFIND_PMSET=failing)).on_battery())

    def test_free_memory_is_the_available_share_of_the_memory(self):
        answers = {"kern.memorystatus_level": "50\n", "hw.memsize": str(16 * 2 ** 30) + "\n"}

        def run(argv, timeout):
            return answers.get(argv[-1])
        env = self.env()
        env.pop("HAYFIND_FAKE_MODELS")
        self.assertAlmostEqual(SC.Probes(env, run=run).free_gib(), 8.0)
        answers["kern.memorystatus_level"] = "101"
        self.assertIsNone(SC.Probes(env, run=run).free_gib())

    # ------------------------------------------------------------------ the clock

    def test_the_index_zone_wins_and_the_profile_zone_starts_one(self):
        env = self.fakes()
        res = self.tick(env, profile={"timezone": "Etc/GMT+12"})
        self.assertEqual(res["zone"], "Etc/GMT+12")                  # no index yet: the profile's
        self.assertTrue(res["started"].endswith("-12:00"), res["started"])
        self.index("Pacific/Kiritimati")
        before = datetime.now(ZoneInfo("Pacific/Kiritimati")).strftime("%Y-%m-%d")
        res = self.tick(env, profile={"timezone": "Etc/GMT+12"})
        after = datetime.now(ZoneInfo("Pacific/Kiritimati")).strftime("%Y-%m-%d")
        self.assertEqual(res["zone"], "Pacific/Kiritimati")
        self.assertTrue(res["started"].endswith("+14:00"), res["started"])
        self.assertIn(res["today"], (before, after))
        self.assertRegex(res["stamp"], r"\A\d{8}-\d{6}\Z")
        self.assertEqual(res["stamp"][:8], res["today"].replace("-", ""))

    def test_an_unknown_recorded_zone_falls_back_to_the_profile(self):
        self.index("Mars/Olympus_Mons")
        res = self.tick(self.fakes(), profile={"timezone": "America/New_York"})
        self.assertEqual(res["zone"], "America/New_York")
        self.assertIn("zone this Mac doesn't know", res["detail"])
        (self.state / "index.db").unlink()
        self.index(None)                                              # a version 1 index: no zone recorded
        self.assertEqual(self.tick(self.fakes(), profile={"timezone": "America/New_York"})["zone"],
                         "America/New_York")
        (self.state / "index.db").write_bytes(b"not a database")
        self.assertEqual(self.tick(self.fakes(), profile={"timezone": "America/New_York"})["zone"],
                         "America/New_York")

    def test_fake_now_sets_the_time_of_day(self):
        res = self.tick(self.fakes(HAYFIND_FAKE_NOW="02:59"))
        self.assertEqual((res["now_hm"], res["now_m"]), ("02:59", 179))
        res = self.tick(self.fakes(HAYFIND_FAKE_NOW="7pm"))             # not HH:MM: the clock's own
        self.assertRegex(res["now_hm"], r"\A\d\d:\d\d\Z")

    def test_quiet_hours_are_the_profiles_hours_not_the_indexs(self):
        self.index("Pacific/Kiritimati")                             # 26 hours from the profile's zone
        now = datetime.now(ZoneInfo("Etc/GMT+12"))
        m = now.hour * 60 + now.minute
        a, b = (m - 5) % 1440, (m + 30) % 1440
        spec = "%02d:%02d-%02d:%02d" % (a // 60, a % 60, b // 60, b % 60)
        res = self.tick(self.fakes(), profile={"timezone": "Etc/GMT+12", "schedule": {"quiet_hours": spec}})
        self.assertEqual((res["state"], res["reason"]), ("defer", "quiet_hours"))

    # ------------------------------------------------------------------ the GPU lock

    def test_the_gpu_folder_is_commons(self):
        eff = {"state_home": "/s", "gpu.lock_dir": None}
        self.assertEqual(SC.gpu_dir({}, eff), "/s/run")
        self.assertEqual(SC.gpu_dir({}, dict(eff, **{"gpu.lock_dir": "/g"})), "/g")
        self.assertEqual(SC.gpu_dir({"HAYFIND_GPU_DIR": "/f", "HAYFIND_FAKE_MODELS": "1"}, eff), "/f")

    def test_a_search_is_the_server_holding_or_asking(self):
        g = str(self.gdir)
        self.assertFalse(SC.search_live(g))
        p, ready = self.holder(role="server")
        self.wait_for(ready)
        self.assertTrue(SC.search_live(g))
        self.assertEqual(SC.gpu_owner(g)["pid"], p.pid)
        Path(str(ready) + ".stop").touch()
        p.wait(timeout=20)
        self.assertIsNone(SC.gpu_owner(g))                          # its pid is gone
        self.assertFalse(SC.search_live(g))
        q, ready2 = self.holder(role="embed")
        self.wait_for(ready2)
        self.assertFalse(SC.search_live(g))                         # a batch role is no search
        Path(str(ready2) + ".stop").touch()
        self.assertEqual(q.wait(timeout=20), 0)

    def test_a_search_waiting_for_the_gpu(self):
        g = str(self.gdir)
        req = self.gdir / "yield.request"
        me = os.getpid()
        for body, want in (({"pid": me, "role": "server", "at": time.time()}, True),
                           ({"pid": me, "role": "server", "at": time.time() - 2 * SC.SEARCH_FRESH_S}, False),
                           ({"pid": me, "role": "scheduler", "at": time.time()}, False),
                           ({"pid": 99999999, "role": "server", "at": time.time()}, False),
                           ({"pid": me, "role": "server", "at": "soon"}, False)):
            req.write_text(json.dumps(body))
            self.assertIs(SC.search_live(g), want, body)
        req.write_text("[]")
        self.assertFalse(SC.search_live(g))

    def test_an_owner_file_without_the_lock_is_no_owner(self):
        (self.gdir / "gpu.owner.json").write_text(json.dumps({"pid": os.getpid(), "role": "server"}))
        self.assertIsNone(SC.gpu_owner(str(self.gdir)))
        self.assertFalse(SC.search_live(str(self.gdir)))

    # ------------------------------------------------------------------ the watcher

    def watch(self, pid, alive, idle_file, **kw):
        probes = SC.Probes(self.env(HAYFIND_FAKE_IDLE=str(idle_file)))
        mark = self.tmp / "mark"
        back = SC.watch(pid, str(mark), probes, str(self.gdir), 300, poll_s=0.02, alive=alive, **kw)
        return back, mark

    def test_the_user_coming_back_makes_the_heavy_step_yield(self):
        idle = self.tmp / "idle"
        idle.write_text("3600")
        p, ready = self.holder()
        self.wait_for(ready)
        flips = itertools.count()

        def sleep(s):
            if next(flips) == 3:
                idle.write_text("0")                                 # the user is back
            time.sleep(s)
        back, mark = self.watch(p.pid, lambda pid: p.poll() is None, idle, sleep=sleep)
        self.assertTrue(back)
        self.assertEqual(p.returncode, 75)
        self.assertTrue(mark.exists())
        self.assertFalse((self.gdir / "yield.request").exists())   # its own request is gone again

    def test_a_step_that_takes_the_lock_late_is_asked_again(self):
        idle = self.tmp / "idle"
        idle.write_text("1")                                         # back before the step holds the lock
        p, ready = self.holder(delay=0.4)
        back, mark = self.watch(p.pid, lambda pid: p.poll() is None, idle)
        self.assertTrue(back)
        self.assertEqual(p.returncode, 75)

    def test_no_return_no_request(self):
        idle = self.tmp / "idle"
        idle.write_text("3600")
        p, ready = self.holder()
        self.wait_for(ready)
        n = itertools.count()

        def sleep(s):
            if next(n) == 5:
                Path(str(ready) + ".stop").touch()
            time.sleep(s)
        back, mark = self.watch(p.pid, lambda pid: p.poll() is None, idle, sleep=sleep)
        self.assertFalse(back)
        self.assertEqual(p.returncode, 0)
        self.assertFalse(mark.exists())
        self.assertFalse((self.gdir / "yield.request").exists())

    def test_another_processs_gpu_work_is_left_alone(self):
        idle = self.tmp / "idle"
        idle.write_text("0")
        other, ready = self.holder()
        self.wait_for(ready)
        mine = subprocess.Popen(["/bin/sleep", "0.5"])
        self.procs.append(mine)
        back, mark = self.watch(mine.pid, lambda pid: mine.poll() is None, idle)
        self.assertTrue(back)                                        # the user is back: noted
        self.assertTrue(mark.exists())
        self.assertFalse((self.gdir / "yield.request").exists())    # but nobody was asked to yield
        self.assertIsNone(other.poll())
        Path(str(ready) + ".stop").touch()
        self.assertEqual(other.wait(timeout=20), 0)

    def test_no_idle_needed_nothing_to_watch(self):
        probes = SC.Probes(self.env(HAYFIND_FAKE_IDLE="0"))
        self.assertFalse(SC.watch(os.getpid(), str(self.tmp / "m"), probes, str(self.gdir), 0, poll_s=0.01))
        self.assertFalse((self.tmp / "m").exists())

    # ------------------------------------------------------------------ the command line

    def main(self, argv, env):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = SC.main(argv, env=env)
        return rc, out.getvalue(), err.getvalue()

    def test_decide_prints_its_lines_and_exits_with_its_code(self):
        env = self.fakes(HAYFIND_FAKE_BATTERY=1)
        env["HAYFIND_PROFILE"] = self.profile()
        rc, out, _ = self.main(["decide"], env)
        lines = out.splitlines()
        self.assertEqual([l.split("=", 1)[0] for l in lines], list(SC.SHELL_KEYS))
        got = dict(l.split("=", 1) for l in lines)
        self.assertEqual((rc, got["state"], got["code"], got["reason"]), (76, "defer", "76", "battery"))
        self.assertTrue(all(0x20 <= ord(c) < 0x7f for c in out.replace("\n", "")))
        rc, out, _ = self.main(["decide", "--manual", "--json"], env)
        doc = json.loads(out)
        self.assertEqual((rc, doc["state"], doc["reason"], doc["readings"]["on_battery"]), (0, "light", "manual", True))
        env["HAYFIND_FAKE_BATTERY"] = "0"
        env["HAYFIND_FAKE_IDLE"] = "3"
        self.assertEqual(self.main(["decide", "--during-heavy"], env)[0], 77)

    def test_usage_and_a_bad_profile(self):
        env = self.fakes()
        env["HAYFIND_PROFILE"] = self.profile()
        for argv in ([], ["nope"], ["watch"], ["watch", "--pid", "x", "--mark", "m"]):
            self.assertEqual(self.main(argv, env)[0], 2, argv)
        self.assertEqual(self.main(["watch", "--pid", "1", "--mark", str(self.tmp / "m")], env)[0], 2)
        bad = self.tmp / "bad.json"
        bad.write_text("{not json")
        env["HAYFIND_PROFILE"] = str(bad)
        rc, out, err = self.main(["decide"], env)
        self.assertEqual((rc, out), (3, ""))
        self.assertIn("profile can't be used", err)

    # ------------------------------------------------------------------ which models a tick works on

    def stub_tiers(self, peaks=None, exact=False):
        """A tiers module that selects as tiers.select does with its record: main is vec/main.json's key while its
        folder holds a vec.db, else the profile's embedder; next is the profile's while it differs."""
        t = types.ModuleType("hayfind.tiers")

        def select(profile, vec_dir=None, embedders=None, rerankers=None):
            target = profile.get("models.embedder", None)
            if exact or profile.get("tier", None) == "exact" or not target:
                return {"exact_only": True, "main": None, "main_from": None, "next": None, "challenger": None}
            main, frm = target, "profile"
            rec = os.path.join(str(vec_dir), "main.json")
            if os.path.exists(rec):
                r = json.load(open(rec))
                if os.path.exists(os.path.join(str(vec_dir), r["folder"], "vec.db")):
                    main, frm = r["key"], "record"
            ch = profile.get("models.challenger", None)
            return {"exact_only": False, "main": main, "main_from": frm, "next": target if target != main else None,
                    "challenger": ch if ch not in (main, target) else None}
        t.select = select
        t.index_peak_gib = lambda key: (peaks or {}).get(key)
        return stub_module("hayfind.tiers", t)

    def space(self, key, covered=10, missing=0, lock8="0123abcd", record=False):
        d = self.state / "vec" / ("%s-%s" % (key, lock8))
        d.mkdir(parents=True, exist_ok=True)
        (d / "vec.db").write_text("")
        (d / "coverage.json").write_text(json.dumps({"key": key, "lock8": lock8, "covered": covered,
                                                     "missing": missing}))
        if record:
            (self.state / "vec" / "main.json").write_text(json.dumps({"key": key, "dtype": "bfloat16",
                                                                     "lock8": lock8, "folder": d.name}))
        return d

    def test_heavy_needs_nominal_and_normal_whatever_the_caps(self):
        for cap in ("fair", "serious", "critical"):
            for t in SC.THERMAL[1:SC.THERMAL.index(cap) + 1]:
                for during in (False, True):
                    got = SC.decide(sched(thermal_max=cap), healthy(thermal=t), during_heavy=during)
                    self.assertEqual((got["state"], got["reason"]), ("light", "thermal_not_nominal"), (cap, t))
        for cap in ("warn", "critical"):
            for p in SC.PRESSURE[1:SC.PRESSURE.index(cap) + 1]:
                got = SC.decide(sched(pressure_max=cap), healthy(pressure=p))
                self.assertEqual((got["state"], got["reason"]), ("light", "pressure_not_normal"), (cap, p))
        self.assertEqual(SC.decide(sched(thermal_max="critical", pressure_max="critical"), healthy())["state"],
                         "heavy")

    def test_gpu_follows_the_state_and_a_manual_runs_heat(self):
        for name, sch, snap, manual, during, want in self.TABLE:
            with self.subTest(name):
                got = SC.decide(sched(**sch), healthy(**snap), manual=manual, during_heavy=during)
                self.assertEqual(got["gpu"], got["state"] in ("light", "heavy")
                                 and got["reason"] not in ("manual_thermal", "manual_pressure"))
        res = self.tick(self.fakes(HAYFIND_FAKE_THERMAL="critical"), manual=True)
        self.assertEqual((res["state"], res["reason"], res["gpu"], res["code"]), ("light", "manual_thermal", 0, 0))
        res = self.tick(self.fakes(HAYFIND_FAKE_PRESSURE="warn", HAYFIND_FAKE_BATTERY=1), manual=True)
        self.assertEqual((res["state"], res["reason"], res["gpu"]), ("light", "manual_pressure", 0))
        res = self.tick(self.fakes(HAYFIND_FAKE_BATTERY=1), manual=True)
        self.assertEqual((res["state"], res["reason"], res["gpu"]), ("light", "manual", 1))

    def test_a_complete_space_is_a_first_build_done(self):
        vec = str(self.state / "vec")
        self.assertFalse(SC.space_complete(vec, "emb-a"))                # no vec/ at all
        self.space("emb-a", covered=10, missing=4)
        self.assertFalse(SC.space_complete(vec, "emb-a"))                # partial: the first build goes on
        self.space("emb-b", covered=10, missing=0)
        self.assertFalse(SC.space_complete(vec, "emb-a"))                # another model's space doesn't count
        self.assertTrue(SC.space_complete(vec, "emb-b"))
        self.assertTrue(SC.space_complete(vec))                          # any model's, without tiers
        self.space("emb-a", covered=10, missing=0, lock8="feedbeef")
        self.assertTrue(SC.space_complete(vec, "emb-a"))
        for bad in ({"covered": 0, "missing": 0}, {"covered": True, "missing": 0}, {"covered": 3, "missing": False},
                    {"covered": "3", "missing": 0}, ["x"]):
            d = self.state / "vec" / "odd-0000aaaa"
            d.mkdir(parents=True, exist_ok=True)
            (d / "coverage.json").write_text(json.dumps(bad))
            self.assertFalse(SC.space_complete(vec, "odd"), bad)
        d = self.state / "vec" / "odd-notalock"
        d.mkdir()
        (d / "coverage.json").write_text(json.dumps({"covered": 3, "missing": 0}))
        self.assertFalse(SC.space_complete(vec, "odd"))

    def test_the_plan_from_tiers(self):
        vec = str(self.state / "vec")
        sel = {"exact_only": False, "main": "emb-a", "main_from": "record", "next": "emb-b", "challenger": "emb-c"}
        p = SC.models_plan({}, sel, vec)
        self.assertEqual((p["main_model"], p["heavy_keys"], p["first_build"], p["exact_only"]),
                         ("emb-a", ["emb-a", "emb-b", "emb-c"], False, False))
        p = SC.models_plan({}, dict(sel, main_from="profile", next=None, challenger=None), vec)
        self.assertEqual((p["main_model"], p["heavy_keys"], p["first_build"]), ("emb-a", ["emb-a"], True))
        self.space("emb-a")
        self.assertFalse(SC.models_plan({}, dict(sel, main_from="profile"), vec)["first_build"])
        p = SC.models_plan({}, {"exact_only": True, "main": None}, vec)
        self.assertEqual((p["main_model"], p["heavy_keys"], p["first_build"], p["exact_only"]),
                         (SC.NO_MODEL, [], False, True))
        p = SC.models_plan({}, {"exact_only": False, "main": "../evil"}, vec)
        self.assertEqual(p["main_model"], SC.NO_MODEL)                  # not a key: nothing loads

    def test_the_plan_without_tiers(self):
        vec = str(self.state / "vec")
        p = SC.models_plan({"tier": "small", "models.embedder": "emb-a", "models.challenger": "emb-c"}, None, vec)
        self.assertEqual((p["main_model"], p["heavy_keys"], p["first_build"]), ("main", ["emb-a", "emb-c"], True))
        self.space("whatever-model")                                     # the embed resolves main itself
        self.assertFalse(SC.models_plan({"models.embedder": "emb-a"}, None, vec)["first_build"])
        for eff in ({"tier": "exact", "models.embedder": "emb-a"}, {"tier": "small", "models.embedder": None}):
            p = SC.models_plan(eff, None, vec)
            self.assertEqual((p["main_model"], p["exact_only"], p["heavy_keys"]), (SC.NO_MODEL, True, []), eff)

    def test_tier_zero_loads_no_model_and_still_goes_heavy(self):
        env = self.fakes()
        env.pop("HAYFIND_FAKE_PEAK_GIB")
        res = self.tick(env, profile={"tier": "exact", "models": {"embedder": None}})
        self.assertEqual((res["state"], res["main_model"], res["first_build"]), ("heavy", SC.NO_MODEL, 0))
        self.assertEqual(res["readings"]["floor_gib"], SC.HEAVY_MARGIN_GIB)
        self.assertIn("exact search only", res["detail"])
        res = self.tick(self.fakes(HAYFIND_FAKE_FREE_GIB=2), profile={"models": {"embedder": None}})
        self.assertEqual((res["state"], res["reason"]), ("light", "memory"))

    def test_the_floor_covers_every_space_a_heavy_tick_loads(self):
        """After a change of tier, main stays the recorded (bigger) space while the profile's new one is built
        beside it: the floor is the bigger one's peak, not the profile embedder's."""
        env = self.fakes(HAYFIND_FAKE_FREE_GIB=10)
        env.pop("HAYFIND_FAKE_PEAK_GIB")
        peaks = {"big-8b": 24.3, "small-06b": 3.2, "mid-4b": 11.4}
        prof = {"models": {"embedder": "small-06b"}}
        with self.stub_tiers(peaks):
            res = self.tick(env, profile=prof)
            self.assertEqual((res["state"], res["main_model"]), ("heavy", "small-06b"))
            self.assertAlmostEqual(res["readings"]["floor_gib"], 7.2)
            self.space("big-8b", record=True)
            res = self.tick(env, profile=prof)
            self.assertEqual((res["state"], res["reason"], res["main_model"], res["first_build"]),
                             ("light", "memory", "big-8b", 0))
            self.assertAlmostEqual(res["readings"]["floor_gib"], 28.3)
            self.assertEqual(res["plan"]["heavy_keys"], ["big-8b", "small-06b"])
            res = self.tick(env, profile={"models": {"embedder": "small-06b", "challenger": "mid-4b"}})
            self.assertEqual(res["plan"]["heavy_keys"], ["big-8b", "small-06b", "mid-4b"])
            res = self.tick(dict(env, HAYFIND_FAKE_FREE_GIB="29"), profile=prof)
            self.assertEqual(res["state"], "heavy")

    def test_a_tiers_select_that_fails_falls_back_to_the_profile(self):
        t = types.ModuleType("hayfind.tiers")

        def select(*a, **k):
            raise ValueError("no")
        t.select = select
        t.index_peak_gib = lambda key: None
        with stub_module("hayfind.tiers", t):
            res = self.tick(self.fakes())
        self.assertEqual((res["state"], res["main_model"]), ("heavy", "main"))
        self.assertIn("tiers.select failed (ValueError)", res["detail"])

    def test_the_rederive_deadline_stays_on_the_day(self):
        self.assertEqual(SC._until("10:00", 20), "10:20")
        self.assertEqual(SC._until("23:50", 20), "23:59")
        self.assertEqual(SC._until("23:59", 20), "23:59")
        res = self.tick(self.fakes(HAYFIND_FAKE_NOW="12:45"))
        self.assertEqual((res["rederive_until"], res["rederive_limit"]),
                         ("13:05", SC.REDERIVE["limit"]))

    def test_importing_it_loads_only_the_profile_module(self):
        code = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nbefore = set(sys.modules)\n"
                "from hayfind import scheduler\n"
                "print(json.dumps(sorted(m for m in set(sys.modules) - before if m.split('.')[0] == 'hayfind')))\n")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(SRC)], env=self.env(), capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), ["hayfind", "hayfind.config", "hayfind.scheduler"])


def shlex_quote(s):
    return "'" + s.replace("'", "'\"'\"'") + "'"
