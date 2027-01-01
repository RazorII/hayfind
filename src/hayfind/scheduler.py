"""scheduler.py - what the job does on this tick: defer, yield, light or heavy (docs/contracts.md 4.4).

launchd starts the job every TICK_S seconds (StartInterval 900). A LaunchAgent has no idle or power key, so the
job gates itself: before any step, libexec/job_steps.sh asks decide() what this Mac can take now, from what
Apple's own tools say, and runs only that:

  defer   nothing runs: a pause, the schedule is off, on battery (unless schedule.light_on_battery), Low Power
          Mode, quiet hours, a thermal state above schedule.thermal_max, or memory pressure above schedule.pressure_max
  yield   a search holds or is waiting for the GPU: the steps that don't use it run, the GPU steps wait (75)
  light   collect and, when schedule.new allows it now, the main space's incremental embedding for up to
          LIGHT["embed_minutes"] minutes, at background priority (when it doesn't: collect alone, gpu=0). Never a first build (main_model's space neither recorded nor complete yet) and
          never a new space: `embed run --model main` builds the space searches use only.
  heavy   the same at normal priority with `embed run --model main` for up to HEAVY["embed_minutes"] minutes (the
          first build, a backlog), then `--model next` in the time left when a new space is being built beside
          main (next_model), the re-derive queue, then the challenger and replay; only when on power (unless
          schedule.heavy_needs_ac is false), when schedule.big says so (idle for schedule.idle_min_s, or inside the
          night hours, whatever the user does), or for a build the person asked for (run/build-now, which lasts until
          the index is whole and no file is left to read), thermal nominal, memory pressure
          normal, and free memory above the measured indexing peak (tiers.index_peak_gib) of every model a heavy
          tick loads (main, the new space, the challenger) plus
          HEAVY_MARGIN_GIB. A peak nobody measured keeps the tick light, and says so. On tier 0 (exact search, no
          embedder) no model loads: the floor is the margin, and no GPU step runs on any tick.

Two settings say when (config.schedule_in_force): schedule.big for the big jobs (idle, night, never), schedule.new
for new text (now, idle, night), and `off` for both. schedule.night is one pair of hours for both, in the profile's
zone; night_window gives it a date, so a run that slept past its end or whose clock was changed ends all the same.
What a step is given is always minutes, never a time of day.

The order, first match wins: a pause (defer; nothing beats it); `hayfind run now` (heat and memory pressure still
defer; power, Low Power Mode, quiet hours and the schedule have no say); the schedule ("off", or a policy this
module doesn't know: defer); battery (defer, 76, unless light_on_battery); Low Power Mode, quiet hours, heat above
schedule.thermal_max, memory pressure above schedule.pressure_max (defer); a search (yield, 75); then heavy if
schedule.big allows it now and every heavy condition holds, or for a build the person asked for; else light naming the
first that doesn't. thermal_max and pressure_max only decide whether the job runs at
all; heavy work always needs nominal and normal. A manual run (run/manual-run) overrides the schedule, the battery,
Low Power Mode and quiet hours (it runs light), but not heat or memory pressure: then it runs light without the GPU (gpu=0,
reason manual_thermal or manual_pressure), so collect still runs and no model loads. A reading that failed never
defers on its own; it only keeps a tick from going heavy (and a failed power reading counts as on power, as the
engine always took it).

Which models: hayfind.tiers.select(profile, <state>/vec) (imported only when a tick runs) names the space searches
use (main: the recorded one, which embed records as soon as it holds vectors), the profile's new embedder while it
is built beside it (next) and the challenger. Without tiers, the profile's models.embedder and models.challenger,
and no next. A first build is a main space neither recorded (main_from "record") nor complete (a coverage.json of
the main model's with covered > 0 and missing 0). select runs without the rows' locks here (stdlib, no models
import), so a row a later core changes under the same key and dtype is not seen as a next.

A step that runs is looked at every WATCH_POLL_S seconds (watch, stop_cause), on fresh readings and the profile as it
is by then: once the user is back (work that waits for an idle Mac only), its night hours are over, or a pause, power,
heat, memory pressure, Low Power Mode, quiet hours or a changed schedule say so, it is asked to yield through the GPU
lock's yield.request (it commits, unloads and exits 75 within one batch); one that doesn't hold the lock gets a TERM.
The job records 77 (user returned), 76 (battery) or 78 (anything else) and starts no more heavy work; the next tick
decides again. Between heavy steps the job asks decide() again with during_heavy, which answers 77 once there was input
within idle_min_s.

Exit codes (4.4): 0 done or stopped on time, 75 yielded to a search, 76 on battery, 77 user returned, 5 GPU busy
(only from a step that waits for the GPU); all but 0 mean "deferred", never "failed". `decide` exits with its
decision's code: 76 for a battery defer, 75 for yield, 77 (or 76, 75) for a heavy run that must stop, else 0.

What the tools say, and how it is read (each probe is a method of Probes, so a test gives its own):
  idle      /usr/sbin/ioreg -c IOHIDSystem -d 4: "HIDIdleTime", nanoseconds since the last keyboard, mouse or
            trackpad event (the smallest when several are listed)
  power     /usr/bin/pmset -g batt: on battery when its first line says "Battery Power"
  thermal   /usr/bin/pmset -g therm: "Thermal Warning Level = N" (0 nominal; 5, 100 or another level serious;
            10 or 110 and up critical), and fair when "Performance Warning Level" is above 0 or a CPU_Speed_Limit
            or CPU_Scheduler_Limit is under 100; with no level recorded and no limit, nominal; anything
            else unknown
  low power /usr/bin/pmset -g: `powermode 1`, or `lowpowermode 1` on older Macs
  pressure  /usr/sbin/sysctl -n kern.memorystatus_vm_pressure_level: 1 normal, 2 warn, 4 critical
  free      /usr/sbin/sysctl -n kern.memorystatus_level (percent available) times hw.memsize, in GiB
  search    the GPU lock's owner file names the role "server" with a live pid while the lock is held, or a live
            server's yield.request is under SEARCH_FRESH_S old
The GPU lock's folder is the one common.GPU_DIR names: HAYFIND_GPU_DIR (fake models only), else the profile's
gpu.lock_dir, else <state>/run.

The clock: every date and time the job writes or compares (its log's name, the run id, the runs row's start, the
daily steps' "first heavy tick after DAILY_AFTER, once a day") is in the index's own zone, the `timezone` its
meta records, else the profile's (else the system's), the zone a new index would record. Quiet hours are read in
the profile's zone: they are the owner's hours.

Fakes, with HAYFIND_FAKE_MODELS=1 only: HAYFIND_FAKE_IDLE (seconds), HAYFIND_FAKE_BATTERY ("1" on battery, "0"),
HAYFIND_FAKE_THERMAL (a state or "unknown"), HAYFIND_FAKE_PRESSURE (a level or "unknown"), HAYFIND_FAKE_FREE_GIB,
HAYFIND_FAKE_PEAK_GIB (every embedder's peak; "none" for unknown), HAYFIND_FAKE_SEARCH ("1" or "0"),
HAYFIND_FAKE_LOW_POWER ("1" or "0") and HAYFIND_FAKE_NOW (HH:MM). Each may instead name a file that holds the value (an absolute path), so a test can
change it under a running job. A probe with no fake runs its tool only as a stand-in (_HAYFIND_IOREG,
_HAYFIND_PMSET, _HAYFIND_SYSCTL; /usr/bin/false when unnamed, not absolute or the real tool), so a test never
reads this Mac's own state.

    scheduler.py decide [--manual] [--during-heavy] [--json]   the tick's decision, one name=value per line
                    [--run-now PID]                            (PID: the `hayfind run now` that asked for the run)
    scheduler.py watch --pid PID --mark FILE [--poll S]         ends a step when the schedule no longer allows it
                    [--kind heavy|light] [--run-now PID] [--manual] [--term] [--text first|new]

stdlib only; runs on /usr/bin/python3 3.9 (the job's protected side) and on the venv. Importing it does no I/O.
"""
from __future__ import annotations

import argparse
import errno
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timedelta

from hayfind import config

# ------------------------------------------------------------------ what the job runs, and when

