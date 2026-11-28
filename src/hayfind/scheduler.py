"""scheduler.py - what the job does on this tick: defer, yield, light or heavy (docs/contracts.md 4.4).

launchd starts the job every TICK_S seconds (StartInterval 900). A LaunchAgent has no idle or power key, so the
job gates itself: before any step, libexec/job_steps.sh asks decide() what this Mac can take now, from what
Apple's own tools say, and runs only that:

  defer   nothing runs: schedule.policy "off", on battery (unless schedule.light_on_battery), quiet hours, a
          thermal state above schedule.thermal_max, or memory pressure above schedule.pressure_max
  yield   a search holds or is waiting for the GPU: the steps that don't use it run, the GPU steps wait (75)
  light   collect and the main space's incremental embedding for up to LIGHT["embed_minutes"] minutes, at
          background priority. Never a first build (main_model's space neither recorded nor complete yet) and
          never a new space: `embed run --model main` builds the space searches use only.
  heavy   the same at normal priority with `embed run --model main` for up to HEAVY["embed_minutes"] minutes (the
          first build, a backlog), then `--model next` in the time left when a new space is being built beside
          main (next_model), the re-derive queue, then the challenger and replay; only when on power (unless
          schedule.heavy_needs_ac is false), idle for schedule.idle_min_s, thermal nominal, memory pressure
          normal, and free memory above the measured indexing peak (tiers.index_peak_gib) of every model a heavy
          tick loads (main, the new space, the challenger) plus
          HEAVY_MARGIN_GIB. A peak nobody measured keeps the tick light, and says so. On tier 0 (exact search, no
          embedder) no model loads: the floor is the margin, and no GPU step runs on any tick.

The order, first match wins: the policy ("off", or a name this module doesn't know: defer); battery (defer, 76,
unless light_on_battery); quiet hours, heat above schedule.thermal_max, memory pressure above
schedule.pressure_max (defer); a search (yield, 75); policy "light" (light); then heavy if every heavy condition
holds, else light naming the first that doesn't. thermal_max and pressure_max only decide whether the job runs at
all; heavy work always needs nominal and normal. A manual run (run/manual-run) overrides the policy, the battery
and quiet hours (it runs light), but not heat or memory pressure: then it runs light without the GPU (gpu=0,
reason manual_thermal or manual_pressure), so collect still runs and no model loads. A reading that failed never
defers on its own; it only keeps a tick from going heavy (and a failed power reading counts as on power, as the
engine always took it).

Which models: hayfind.tiers.select(profile, <state>/vec) (imported only when a tick runs) names the space searches
use (main: the recorded one, which embed records as soon as it holds vectors), the profile's new embedder while it
is built beside it (next) and the challenger. Without tiers, the profile's models.embedder and models.challenger,
and no next. A first build is a main space neither recorded (main_from "record") nor complete (a coverage.json of
the main model's with covered > 0 and missing 0). select runs without the rows' locks here (stdlib, no models
import), so a row a later core changes under the same key and dtype is not seen as a next.

A heavy run stops when the user comes back: watch() asks the running GPU step to yield through the GPU lock's
yield.request (the step commits, unloads and exits 75 within one batch), and the job records 77, user returned,
and starts no more heavy work; the next tick decides again. Between heavy steps the job asks decide() again with
during_heavy, which answers 77 once there was input within idle_min_s.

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
HAYFIND_FAKE_PEAK_GIB (every embedder's peak; "none" for unknown), HAYFIND_FAKE_SEARCH ("1" or "0") and
HAYFIND_FAKE_NOW (HH:MM). Each may instead name a file that holds the value (an absolute path), so a test can
change it under a running job. A probe with no fake runs its tool only as a stand-in (_HAYFIND_IOREG,
_HAYFIND_PMSET, _HAYFIND_SYSCTL; /usr/bin/false when unnamed, not absolute or the real tool), so a test never
reads this Mac's own state.

    scheduler.py decide [--manual] [--during-heavy] [--json]   the tick's decision, one name=value per line
    scheduler.py watch --pid PID --mark FILE [--poll S]         ends a heavy step when the user comes back

stdlib only; runs on /usr/bin/python3 3.9 (the job's protected side) and on the venv. Importing it does no I/O.
"""
from __future__ import annotations