TICK_S = 900                     # launchd's StartInterval for the job's agent
# What the job's agent must and must not say (setup renders it; libexec/run_job.sh's header explains each).
AGENT_KEYS = {"StartInterval": TICK_S, "RunAtLoad": False}
AGENT_ABSENT_KEYS = ("StartCalendarInterval", "KeepAlive", "ProcessType", "Nice", "LowPriorityIO")
DAILY_AFTER = "03:00"            # the daily steps run on the first heavy tick after this, in the index's zone
NIGHT_MIN = 30                   # `schedule set` takes no shorter night: a big job needs a while to get anywhere
LIGHT = {"embed_minutes": 10, "wait_gpu": 2}         # embed's --max-minutes and --wait-gpu (minutes)
HEAVY = {"embed_minutes": 60, "wait_gpu": 20}
REDERIVE = {"minutes": 20, "limit": 500}            # a heavy tick's re-derive apply: its --minutes and --limit
HEAVY_MARGIN_GIB = 4.0           # free memory a heavy tick needs above the embedders' measured indexing peak
RETURN_S = 30                    # during a heavy step: the user is back once idle drops below this (or idle_min_s)
WATCH_POLL_S = 10.0
LEAVE_LOOKS = 6                  # looks a step that gave the lock back has to end by itself before it gets a TERM
SEARCH_FRESH_S = 120             # a live server's yield.request this recent: a search is waiting for the GPU
TOOL_TIMEOUT_S = 10

STATES = ("defer", "yield", "light", "heavy")
POLICIES = ("idle", "light", "off")
EXIT_OK, EXIT_USAGE, EXIT_GPU_BUSY = 0, 2, 5
EXIT_YIELDED, EXIT_ON_BATTERY, EXIT_USER_RETURNED = 75, 76, 77
PAUSE, BUILD_NOW, WAITING = "pause", "build-now", "waiting.json"      # in run/: pause_until, build_now, note_waiting
DEFERRED = (EXIT_GPU_BUSY, EXIT_YIELDED, EXIT_ON_BATTERY, EXIT_USER_RETURNED)
UNKNOWN = "unknown"
THERMAL = config.THERMAL         # nominal, fair, serious, critical
PRESSURE = config.PRESSURE       # normal, warn, critical

BUILD_MOST_S, BUILD_LAST_S = 7 * 86400, 3600                # _build
LEFT_STILL, LEFT_MOST = 3, 20000                            # build_goes_on; LEFT_MOST is readers/files._Waits.MOST

FALSE = "/usr/bin/false"
TOOLS = {"ioreg": "/usr/sbin/ioreg", "pmset": "/usr/bin/pmset", "sysctl": "/usr/sbin/sysctl"}
STAND_INS = {"ioreg": "_HAYFIND_IOREG", "pmset": "_HAYFIND_PMSET", "sysctl": "_HAYFIND_SYSCTL"}
FAKES = ("HAYFIND_FAKE_IDLE", "HAYFIND_FAKE_BATTERY", "HAYFIND_FAKE_THERMAL", "HAYFIND_FAKE_PRESSURE",
         "HAYFIND_FAKE_FREE_GIB", "HAYFIND_FAKE_PEAK_GIB", "HAYFIND_FAKE_SEARCH", "HAYFIND_FAKE_NOW",
         "HAYFIND_FAKE_LOW_POWER")
# The lines `decide` prints, in this order; job_steps.sh reads them by name.
SHELL_KEYS = ("state", "code", "reason", "zone", "today", "now_hm", "now_m", "stamp", "started", "embed_minutes",
              "wait_gpu", "daily_after_m", "detail", "main_model", "first_build", "gpu", "rederive_minutes",
              "rederive_limit", "next_model", "embed_main", "only_off", "main_text")
PAUSE_MAX_S = 365 * 86400        # `hayfind pause` takes a year at most
JSON_MAX = 1 << 20                # characters of a small JSON file; a longer one isn't ours
NO_MODEL = "none"                # main_model on tier 0 (exact search only, nothing to embed); next_model with none
_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_LOCK8 = re.compile(r"[0-9a-f]{8}\Z")

_HHMM = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])\Z")
_QUIET = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]-(?:[01][0-9]|2[0-3]):[0-5][0-9]\Z")   # config's shape

# ------------------------------------------------------------------ reading the tools' answers


def parse_idle(text):
    """Seconds since the last input event, from ioreg's IOHIDSystem listing; None when it names none."""
    if not text:
        return None
    vals = [int(v) for v in re.findall(r'^[ |]*"HIDIdleTime" = (\d+)[ \t]*$', text, re.M)]   # a property line
    return min(vals) / 1e9 if vals else None


def parse_battery(text):
    """True on battery, False on power, None when pmset said nothing: its first line names the source."""
    if not text or not text.strip():
        return None
    return "Battery Power" in text.split("\n", 1)[0]


def parse_low_power(text):
    """True while Low Power Mode is on, from `pmset -g`'s settings in use: `powermode 1` (0 is automatic, 2 high
    power), on older Macs `lowpowermode 1`; either of them counts. None when neither line is there."""
    said = re.findall(r"^\s*(?:powermode|lowpowermode)\s+(\d+)", text or "", re.M)
    return "1" in said if said else None


def _thermal_level(n):
    if n == 0:
        return "nominal"
    if n == 255:                                 # kIOPMThermalLevelUnknown
        return UNKNOWN
    if n == 10 or n >= 110:
        return "critical"
    return "serious"


def parse_thermal(text):
    """nominal, fair, serious, critical or unknown, from `pmset -g therm` (module doc)."""
    if not text or not text.strip():
        return UNKNOWN
    level = re.search(r"Thermal Warning Level\s*=\s*(\d+)", text)
    if level:
        state = _thermal_level(int(level.group(1)))
        if state == UNKNOWN:
            return UNKNOWN
    elif "No thermal warning level has been recorded" in text:
        state = "nominal"
    else:
        return UNKNOWN
    perf = re.search(r"Performance Warning Level\s*=\s*(\d+)", text)
    limits = [int(v) for _k, v in re.findall(r"(CPU_Speed_Limit|CPU_Scheduler_Limit)\s*=\s*(\d+)", text)]
    if (perf and int(perf.group(1)) > 0) or any(v < 100 for v in limits):
        state = max(state, "fair", key=THERMAL.index)
    return state


def parse_pressure(text):
    """normal, warn, critical or unknown, from sysctl's kern.memorystatus_vm_pressure_level."""
    n = _int(text)
    return {1: "normal", 2: "warn", 4: "critical"}.get(n, UNKNOWN)


def _int(text):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def _number(text):
    try:
        v = float(str(text).strip())
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def _minutes(hhmm):
    m = _HHMM.match(str(hhmm or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def in_quiet_hours(spec, hhmm):
    """True when HH:MM falls in the profile's quiet hours ("22:00-07:00" runs over midnight; start == end is
    none at all)."""
    if not spec or not isinstance(spec, str) or "-" not in spec:
        return False
    a, b = (_minutes(x) for x in spec.split("-", 1))
    now = _minutes(hhmm)
    if a is None or b is None or now is None or a == b:
        return False
    return a <= now < b if a < b else (now >= a or now < b)


def night_window(spec, now):
    """(start, end) of the night hours `now` lies in, else of the next ones; both and `now` are datetimes in the
    same zone. Compared as instants, so the night the clocks change is as long as it really is: an end that comes
    twice is the first of the two."""
    a, b = (_minutes(x) for x in spec.split("-", 1))
    for d in range(-1, 4):
        day = (now + timedelta(days=d)).date()
        start, end = (datetime(at.year, at.month, at.day, m // 60, m % 60, tzinfo=now.tzinfo)
                      for at, m in ((day, a), (day + timedelta(days=b <= a), b)))
        if start.timestamp() < end.timestamp() and now.timestamp() < end.timestamp():
            return start, end
    raise ValueError("no night hours in %r" % (spec,))


def night_left(spec, now):
    """Whole minutes until the night hours end; 0 outside them, and in their last minute."""
    start, end = night_window(spec, now)
    return int((end.timestamp() - now.timestamp()) // 60) if start.timestamp() <= now.timestamp() else 0


def _in_hours(spec, m):
    a, b = (_minutes(x) for x in spec.split("-", 1))
    return a != b and (a <= m < b if a < b else (m >= a or m < b))


def quiet_covers(quiet, night):
    """True when the quiet hours leave nothing of the night hours."""
    return bool(quiet) and all(_in_hours(quiet, m) for m in range(24 * 60) if _in_hours(night, m))

# ------------------------------------------------------------------ the decision


def schedule_settings(eff, prof=None):
    """The profile's schedule block from config.effective(), each value in the shape the schema gives it (a value
    of another shape falls back to its default). With the profile itself also what counts of its old and new keys
    (config.schedule_in_force): big, new and why, and the night hours."""
    d = config.defaults()["schedule"]
    s = {k: eff.get("schedule." + k, v) for k, v in d.items()}
    for k, v in d.items():
        x = s[k]
        if isinstance(v, bool):
            ok = isinstance(x, bool)
        elif isinstance(v, int):
            ok = isinstance(x, int) and not isinstance(x, bool) and x >= 0
        elif k == "thermal_max":
            ok = x in THERMAL
        elif k == "pressure_max":
            ok = x in PRESSURE
        elif k == "quiet_hours":
            ok = x is None or (isinstance(x, str) and _QUIET.match(x) is not None)
        else:
            ok = isinstance(x, str)
        if not ok:
            s[k] = v
    if prof is not None:
        s["big"], s["new"], s["why"] = config.schedule_in_force(prof)
        s["night"] = prof.get("schedule.night")
    return s


def when(sched):
    """(big, new) of schedule_settings: its big and new, else what schedule.policy alone means."""
    if "big" in sched:
        return sched["big"], sched["new"]
    p = sched["policy"]
    return {"idle": ("idle", "now"), "light": ("never", "now"), "off": ("off", "off")}.get(p, (UNKNOWN, UNKNOWN))


def _above(state, limit, order):
    return state in order and limit in order and order.index(state) > order.index(limit)


def _why_not_heavy(sched, snap, during_heavy, now=False):
    """(reason, code during a heavy run) of the first heavy condition that doesn't hold, else None. `now`: the
    person asked for the work (run/build-now, `run now`), so schedule.big has no say; power is up to the caller."""
    big = when(sched)[0]
    if not now:
        if big == "never":
            return "policy_light", EXIT_OK
        if snap.get("on_battery") is True and sched["heavy_needs_ac"]:
            return "battery", EXIT_ON_BATTERY
        if big == "night" and not snap.get("night_left"):
            return "night_hours", EXIT_OK
    need = sched["idle_min_s"]
    if big == "idle" and need > 0 and not now:
        idle = snap.get("idle_s")
        if idle is None:
            return "idle_unknown", EXIT_OK
        if idle < need:
            return ("user_returned" if during_heavy else "user_active"), EXIT_USER_RETURNED
    if snap.get("thermal") not in THERMAL:
        return "thermal_unknown", EXIT_OK
    if snap.get("pressure") not in PRESSURE:
        return "pressure_unknown", EXIT_OK
    if snap["thermal"] != "nominal":             # 4.4: heavy needs thermal nominal, whatever thermal_max allows
        return "thermal_not_nominal", EXIT_OK
    if snap["pressure"] != "normal":             # and memory pressure normal, whatever pressure_max allows
        return "pressure_not_normal", EXIT_OK
    if snap.get("floor_gib") is None:
        return "floor_unknown", EXIT_OK
    if snap.get("free_gib") is None:
        return "memory_unknown", EXIT_OK
    if snap["free_gib"] < snap["floor_gib"]:
        return "memory", EXIT_OK
    return None


def new_text_now(sched, snap):
    """True when schedule.new lets the main space take new text on this tick, and schedule.big too while that space
    has never been whole: finishing it is a big job, which the light steps mustn't do by day in small pieces. (A
    profile that still has 0.1.6's key alone keeps what 0.1.6 did.)"""
    big, new = when(sched)
    if snap.get("building") and sched.get("why") == "new" and (
            big == "never" or big == "night" and not snap.get("night_left")):
        return False
    if new == "idle":
        idle = snap.get("idle_s")
        return sched["idle_min_s"] <= 0 or idle is not None and idle >= sched["idle_min_s"]
    if new == "night":
        return bool(snap.get("night_left"))
    return True


def _blocked(sched, snap):
    """(reason, code) of the first thing that keeps a tick from doing anything, but for a pause and the schedule's
    own `off`, else None."""
    if snap.get("on_battery") is True and not sched["light_on_battery"]:
        return "battery", EXIT_ON_BATTERY
    if snap.get("low_power") is True:
        return "low_power", EXIT_OK
    if in_quiet_hours(sched["quiet_hours"], snap.get("local_hm")):
        return "quiet_hours", EXIT_OK
    if _above(snap.get("thermal"), sched["thermal_max"], THERMAL):
        return "thermal", EXIT_OK
    if _above(snap.get("pressure"), sched["pressure_max"], PRESSURE):
        return "pressure", EXIT_OK
    return None


def decide(sched, snap, manual=False, during_heavy=False, run_now=False):
    """{state, code, reason, gpu, embed_main, only_off} for one tick (the order in the module doc). `snap` holds the
    readings: on_battery and low_power (True, False or None), idle_s, thermal, pressure, free_gib and floor_gib (None
    when unknown), search (bool), local_hm (HH:MM in the profile's zone, for quiet hours), night_left (minutes, 0
    outside the night hours), paused, build_now and building (bools). during_heavy: a heavy run asks whether it may go
    on; what keeps it from heavy work is then its stop code (77 user returned, 76 battery). run_now: the person typed
    `hayfind run now`. gpu: whether the tick's GPU steps may run (False when deferred, yielding, a manual run held back
    by heat or pressure, or a light tick at a time that isn't one for new text). embed_main: whether the main space
    takes text on this tick. only_off: the tick waits for nothing but the schedule being off."""
    big, _new = when(sched)

    def out(state, reason, code=EXIT_OK, gpu=None, main=None, only_off=False):
        main = new_text_now(sched, snap) if main is None else main
        gpu = (state == "heavy" or state == "light" and main) if gpu is None else gpu
        return {"state": state, "code": code, "reason": reason, "gpu": gpu, "embed_main": bool(main and gpu),
                "only_off": only_off}

    if snap.get("paused"):
        return out("defer", "paused", gpu=False)
    if run_now:
        for key, limit, order in (("thermal", sched["thermal_max"], THERMAL),
                                  ("pressure", sched["pressure_max"], PRESSURE)):
            if _above(snap.get(key), limit, order):
                return out("defer", key, gpu=False)
        why = _why_not_heavy(sched, snap, during_heavy, now=True)
        return out("light", why[0], main=True) if why else out("heavy", "run_now", main=True)
    blocked = _blocked(sched, snap)
    if big == UNKNOWN:
        blocked = ("unknown_policy", EXIT_OK)
    elif big == "off":
        only_off = blocked is None
        blocked = ("policy_off", EXIT_OK)
    if blocked:
        if manual and not during_heavy:
            if _above(snap.get("thermal"), sched["thermal_max"], THERMAL):
                return out("light", "manual_thermal", gpu=False)
            if _above(snap.get("pressure"), sched["pressure_max"], PRESSURE):
                return out("light", "manual_pressure", gpu=False)
            return out("light", "manual")
        return out("defer", blocked[0], blocked[1], gpu=False, only_off=big == "off" and only_off)
    if snap.get("search"):
        return out("yield", "search", EXIT_YIELDED, gpu=False)
    why = _why_not_heavy(sched, snap, during_heavy)
    if why is None:
        return out("heavy", big, main=True if snap.get("building") else None)
    if snap.get("build_now") and snap.get("on_battery") is not True:
        held = _why_not_heavy(sched, snap, during_heavy, now=True)
        if held is None:
            return out("heavy", "build_now", main=True)
        why = held
    return out("light", why[0], why[1] if during_heavy else EXIT_OK)


def stop_cause(sched, snap, kind, run_now=False, manual=False, text=None):
    """Why a step that runs now has to end, else None: what watch() asks at every look. `kind` is the tick's, heavy or
    light; `text`, for the step that embeds the main space: "first" while that space has never been whole (a big job),
    else "new" (new text, which keeps to schedule.new on a heavy tick too). A big job keeps to the heat and the memory
    pressure it needed to start, whatever thermal_max and pressure_max allow. Free memory isn't asked: the step's own
    model is in it, and the memory pressure says when it's too much."""
    held_to = sched if kind == "light" else dict(sched, thermal_max="nominal", pressure_max="normal")
    if snap.get("paused"):
        return "paused"
    if run_now or manual:
        if not snap.get("asker", True):
            return "stopped"
        why = _blocked(dict(held_to, light_on_battery=True, quiet_hours=None), dict(snap, low_power=None))
        return why[0] if why else None
    big, new = when(sched)
    if big in ("off", UNKNOWN):
        return "policy_off"
    why = _blocked(held_to, snap)
    if why:
        return why[0]
    if kind == "light":
        if new == "idle" and _back(sched, snap):
            return "user_returned"
        return None if new_text_now(sched, dict(snap, idle_s=float("inf"), building=text == "first")) else "night_over"
    if snap.get("on_battery") is True and sched["heavy_needs_ac"]:
        return "battery"
    if snap.get("build_now") and snap.get("on_battery") is not True:
        return None
    if big == "never":
        return "policy_light"
    if big == "night":
        if text == "new" and new == "idle" and _back(sched, snap):
            return "user_returned"
        return None if snap.get("night_left") else "night_over"
    if _back(sched, snap):
        return "user_returned"
    return "night_over" if text == "new" and new == "night" and not snap.get("night_left") else None


def _back(sched, snap):
    """True once there was input within RETURN_S, or within idle_min_s if that is less."""
    return snap.get("idle_s") is not None and snap["idle_s"] < min(RETURN_S, sched["idle_min_s"])


def describe(snap):
    """One line of what the tools said, for the job log."""
    def gib(v):
        return "?" if v is None else "%.1f" % v
    idle = snap.get("idle_s")
    power = {True: "battery", False: "AC", None: "power unknown"}.get(snap.get("on_battery"), "power unknown")
    parts = ["idle %s s" % ("?" if idle is None else int(idle)), power, "thermal %s" % snap.get("thermal"),
             "pressure %s" % snap.get("pressure"),
             "Low Power Mode %s" % {True: "on", False: "off"}.get(snap.get("low_power"), "unknown"),
             "free %s GiB, heavy needs %s (%s)" % (gib(snap.get("free_gib")), gib(snap.get("floor_gib")),
                                                   snap.get("floor_note") or "-"),
             "search %s" % ("yes" if snap.get("search") else "no")]
    return _ascii(", ".join(parts))


def _ascii(s):
    return re.sub(r"[^\x20-\x7e]", "?", str(s))

# ------------------------------------------------------------------ the probes


def _run_tool(argv, timeout):
    """The tool's stdout when it exits 0, else None."""
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return r.stdout if r.returncode == 0 else None


def tool_path(name, env):
    """The tool to run for `name`: the real one, except under fake models, where only the stand-in its variable
    names runs, by the absolute path it resolves to (a bare name through env's PATH), and /usr/bin/false when it is
    unnamed, resolves to nothing absolute, or is the real tool (by path, a link or a hard link)."""
    real = TOOLS[name]
    if env.get("HAYFIND_FAKE_MODELS") != "1":
        return real
    exe = env.get(STAND_INS[name]) or FALSE
    if not os.path.isabs(exe):
        exe = shutil.which(exe, path=env.get("PATH") or "") if os.sep not in exe else None
        if not exe or not os.path.isabs(exe):
            return FALSE
    try:
        if os.path.realpath(exe) == os.path.realpath(real) or os.path.samefile(exe, real):
            return FALSE
    except OSError:
        pass
    return exe


def tiers_peak_gib(key, notes=None):
    """The measured indexing peak of embedder `key` in GiB, from hayfind.tiers (imported only here, so a deploy
    without it still schedules); None when there is none."""
    try:
        from hayfind import tiers
    except Exception as e:                       # noqa: BLE001 - not installed yet, or fails to import on this Python
        if notes is not None:
            notes.append("tiers not importable (%s)" % type(e).__name__)
        return None
    try:
        v = tiers.index_peak_gib(key)
    except Exception as e:                       # noqa: BLE001
        if notes is not None:
            notes.append("tiers.index_peak_gib failed (%s)" % type(e).__name__)
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 < v < float("inf")):
        return None
    return float(v)


def tiers_selection(prof, vec_dir, notes=None):
    """hayfind.tiers.select(prof, vec_dir) (imported only here), or None when tiers isn't there or fails."""
    try:
        from hayfind import tiers
    except Exception as e:                       # noqa: BLE001 - not installed yet, or fails to import on this Python
        if notes is not None:
            notes.append("tiers not importable (%s)" % type(e).__name__)
        return None
    try:
        sel = tiers.select(prof, vec_dir)
    except Exception as e:                       # noqa: BLE001
        if notes is not None:
            notes.append("tiers.select failed (%s)" % type(e).__name__)
        return None
    return sel if isinstance(sel, dict) else None


def _key(v):
    return v if isinstance(v, str) and _KEY.match(v) else None


def space_complete(vec_dir, key=None):
    """True when a vector folder of `key` (vec/<key>-<lock8>; any model's when key is None) holds a coverage.json
    with covered > 0 and missing 0: that space was complete at its last embed commit. Reads only coverage.json."""
    try:
        names = os.listdir(vec_dir)
    except OSError:
        return False
    for name in names:
        if key is not None:
            if not name.startswith(key + "-") or not _LOCK8.match(name[len(key) + 1:]):
                continue
        elif not _LOCK8.match(name.rpartition("-")[2]):
            continue
        cov = _read_json(os.path.join(vec_dir, name, "coverage.json"))
        if not isinstance(cov, dict):
            continue
        covered, missing = cov.get("covered"), cov.get("missing")
        if (isinstance(covered, int) and not isinstance(covered, bool) and covered > 0
                and missing == 0 and not isinstance(missing, bool)):
            return True
    return False


def models_plan(eff, sel, vec_dir):
    """What the tick's GPU steps work on: {exact_only, main_model (the main space's key; "main" without tiers;
    NO_MODEL on tier 0), next_model (the new space's key while one is built beside main, else NO_MODEL),
    heavy_keys (every model a heavy tick may load), first_build, source}."""
    if sel is not None:
        exact = bool(sel.get("exact_only"))
        main = None if exact else _key(sel.get("main"))
        exact = exact or main is None
        keys = [] if exact else [k for k in (main, _key(sel.get("next")), _key(sel.get("challenger"))) if k]
        recorded = sel.get("main_from") == "record"
        main_model, source, probe = main, "tiers", main
        nxt = _key(sel.get("next"))
    else:
        emb = _key(eff.get("models.embedder"))
        exact = eff.get("tier") == "exact" or emb is None
        keys = [] if exact else [k for k in (emb, _key(eff.get("models.challenger"))) if k]
        recorded = False
        # Without tiers the embed resolves "main" itself, so which space is main isn't known here: any complete
        # space counts as a first build done.
        main_model, source, probe = "main", "profile", None
        nxt = None
    if exact:
        return {"exact_only": True, "main_model": NO_MODEL, "next_model": NO_MODEL, "heavy_keys": [],
                "first_build": False, "source": source}
    keys = [k for i, k in enumerate(keys) if k not in keys[:i]]
    first = not recorded and not space_complete(vec_dir, probe)
    return {"exact_only": False, "main_model": main_model, "next_model": nxt or NO_MODEL, "heavy_keys": keys,
            "first_build": first, "source": source}


class Probes(object):
    """The readings, from the Mac's tools (module doc) or, under fake models, from the HAYFIND_FAKE_* values and the
    tools' stand-ins. `run(argv, timeout)` returns a tool's stdout or None; a test may give its own."""

    def __init__(self, env=None, run=None):
        self.env = dict(os.environ) if env is None else env
        self.fake = self.env.get("HAYFIND_FAKE_MODELS") == "1"
        self.run = run or _run_tool
        self.notes = []

    def _fake(self, var):
        """The fake's value under fake models (a file's content when it names an absolute path), else None."""
        if not self.fake:
            return None
        v = self.env.get(var)
        if v is None or v == "":
            return None
        if v.startswith("/"):
            try:
                with open(v, encoding="utf-8") as f:
                    return f.read().strip()
            except OSError:
                return ""
        return v.strip()

    def _text(self, name, *args):
        return self.run([tool_path(name, self.env)] + list(args), TOOL_TIMEOUT_S)

    def idle_s(self):
        f = self._fake("HAYFIND_FAKE_IDLE")
        if f is not None:
            return _number(f)
        return parse_idle(self._text("ioreg", "-c", "IOHIDSystem", "-d", "4"))

    def on_battery(self):
        f = self._fake("HAYFIND_FAKE_BATTERY")
        if f is not None:
            return f == "1"
        return parse_battery(self._text("pmset", "-g", "batt"))

    def low_power(self):
        f = self._fake("HAYFIND_FAKE_LOW_POWER")
        if f is not None:
            return f == "1"
        return parse_low_power(self._text("pmset", "-g"))

    def thermal(self):
        f = self._fake("HAYFIND_FAKE_THERMAL")
        if f is not None:
            return f if f in THERMAL else UNKNOWN
        return parse_thermal(self._text("pmset", "-g", "therm"))

    def pressure(self):
        f = self._fake("HAYFIND_FAKE_PRESSURE")
        if f is not None:
            return f if f in PRESSURE else UNKNOWN
        return parse_pressure(self._text("sysctl", "-n", "kern.memorystatus_vm_pressure_level"))

    def free_gib(self):
        f = self._fake("HAYFIND_FAKE_FREE_GIB")
        if f is not None:
            return _number(f)
        level = _int(self._text("sysctl", "-n", "kern.memorystatus_level"))
        size = _int(self._text("sysctl", "-n", "hw.memsize"))
        if level is None or size is None or not (0 <= level <= 100) or size <= 0:
            return None
        return level / 100.0 * size / 2.0 ** 30

    def peak_gib(self, key):
        f = self._fake("HAYFIND_FAKE_PEAK_GIB")
        if f is not None:
            v = _number(f)
            return v if v is not None and v > 0 else None
        return tiers_peak_gib(key, self.notes)

    def selection(self, prof, vec_dir):
        """tiers.select for the profile and this state home's vec/ (None without tiers)."""
        return tiers_selection(prof, vec_dir, self.notes)

    def search(self, gpu_dir):
        f = self._fake("HAYFIND_FAKE_SEARCH")
        if f is not None:
            return f == "1"
        return search_live(gpu_dir)

    def now_hm(self):
        """The fake HH:MM under fake models, else None (the clock's own)."""
        f = self._fake("HAYFIND_FAKE_NOW")
        return f if f is not None and _HHMM.match(f) else None

# ------------------------------------------------------------------ the GPU lock, read as gpu.py writes it


def gpu_dir(env, eff):
    """The GPU lock's folder, as common.GPU_DIR works it out (module doc)."""
    over = env.get("HAYFIND_GPU_DIR")
    if over:
        if env.get("HAYFIND_FAKE_MODELS") != "1":
            raise RuntimeError("HAYFIND_GPU_DIR is refused unless HAYFIND_FAKE_MODELS=1")
        return config.expand(over, env)
    if eff.get("gpu.lock_dir"):
        return eff["gpu.lock_dir"]
    return os.path.join(eff["state_home"], "run")


def _read_json(path):
    """What a small JSON file says; None when it can't be read or is something else (a pipe would hang the job)."""
    try:
        with open(path, encoding="utf-8", opener=lambda p, how: os.open(p, how | os.O_NONBLOCK)) as f:
            return json.loads(f.read(JSON_MAX)) if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else None
    except (OSError, ValueError, RecursionError):
        return None


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (TypeError, ValueError, OverflowError):
        return False
    return True


def _held(lock):
    """True while some process holds the lock: a shared, non-blocking probe, released at once (gpu._held)."""
    try:
        fd = os.open(lock, os.O_RDWR)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError as e:
            return e.errno in (errno.EWOULDBLOCK, errno.EAGAIN)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def gpu_owner(gdir):
    """gpu.owner.json while its pid lives and the lock is held (gpu.owner()), else None."""
    o = _read_json(os.path.join(gdir, "gpu.owner.json"))
    if not isinstance(o, dict) or not _pid_alive(o.get("pid")):
        return None
    return o if _held(os.path.join(gdir, "gpu.lock")) else None


def search_live(gdir, now=None):
    """True while a search holds the GPU (the server) or a live server asked for it within SEARCH_FRESH_S."""
    o = gpu_owner(gdir)
    if o and o.get("role") == "server":
        return True
    r = _read_json(os.path.join(gdir, "yield.request"))
    if not isinstance(r, dict) or r.get("role") != "server" or not _pid_alive(r.get("pid")):
        return False
    try:
        age = (time.time() if now is None else now) - float(r.get("at"))
    except (TypeError, ValueError):
        return False
    return -SEARCH_FRESH_S < age < SEARCH_FRESH_S


def _write_json(path, data):
    """Atomic, 0600, as gpu.py writes its files."""
    tmp = "%s.%d.tmp" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps(data, sort_keys=True).encode())
    finally:
        os.close(fd)
    os.replace(tmp, path)

# ------------------------------------------------------------------ the clock


def _zone_ok(name):
    if not isinstance(name, str) or not name or len(name) > 64 or not re.match(r"[A-Za-z0-9_+./-]+\Z", name):
        return False
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(name)
    except Exception:                            # noqa: BLE001 - ZoneInfoNotFoundError, a bad key
        return False
    return True


def index_zone(state_home):
    """The zone index.db's meta records, read-only; None when there is no index or it records none."""
    path = os.path.join(state_home, "index.db")
    if not os.path.isfile(path):
        return None
    try:
        db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(path), uri=True, timeout=5)
        try:
            row = db.execute("SELECT value FROM meta WHERE key='timezone'").fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    return row[0] if row and isinstance(row[0], str) and row[0] else None


def job_zone(state_home, eff, notes=None):
    """(zone, where from): the index's recorded zone, else the profile's (else the system's), else UTC."""
    z = index_zone(state_home)
    if z is not None:
        if _zone_ok(z):
            return z, "index"
        if notes is not None:
            notes.append("the index records a zone this Mac doesn't know; the profile's is used")
    z = eff.get("timezone")
    if _zone_ok(z):
        return z, "profile"
    return "UTC", "fallback"


def clock(zone, fake_hm=None):
    """Today, the time and the run's stamp in `zone`; under fake models fake_hm replaces the time of day."""
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo(zone))
    hm = fake_hm or now.strftime("%H:%M")
    return {"zone": zone, "today": now.strftime("%Y-%m-%d"), "now_hm": hm, "now_m": _minutes(hm),
            "stamp": now.strftime("%Y%m%d-%H%M%S"), "started": now.isoformat(timespec="seconds")}