import argparse
import errno
import fcntl
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime

from hayfind import config

# ------------------------------------------------------------------ what the job runs, and when

TICK_S = 900                     # launchd's StartInterval for the job's agent
# What the job's agent must and must not say (setup renders it; libexec/run_job.sh's header explains each).
AGENT_KEYS = {"StartInterval": TICK_S, "RunAtLoad": False}
AGENT_ABSENT_KEYS = ("StartCalendarInterval", "KeepAlive", "ProcessType", "Nice", "LowPriorityIO")
DAILY_AFTER = "03:00"            # the daily steps run on the first heavy tick after this, in the index's zone
LIGHT = {"embed_minutes": 10, "wait_gpu": 2}         # embed's --max-minutes and --wait-gpu (minutes)
HEAVY = {"embed_minutes": 60, "wait_gpu": 20}
REDERIVE = {"minutes": 20, "limit": 500}            # a heavy tick's re-derive apply: its deadline and --limit
HEAVY_MARGIN_GIB = 4.0           # free memory a heavy tick needs above the embedders' measured indexing peak
RETURN_S = 30                    # during a heavy step: the user is back once idle drops below this (or idle_min_s)
WATCH_POLL_S = 10.0
SEARCH_FRESH_S = 120             # a live server's yield.request this recent: a search is waiting for the GPU
TOOL_TIMEOUT_S = 10

STATES = ("defer", "yield", "light", "heavy")
POLICIES = ("idle", "light", "off")
EXIT_OK, EXIT_USAGE, EXIT_GPU_BUSY = 0, 2, 5
EXIT_YIELDED, EXIT_ON_BATTERY, EXIT_USER_RETURNED = 75, 76, 77
DEFERRED = (EXIT_GPU_BUSY, EXIT_YIELDED, EXIT_ON_BATTERY, EXIT_USER_RETURNED)
UNKNOWN = "unknown"
THERMAL = config.THERMAL         # nominal, fair, serious, critical
PRESSURE = config.PRESSURE       # normal, warn, critical

FALSE = "/usr/bin/false"
TOOLS = {"ioreg": "/usr/sbin/ioreg", "pmset": "/usr/bin/pmset", "sysctl": "/usr/sbin/sysctl"}
STAND_INS = {"ioreg": "_HAYFIND_IOREG", "pmset": "_HAYFIND_PMSET", "sysctl": "_HAYFIND_SYSCTL"}
FAKES = ("HAYFIND_FAKE_IDLE", "HAYFIND_FAKE_BATTERY", "HAYFIND_FAKE_THERMAL", "HAYFIND_FAKE_PRESSURE",
         "HAYFIND_FAKE_FREE_GIB", "HAYFIND_FAKE_PEAK_GIB", "HAYFIND_FAKE_SEARCH", "HAYFIND_FAKE_NOW")
# The lines `decide` prints, in this order; job_steps.sh reads them by name.
SHELL_KEYS = ("state", "code", "reason", "zone", "today", "now_hm", "now_m", "stamp", "started", "embed_minutes",
              "wait_gpu", "daily_after_m", "detail", "main_model", "first_build", "gpu", "rederive_until",
              "rederive_limit", "next_model")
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

# ------------------------------------------------------------------ the decision


def schedule_settings(eff):
    """The profile's schedule block from config.effective(), each value in the shape the schema gives it (a value
    of another shape falls back to its default)."""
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
    return s


def _above(state, limit, order):
    return state in order and limit in order and order.index(state) > order.index(limit)


def _why_not_heavy(sched, snap, during_heavy):
    """(reason, code during a heavy run) of the first heavy condition that doesn't hold, else None."""
    if snap.get("on_battery") is True and sched["heavy_needs_ac"]:
        return "battery", EXIT_ON_BATTERY
    need = sched["idle_min_s"]
    if need > 0:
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