def local_now(eff, probes, zone=None):
    """Now, in the zone of the owner's hours: the profile's, else `zone`. Under fake models with the fake HH:MM."""
    from zoneinfo import ZoneInfo
    z = eff.get("timezone")
    now = datetime.now(ZoneInfo(z if _zone_ok(z) else zone or "UTC"))
    m = _minutes(probes.now_hm())
    return now if m is None else now.replace(hour=m // 60, minute=m % 60, second=0, microsecond=0, fold=0)

# ------------------------------------------------------------------ what the person asked for, in run/


def _run_file(eff, name):
    return os.path.join(eff["state_home"], "run", name)


def _keep(eff, name, obj):
    """Writes one of them. run/ is made, 0700, in a state folder that has none yet (no job ran)."""
    try:
        os.mkdir(os.path.join(eff["state_home"], "run"), 0o700)
    except FileExistsError:
        pass
    _write_json(_run_file(eff, name), obj)


def _asked(f):
    """(what the open run/build-now says, when it was asked for): when the file was written, if it doesn't say."""
    try:
        now = json.loads(f.read(JSON_MAX) or b"")
    except (ValueError, RecursionError):
        now = None
    now = now if isinstance(now, dict) else {}
    at = now.get("at")
    return now, at if type(at) in (int, float) and abs(at) < 1e11 else os.fstat(f.fileno()).st_mtime


def _open_build(eff, how="rb"):
    return open(_run_file(eff, BUILD_NOW), how, opener=lambda p, h: os.open(p, h | os.O_NONBLOCK | os.O_NOFOLLOW))


def _renew_build(eff, obj, at=None):
    """Writes run/build-now while it's there and still the one that was asked for then (`at`): into the file itself, so
    one taken away meanwhile never comes back. Whether it was written."""
    try:
        with _open_build(eff, "r+b") as f:
            if _asked(f)[1] != (obj["at"] if at is None else at):
                return False
            f.seek(0)
            f.write(json.dumps(obj, sort_keys=True).encode())
            f.truncate()
        return True
    except OSError:
        return False


def _build(eff, now=None):
    """What run/build-now says while it counts, else None. It ends BUILD_MOST_S after it was asked for, whatever happened
    in between. The first look after that gives it BUILD_LAST_S more, once: a Mac that slept through the days still
    tries. When the clock was set back, the days begin anew. A file that can't be written ends by its first time."""
    now = time.time() if now is None else now
    try:
        with _open_build(eff) as f:
            old, at = _asked(f)
    except OSError:
        try:
            old, at = {}, os.lstat(_run_file(eff, BUILD_NOW)).st_mtime
        except OSError:
            return None
    if now < at - 60:
        new = dict(old, at=now)
        new.pop("last", None)
        _renew_build(eff, new, at)
        return new
    if now - at < BUILD_MOST_S:
        return dict(old, at=at)
    last = old.get("last")
    if last is None:
        new = dict(old, at=at, last=now)
        return new if _renew_build(eff, new) else None
    return dict(old, at=at) if type(last) in (int, float) and 0 <= now - last < BUILD_LAST_S else None


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def pause_until(eff, now=None):
    """When the pause ends (seconds since 1970), None without one. run/pause holds when it was set, its end and its
    length. A clock set back since then would stretch it, so it then lasts its own length from now on. A file that
    can't be read counts for a day after it was written: the person wanted quiet."""
    path, now = _run_file(eff, PAUSE), time.time() if now is None else now
    p = _read_json(path)
    try:
        at, until, length = (float(p[k]) for k in ("at", "until", "length"))
        until = min(until, at + min(length, PAUSE_MAX_S))
        if math.isnan(length) or not math.isfinite(until + at):
            raise ValueError(until)
    except (TypeError, KeyError, ValueError, OverflowError, AttributeError):
        try:
            until = os.lstat(path).st_mtime + 86400
        except OSError:
            return None
        return until if now < until <= now + 86400 else None
    if now < at - 60:
        until = now + min(length, PAUSE_MAX_S)
        try:
            _keep(eff, PAUSE, {"at": now, "until": until, "length": length, "since": p.get("since", at)})
        except OSError:
            pass
    return until if now < until else None


def pause(eff, until, now=None):
    """Pauses hayfind until `until` (seconds since 1970); None ends a pause, and leaves when it began and ended: a job
    that did nothing meanwhile isn't dead (when.paused_lately). Its length is 0, so no change of the clock brings it
    back."""
    now, path = time.time() if now is None else now, _run_file(eff, PAUSE)
    if until is None:
        if pause_until(eff, now) is None:
            return
        try:
            p = _read_json(path)
            at = min(now, float(p.get("since", p["at"])))
        except (TypeError, KeyError, ValueError, OverflowError, AttributeError):
            at = now
        at = at if math.isfinite(at) else now
        try:
            _keep(eff, PAUSE, {"at": at, "until": now, "length": 0})
        except OSError:
            _unlink(path)
    else:
        # One that's made longer, or set again within an hour, goes on from when the first began (paused_lately).
        p, since = _read_json(path), now
        try:
            if pause_until(eff, now) is not None or -60 < now - float(p["until"]) < 3600:
                since = min(now, float(p.get("since", p["at"])))
        except (TypeError, KeyError, ValueError, OverflowError, AttributeError):
            pass
        _keep(eff, PAUSE, {"at": now, "until": until, "length": until - now, "since": since})


def build_now(eff):
    """True while the person wants the first index (or a new model's) built whatever schedule.big says."""
    return _build(eff) is not None


def start_build(eff):
    """`Build it now`: run/build-now, which stays through restarts until the build is done and no file is left
    to read (build_goes_on), its days are over (_build), or stop_build()."""
    _keep(eff, BUILD_NOW, {"at": time.time()})


def stop_build(eff):
    _unlink(_run_file(eff, BUILD_NOW))


def files_left(eff):
    """The files the last runs had no time to read: {"n", "of" (a mark of which ones), "docs" (files in the index),
    "run" (the newest run over every folder)}. None while the index is busy; nothing is left when there is none, or one
    that can't be read."""
    try:
        db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(os.path.join(eff["state_home"], "index.db")),
                             uri=True, timeout=5)
        try:
            row = db.execute("SELECT value FROM meta WHERE key='file:left'").fetchone()
            left = json.loads(row[0]) if row else []
            left = sorted({h for h in left if isinstance(h, str)}) if isinstance(left, list) else []
            return {"n": len(left), "of": hashlib.sha256(" ".join(left).encode()).hexdigest()[:16],
                    "docs": db.execute("SELECT COUNT(*) FROM documents WHERE source='file'").fetchone()[0],
                    "run": db.execute("SELECT COALESCE(MAX(rowid), 0) FROM runs WHERE kind='collect'").fetchone()[0]}
        finally:
            db.close()
    except (sqlite3.Error, ValueError, RecursionError) as e:
        return None if "locked" in str(e) or "busy" in str(e) else {"n": 0, "of": "", "docs": 0, "run": 0}