def decide(sched, snap, manual=False, during_heavy=False):
    """{state, code, reason, gpu} for one tick (the order in the module doc). `snap` holds the readings:
    on_battery (True, False or None), idle_s, thermal, pressure, free_gib and floor_gib (None when unknown), search
    (bool) and local_hm (HH:MM in the profile's zone, for quiet hours). during_heavy: a heavy run asks whether it
    may go on; what keeps it from heavy work is then its stop code (77 user returned, 76 battery). gpu: whether
    the tick's GPU steps may run (False when deferred, yielding, or a manual run held back by heat or pressure)."""
    def out(state, reason, code=EXIT_OK, gpu=None):
        return {"state": state, "code": code, "reason": reason,
                "gpu": state in ("light", "heavy") if gpu is None else gpu}

    policy = sched["policy"]
    blocked = None
    if policy not in POLICIES:
        blocked = ("unknown_policy", EXIT_OK)
    elif policy == "off":
        blocked = ("policy_off", EXIT_OK)
    elif snap.get("on_battery") is True and not sched["light_on_battery"]:
        blocked = ("battery", EXIT_ON_BATTERY)
    elif in_quiet_hours(sched["quiet_hours"], snap.get("local_hm")):
        blocked = ("quiet_hours", EXIT_OK)
    elif _above(snap.get("thermal"), sched["thermal_max"], THERMAL):
        blocked = ("thermal", EXIT_OK)
    elif _above(snap.get("pressure"), sched["pressure_max"], PRESSURE):
        blocked = ("pressure", EXIT_OK)
    if blocked:
        if manual and not during_heavy:
            if _above(snap.get("thermal"), sched["thermal_max"], THERMAL):
                return out("light", "manual_thermal", gpu=False)
            if _above(snap.get("pressure"), sched["pressure_max"], PRESSURE):
                return out("light", "manual_pressure", gpu=False)
            return out("light", "manual")
        return out("defer", blocked[0], blocked[1])
    if snap.get("search"):
        return out("yield", "search", EXIT_YIELDED)
    if policy == "light":
        return out("light", "policy_light")
    why = _why_not_heavy(sched, snap, during_heavy)
    if why:
        return out("light", why[0], why[1] if during_heavy else EXIT_OK)
    return out("heavy", "idle")


def describe(snap):
    """One line of what the tools said, for the job log."""
    def gib(v):
        return "?" if v is None else "%.1f" % v
    idle = snap.get("idle_s")
    power = {True: "battery", False: "AC", None: "power unknown"}.get(snap.get("on_battery"), "power unknown")
    parts = ["idle %s s" % ("?" if idle is None else int(idle)), power, "thermal %s" % snap.get("thermal"),
             "pressure %s" % snap.get("pressure"),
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
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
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


def _until(hhmm, minutes):
    """HH:MM `minutes` after hhmm, kept to the same day (23:59 at the latest)."""
    m = _minutes(hhmm)
    m = min((0 if m is None else m) + int(minutes), 23 * 60 + 59)
    return "%02d:%02d" % divmod(m, 60)


def tick(eff, probes, env, manual=False, during_heavy=False, prof=None):
    """Everything `decide` prints: the decision, the clock in the index's zone, the budgets, what the GPU steps
    work on and a log line. `prof` is the loaded profile tiers.select reads (loaded here when not given)."""
    sched = schedule_settings(eff)
    zone, _src = job_zone(eff["state_home"], eff, probes.notes)
    fake_hm = probes.now_hm()
    clk = clock(zone, fake_hm)
    local_zone = eff.get("timezone") if _zone_ok(eff.get("timezone")) else zone
    local_hm = fake_hm or clock(local_zone)["now_hm"]
    vec_dir = os.path.join(eff["state_home"], "vec")
    if prof is None:
        try:
            prof = config.load(env=env)
        except config.ProfileError:
            prof = None
    sel = probes.selection(prof, vec_dir) if prof is not None else None
    plan = models_plan(eff, sel, vec_dir)
    floor, note = floor_gib(plan["heavy_keys"], probes.peak_gib, plan["exact_only"])
    snap = {"on_battery": probes.on_battery(), "idle_s": probes.idle_s(), "thermal": probes.thermal(),
            "pressure": probes.pressure(), "free_gib": probes.free_gib(), "floor_gib": floor, "floor_note": note,
            "search": probes.search(gpu_dir(env, eff)), "local_hm": local_hm}
    d = decide(sched, snap, manual=manual, during_heavy=during_heavy)
    budget = HEAVY if d["state"] == "heavy" else LIGHT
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
                "daily_after_m": _minutes(DAILY_AFTER), "detail": detail, "readings": snap, "schedule": sched,
                "main_model": plan["main_model"], "next_model": plan["next_model"],
                "first_build": int(plan["first_build"]), "gpu": int(d["gpu"]),
                "rederive_until": _until(local_hm, REDERIVE["minutes"]), "rederive_limit": REDERIVE["limit"],
                "plan": plan})
    return out