def build_goes_on(eff, now=None):
    """What run/build-now has to say while files are left to read, else None. It goes on as long as they get fewer or
    the index gets more files (with more left than are noted: as long as they're others). It ends after LEFT_STILL
    runs without any of that, and when its days are over (_build): the light runs go on trying."""
    old, left = _build(eff, now), files_left(eff)
    if old is None:
        return None
    was = old.get("left") if isinstance(old.get("left"), dict) else {}
    if not all(isinstance(was.get(k), t) for k, t in (("n", int), ("of", str), ("docs", int), ("run", int),
                                                      ("still", int))):
        was = None
    if left is None:                                        # busy: not known
        left = was or {"n": 1, "of": "", "docs": 0, "run": 0}
    elif not left["n"]:
        return None
    if was is None or left["n"] < was["n"] or left["docs"] > was["docs"] or \
            left["n"] >= LEFT_MOST and left["of"] != was["of"]:
        return dict(old, left=dict(left, still=0))
    still = was["still"] + (left["run"] != was["run"])
    if still >= LEFT_STILL:
        return None
    return dict(old, left=dict(was, run=left["run"], still=still))


def _coverage(vec_dir, key):
    """The newest coverage.json of a space of `key`, or None."""
    found = []
    try:
        names = os.listdir(vec_dir)
    except OSError:
        names = []
    for name in names:
        if name.startswith(key + "-") and _LOCK8.match(name[len(key) + 1:]):
            path = os.path.join(vec_dir, name, "coverage.json")
            c = _read_json(path)
            if isinstance(c, dict):
                try:
                    found.append((os.path.getmtime(path), c))
                except OSError:
                    pass
    return max(found, key=lambda x: x[0])[1] if found else None


def _since(eff, cov):
    """What the index gained after an embed last counted it (`cov`): (chunks now, new chunks, documents they're in);
    None when it hasn't moved on, or can't be read. New chunks and documents are None for a coverage of 0.1.6."""
    try:
        db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(os.path.join(eff["state_home"], "index.db")),
                             uri=True, timeout=5)
        try:
            row = db.execute("SELECT value FROM meta WHERE key='index_gen'").fetchone()
            if row is None or str(row[0]) == str(cov.get("index_gen")):
                return None
            last = cov.get("last_chunk") if cov else 0
            from hayfind import members                  # the job's shell asks this module often: it stays light
            new = (None, None) if not isinstance(last, int) else db.execute(
                "SELECT COUNT(*), COUNT(DISTINCT %s) FROM chunks WHERE chunk_id > ?" % members.ONE_FILE, (last,)).fetchone()
            return (int(db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]),) + tuple(new)
        finally:
            db.close()
    except sqlite3.Error:
        return None


def waiting(eff, plan):
    """What waits to be embedded: {what, covered, missing, docs, building, unread}. what is "first" (the main space
    has never been whole: `completed` in its coverage), "next" (a new model's space), "new" (new text) or None;
    covered and missing count chunks, docs the documents the missing ones are in (None when that isn't known);
    building is True for "first" alone. unread: there is no index yet."""
    none = {"what": None, "covered": 0, "missing": 0, "docs": 0, "building": False, "unread": False}
    if plan["exact_only"]:
        return none
    vec = os.path.join(eff["state_home"], "vec")
    key = plan["main_model"] if plan["source"] == "tiers" else _key(eff.get("models.embedder"))
    cov = _coverage(vec, key) or {}
    n, missing = (cov.get(k) if isinstance(cov.get(k), int) else 0 for k in ("covered", "missing"))
    docs = cov.get("missing_docs") if cov else 0
    since = _since(eff, cov)
    if since is not None:
        chunks, new, new_docs = since
        rest = cov.get("resting") if isinstance(cov.get("resting"), int) else 0         # those wait no more
        missing = min(chunks, max(missing, chunks - n - rest) if new is None else missing + new)
        docs = None if docs is None or new_docs is None else docs + new_docs
    none["unread"] = bool(plan["first_build"] and since is None and not cov)
    # A space 0.1.6 wrote doesn't say whether it was ever whole: with fewer chunks in it than missing, it wasn't.
    building = plan["first_build"] or (not cov["completed"] if "completed" in cov else n < missing)
    if building and missing:
        return dict(none, what="first", covered=n, missing=missing, docs=docs, building=True)
    if plan["next_model"] != NO_MODEL:
        c = _coverage(vec, plan["next_model"]) or {}
        return dict(none, what="next", covered=c.get("covered") or 0, missing=c.get("missing") or missing + n,
                    docs=docs)
    return dict(none, what="new", covered=n, missing=missing, docs=docs) if missing else none