def shell_lines(res):
    """`decide`'s output: SHELL_KEYS as name=value lines, printable ASCII only."""
    return "".join("%s=%s\n" % (k, _ascii(res[k])) for k in SHELL_KEYS)

# ------------------------------------------------------------------ watching a heavy step


def watch(pid, mark, probes, gdir, idle_min_s, poll_s=WATCH_POLL_S, sleep=time.sleep, alive=_pid_alive,
          now=time.time):
    """While process `pid` (a heavy GPU step, the GPU lock's holder once it has the lock) runs: once the user is
    back (idle under RETURN_S, or under idle_min_s if that is smaller), write `mark` and ask the step to yield
    through yield.request, again whenever it took the lock after the last ask (a request older than its start is
    spent). Removes its own request at the end. Returns True when the user came back.

    The job ends the watcher with a TERM as soon as the step exits, and `main`'s handler raises SystemExit, so
    SIGTERM is held back (_hold_term) everywhere but the sleep between looks: one that arrives while the request is
    written or taken back is delivered once that is done, and still ends the watcher."""
    if idle_min_s <= 0:
        return False
    threshold = min(RETURN_S, idle_min_s)
    req = os.path.join(gdir, "yield.request")
    asked_at = None
    back = False
    mask = _hold_term()
    try:
        while alive(pid):
            idle = probes.idle_s()
            if idle is not None and idle < threshold:
                if not back:
                    back = True
                    _write_json(mark, {"pid": pid, "idle_s": idle, "at": now()})
                o = gpu_owner(gdir)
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
    return back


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


def _on_term(_signum, _frame):
    raise SystemExit(EXIT_OK)


def main(argv=None, env=None):
    env = dict(os.environ) if env is None else env
    ap = argparse.ArgumentParser(prog="scheduler.py", description="What the job does on this tick.")
    sub = ap.add_subparsers(dest="cmd")
    d = sub.add_parser("decide", help="the tick's decision, one name=value per line")
    d.add_argument("--manual", action="store_true", help="a manual run: never defer")
    d.add_argument("--during-heavy", action="store_true", help="a heavy run asks whether it may go on")
    d.add_argument("--json", action="store_true", help="everything, readings included, as JSON")
    w = sub.add_parser("watch", help="end a heavy step when the user comes back")
    w.add_argument("--pid", type=int, required=True)
    w.add_argument("--mark", required=True, help="written once the user is back")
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
        res = tick(eff, probes, env, manual=a.manual, during_heavy=a.during_heavy, prof=prof)
        sys.stdout.write(json.dumps(res, indent=1, sort_keys=True) + "\n" if a.json else shell_lines(res))
        return res["code"]
    if a.pid <= 1 or a.poll <= 0:
        sys.stderr.write("scheduler: watch needs a process id and a positive poll\n")
        return EXIT_USAGE
    signal.signal(signal.SIGTERM, _on_term)
    sched = schedule_settings(eff)
    back = watch(a.pid, os.path.abspath(a.mark), probes, gdir, sched["idle_min_s"], poll_s=a.poll)
    if back:
        sys.stderr.write("scheduler: the user came back while process %d ran heavy work: asked it to yield\n" % a.pid)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