def big_waits(w):
    """True while a build is wanted: the first index, a new model's, or a first index nobody has read a file for."""
    return w["what"] in ("first", "next") or w["unread"]


def note_waiting(eff, sched, res):
    """Keeps run/waiting.json: since when what waits hasn't moved on under the schedule there is now. It starts again
    when something was embedded, during a pause and with another schedule, so nobody hears of a wait they chose. The
    freshness check reads it (when.missed). It also ends a build-now that has nothing left to build or to read."""
    w = res["waiting"]
    if not big_waits(w) and (res["plan"]["source"] == "tiers" or res["plan"]["exact_only"]):   # else: not known
        if res["reading"]:                                   # only while it's there: the person may have stopped it
            _renew_build(eff, res["reading"])
        else:
            stop_build(eff)
    elif not build_now(eff):                                 # its days are over
        stop_build(eff)
    path, big_new = _run_file(eff, WAITING), list(when(sched))
    old = _read_json(path)
    if w["what"] is None or "off" in big_new:
        return _unlink(path)
    new = {"what": w["what"], "covered": w["covered"], "schedule": big_new + [sched.get("night")],
           "floor": res["readings"]["floor_gib"], "since": time.time(), "told": False}
    if isinstance(old, dict) and all(isinstance(old.get(k), (int, float)) for k in ("covered", "since")) and \
            not res["readings"]["paused"] and w["covered"] <= old["covered"] and old["since"] <= new["since"] and \
            all(old.get(k) == new[k] for k in ("what", "schedule")):
        new.update({k: old.get(k) for k in ("since", "told")})      # covered: the lowest, so later text counts again
    if new != old:
        try:
            _keep(eff, WAITING, new)
        except OSError:
            pass

# ------------------------------------------------------------------ one tick


def floor_gib(keys, peak, exact_only=False):
    """(GiB a heavy tick needs free, note): the largest measured indexing peak among the models a heavy tick may
    load (models_plan's heavy_keys: main, the new space, the challenger) plus HEAVY_MARGIN_GIB; the margin alone
    on tier 0, where no model loads; (None, why) when one of them has no measured peak."""
    if exact_only:
        return HEAVY_MARGIN_GIB, "exact search only: no model, the margin alone"
    keys = [k for i, k in enumerate(keys or []) if k and k not in (keys or [])[:i]]
    if not keys:
        return None, "no embedder in the profile"
    peaks = []
    for k in keys:
        p = peak(k)
        if p is None:
            return None, "no measured indexing peak for %s" % k
        peaks.append((p, k))
    p, k = max(peaks)
    return p + HEAVY_MARGIN_GIB, "%s %.1f + %.0f" % (k, p, HEAVY_MARGIN_GIB)


def quick_look(eff, probes, sched, now, asker=None):
    """The readings that can change under a running step (stop_cause): everything but the memory and the models."""
    return {"on_battery": probes.on_battery(), "idle_s": probes.idle_s(), "thermal": probes.thermal(),
            "pressure": probes.pressure(), "low_power": probes.low_power(), "local_hm": now.strftime("%H:%M"),
            "night_left": night_left(sched.get("night") or "01:00-06:00", now),
            "paused": pause_until(eff) is not None, "build_now": build_now(eff),
            "asker": asker is None or _pid_alive(asker)}


def tick(eff, probes, env, manual=False, during_heavy=False, prof=None, run_now=False):
    """Everything `decide` prints: the decision, the clock in the index's zone, the budgets, what the GPU steps
    work on and a log line. `prof` is the loaded profile tiers.select reads (loaded here when not given)."""
    zone, _src = job_zone(eff["state_home"], eff, probes.notes)
    fake_hm = probes.now_hm()
    clk = clock(zone, fake_hm)
    vec_dir = os.path.join(eff["state_home"], "vec")
    if prof is None:
        try:
            prof = config.load(env=env)
        except config.ProfileError:
            prof = None
    sched = schedule_settings(eff, prof)
    sel = probes.selection(prof, vec_dir) if prof is not None else None
    plan = models_plan(eff, sel, vec_dir)
    floor, note = floor_gib(plan["heavy_keys"], probes.peak_gib, plan["exact_only"])
    wait = waiting(eff, plan)
    now = local_now(eff, probes, zone)
    snap = quick_look(eff, probes, sched, now)
    snap.update({"free_gib": probes.free_gib(), "floor_gib": floor, "floor_note": note,
                 "search": probes.search(gpu_dir(env, eff)), "building": wait["building"]})
    reading = build_goes_on(eff) if snap["build_now"] and not big_waits(wait) else None
    if not big_waits(wait) and not reading:
        snap["build_now"] = False                # nothing left to build or to read: the schedule alone decides
    d = decide(sched, snap, manual=manual, during_heavy=during_heavy, run_now=run_now)
    budget = dict(HEAVY if d["state"] == "heavy" else LIGHT, rederive_minutes=REDERIVE["minutes"])
    new_at_night = when(sched)[1] == "night" and d["gpu"] and d["embed_main"] and not (run_now or big_waits(wait))
    if d["reason"] == "night" or new_at_night:
        budget = {k: min(v, snap["night_left"]) for k, v in budget.items()}
    detail = describe(snap)
    if plan["exact_only"]:
        detail += ", exact search only"
    else:
        detail += ", main %s%s" % (plan["main_model"], " (first build: heavy ticks only)" if plan["first_build"] else "")
        if plan["next_model"] != NO_MODEL:
            detail += ", next %s (heavy ticks only)" % plan["next_model"]
    notes = [n for i, n in enumerate(probes.notes) if n not in probes.notes[:i]]
    if notes:
        detail += "; " + _ascii("; ".join(notes))
    out = dict(d)
    out.update(clk)
    out.update({"embed_minutes": budget["embed_minutes"], "wait_gpu": budget["wait_gpu"],
                "daily_after_m": _minutes(DAILY_AFTER), "waiting": wait, "reading": reading,
                "detail": detail, "readings": snap, "schedule": sched,
                "main_model": plan["main_model"], "next_model": plan["next_model"],
                "first_build": int(plan["first_build"]), "gpu": int(d["gpu"]),
                "embed_main": int(d["embed_main"]), "only_off": int(d["only_off"]), "local_now": now.isoformat(),
                "rederive_minutes": budget["rederive_minutes"], "rederive_limit": REDERIVE["limit"],
                "plan": plan,
                "main_text": "first" if wait["building"] else "new"})
    return out


def shell_lines(res):
    """`decide`'s output: SHELL_KEYS as name=value lines, printable ASCII only."""
    return "".join("%s=%s\n" % (k, _ascii(res[k])) for k in SHELL_KEYS)

# ------------------------------------------------------------------ watching a heavy step


def _user_back(probes, idle_min_s):
    """watch()'s question when the user's return is all that ends a step."""
    def ask():
        idle = probes.idle_s()
        return ("user_returned" if idle is not None and idle < min(RETURN_S, idle_min_s) else None), idle
    return ask


def _term(pid):
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


def watch(pid, mark, probes, gdir, idle_min_s, poll_s=WATCH_POLL_S, sleep=time.sleep, alive=_pid_alive,
          now=time.time, ask=None, term=False, end=_term):
    """While process `pid` runs (a GPU step, the GPU lock's holder once it has the lock): `ask()` gives (why it has to
    end or None, the idle time) at every look; without it that is the user's return (idle under RETURN_S, or under
    idle_min_s if that is smaller). The first reason goes into `mark`, and the step is asked to yield through
    yield.request, again whenever it took the lock after the last ask (a request older than its start is spent). A step
    that doesn't hold the lock can't hear that: with `term` (it never takes the lock), or for any reason but the user's
    return, it gets a TERM instead, which ends one still waiting for the GPU before a model loads. One that yielded has
    LEAVE_LOOKS looks to write its records and go. Removes its own request at the end. Returns True when the step had to end.

    The job ends the watcher with a TERM as soon as the step exits, and `main`'s handler raises SystemExit, so
    SIGTERM is held back (_hold_term) everywhere but the sleep between looks: one that arrives while the request is
    written or taken back is delivered once that is done, and still ends the watcher."""
    if ask is None:
        if idle_min_s <= 0:
            return False
        ask = _user_back(probes, idle_min_s)
    req = os.path.join(gdir, "yield.request")
    asked_at = None
    why, ended, alone = None, False, 0
    mask = _hold_term()
    try:
        while alive(pid):
            said, idle = ask()
            if said:
                if why is None:
                    why = said
                    _write_json(mark, {"pid": pid, "idle_s": idle, "at": now(), "reason": why})
                o = gpu_owner(gdir)
                if (not o or o.get("pid") != pid) and (term or why != "user_returned") and not ended:
                    alone += 1
                    if asked_at is None or alone > LEAVE_LOOKS:
                        ended = True
                        end(pid)
                if o and o.get("pid") == pid:
                    try:
                        started = float(o.get("started_epoch") or 0)
                    except (TypeError, ValueError):
                        started = 0.0
                    if asked_at is None or asked_at <= started:
                        asked_at = max(now(), started + 1e-3)
                        _write_json(req, {"pid": os.getpid(), "role": "scheduler", "at": asked_at, "for_pid": pid,
                                          "ts": datetime.now().astimezone().isoformat(timespec="seconds")})
            _let_term(mask)                      # a TERM held since the last look ends the watcher here
            try:
                sleep(poll_s)
            finally:
                _hold_term()
    finally:
        _hold_term()                             # held again even when the TERM came in the sleep
        try:
            r = _read_json(req)
            if isinstance(r, dict) and r.get("pid") == os.getpid():
                try:
                    os.unlink(req)
                except OSError:
                    pass
        finally:
            _let_term(mask)                      # a TERM held meanwhile ends the watcher now, its request gone
    return why is not None


def _hold_term():
    """Block SIGTERM in this thread; return the mask to restore with _let_term (None where it can't be blocked)."""
    try:
        return signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    except (AttributeError, OSError, ValueError):
        return None


def _let_term(mask):
    """Restore the mask _hold_term returned. A TERM that arrived meanwhile is delivered as it returns
    (pthread_sigmask checks for signals), so a handler that raises raises here."""
    if mask is not None:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)

# ------------------------------------------------------------------ the command line


def _still(eff, prof, probes, env, kind, asker, manual=False, text=None):
    """watch()'s question for a step of the job: stop_cause on fresh readings, the time included, so it holds after
    the Mac slept and after its clock was changed. The profile is read again when its file changed: `off` or other
    hours count at once. One that can't be read by then changes nothing."""
    held = {"eff": eff, "sched": schedule_settings(eff, prof), "stamp": None}

    def stamp():
        try:
            s = os.stat(prof.source or config.place(env=env)[0])
            return s.st_mtime_ns, s.st_ino, s.st_size
        except OSError:
            return None

    held["stamp"] = stamp()

    def ask():
        at = stamp()
        if at != held["stamp"]:
            try:
                p = config.load(env=env)
                e = config.effective(p, env=env)
                held.update(stamp=at, eff=e, sched=schedule_settings(e, p))
            except config.ProfileError:
                pass
        e, sched = held["eff"], held["sched"]
        snap = quick_look(e, probes, sched, local_now(e, probes), asker)
        return stop_cause(sched, snap, kind, asker is not None, manual, text), snap["idle_s"]
    return ask


def job_loaded(eff):
    """Whether this account's index job is in launchd; None where that can't be asked: another state folder."""
    try:
        from hayfind import client, labels
        if not client.is_real_home():
            return None
        return client.agent_info(labels.label("index", eff["launchd.label_prefix"])) is not None
    except Exception:                            # noqa: BLE001 - no launchd here, a bad prefix: nothing to say
        return None


def start_run(eff):
    """Starts a run of the index job: the job itself when launchd has it (it holds the permission to read protected
    folders), else its script. One that is running already is left alone."""
    if job_loaded(eff):
        from hayfind import client, labels
        client.launchctl("kickstart", "gui/%d/%s" % (os.getuid(), labels.label("index", eff["launchd.label_prefix"])))
        return
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "libexec", "run_job.sh")
    subprocess.Popen(["/bin/bash", script], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def cmd_schedule(a):
    from hayfind import when as W
    return W.schedule(a)


def cmd_schedule_set(a):
    from hayfind import when as W
    return W.schedule_set(a)


def cmd_pause(a):
    from hayfind import when as W
    return W.pause(a)


def cmd_run_now(a):
    from hayfind import when as W
    return W.run_now(a)


def _on_term(_signum, _frame):
    raise SystemExit(EXIT_OK)


def main(argv=None, env=None):
    env = dict(os.environ) if env is None else env
    ap = argparse.ArgumentParser(prog="scheduler.py", description="What the job does on this tick.")
    sub = ap.add_subparsers(dest="cmd")
    d = sub.add_parser("decide", help="the tick's decision, one name=value per line")
    d.add_argument("--manual", action="store_true", help="a manual run: never defer")
    d.add_argument("--during-heavy", action="store_true", help="a heavy run asks whether it may go on")
    d.add_argument("--run-now", type=int, metavar="PID", help="`hayfind run now`, process PID, asked for this run")
    d.add_argument("--json", action="store_true", help="everything, readings included, as JSON")
    w = sub.add_parser("watch", help="end a step when the schedule no longer allows it")
    w.add_argument("--kind", choices=("heavy", "light"), default="heavy", help="the tick's state")
    w.add_argument("--run-now", type=int, metavar="PID", help="as for decide; the step ends with that process")
    w.add_argument("--manual", action="store_true", help="a manual run: only a pause, heat and memory pressure end it")
    w.add_argument("--text", choices=("first", "new"), help="the step embeds the main space's text: decide's main_text")
    w.add_argument("--term", action="store_true", help="the step never takes the GPU lock: end it with a TERM")
    w.add_argument("--pid", type=int, required=True)
    w.add_argument("--mark", required=True, help="written with the reason once the step has to end")
    w.add_argument("--poll", type=float, default=WATCH_POLL_S)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code not in (0, None) else EXIT_OK
    if not a.cmd:
        ap.print_usage(sys.stderr)
        return EXIT_USAGE
    try:
        prof = config.load(env=env)
        eff = config.effective(prof, env=env)
    except config.ProfileError as e:
        sys.stderr.write("scheduler: the profile can't be used: %s\n" % e)
        return config.EXIT_INVALID
    probes = Probes(env)
    try:
        gdir = gpu_dir(env, eff)
    except RuntimeError as e:
        sys.stderr.write("scheduler: %s\n" % e)
        return EXIT_USAGE
    if a.cmd == "decide":
        res = tick(eff, probes, env, manual=a.manual, during_heavy=a.during_heavy, prof=prof,
                   run_now=a.run_now is not None)
        if a.run_now is not None and not _pid_alive(a.run_now):
            res.update(state="defer", reason="stopped", code=EXIT_OK, gpu=0, embed_main=0)
        elif not a.during_heavy and not a.json:              # the job's own question; --json only looks
            note_waiting(eff, res["schedule"], res)
        sys.stdout.write(json.dumps(res, indent=1, sort_keys=True) + "\n" if a.json else shell_lines(res))
        return res["code"]
    if a.pid <= 1 or a.poll <= 0:
        sys.stderr.write("scheduler: watch needs a process id and a positive poll\n")
        return EXIT_USAGE
    signal.signal(signal.SIGTERM, _on_term)
    ask = _still(eff, prof, probes, env, a.kind, a.run_now, a.manual, a.text)
    if watch(a.pid, os.path.abspath(a.mark), probes, gdir, 0, poll_s=a.poll, ask=ask, term=a.term):
        sys.stderr.write("scheduler: process %d had to end (%s): asked it to\n"
                         % (a.pid, (_read_json(a.mark) or {}).get("reason")))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
