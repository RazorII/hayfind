"""when.py: when hayfind works, in words. What scheduler.py decides, a person reads and changes here.

    look()                         one reading of the Mac, the schedule and what waits; the functions below take it
    now(look)                      why nothing runs, or what runs: {"code", "text"}. status prints it (VIEW-2)
    lines(look)                    the schedule's lines of `hayfind schedule` and `hayfind config` (VIEW-1)
    new_files(look)                when a folder added now is read: the end of "~/Projects is read ..."
    changes(old, new)              one sentence for every setting that differs (the plan and `schedule set`)
    refusal(look)                  why `run now` can't go ahead, else None
    no_model(look), build_now()    the sentence when there is no model to build with; `Build it now`, or that sentence
    sleep_note()                   the warning for work at night on a Mac that goes to sleep, else None
    check_clash, check_length, check_used_night     what profile_store.CHECKS asks before a schedule is written
    missed()                       (subject, body) of the alert about work that waits too long, else None

The commands' bodies are called through scheduler.cmd_*. `hayfind-run when missed` is the freshness check's question.
stdlib only, 3.9, and nothing here opens a model.
"""
from __future__ import annotations

import collections
import copy
import json
import os
import re
import shlex
import sqlite3
import sys
import time
import urllib.parse
from datetime import datetime

from hayfind import config
from hayfind import scheduler as SC

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
RUN_NOW = "run-now"                       # in run/: {pid, at} of `hayfind run now`; run_job.sh takes it
RUN_NOW_WAIT_S = 60                       # `run now` gives up when no run took its request for this long
LOOK_S = 1.0
MISSED_S = 48 * 3600                      # without night hours: how long work waits before the owner hears of it
STALE_S = 30 * 3600                       # freshness_check.sh's MAX_AGE_H: with no run for that long it alerts itself
WIDTH = 20                                # VIEW-1's label column

PAUSED = "paused until %s. `hayfind pause off` goes on"
OFF = "off: hayfind schedule set big=idle new=now --apply turns indexing back on"
BUILDING = "building the first index now, %d %% done"
POWER, LOW_POWER, HOT = "waiting for power", "waiting: Low Power Mode is on", "waiting: the Mac is hot"
MEMORY = "waiting for memory: needs %s GB free, %s GB is free now"
AWAY = "waiting until you're away from the Mac"
NIGHT = "waiting until %s, when the night hours start"
QUIET = "quiet hours until %s"
UP_TO_DATE = "up to date"
CLASH_NOW = ("nothing runs: your quiet hours (%s) cover all of your night hours (%s). hayfind schedule set "
             "night=FROM-TO --apply changes them")
NEVER_NOW = ("%s can be found by their exact words only, because big jobs are set to never. hayfind schedule set "
             "big=idle --apply changes that")
NEVER_NEXT = ("the new search model isn't used yet, because big jobs are set to never. hayfind schedule set "
              "big=idle --apply changes that")
NO_JOB = "nothing runs: the index job isn't loaded. hayfind setup --load all loads it"
INDEXING = "indexing now"
BUILDING_NEXT = "building the index of the new search model now"
SHORT = "waiting: the Mac is short of memory"
SOON = "the next run starts within 15 minutes"
CANT_TELL = "waiting: hayfind can't tell %s"
UNKNOWNS = {"idle_unknown": "whether you're away from the Mac", "thermal_unknown": "how hot the Mac is",
            "pressure_unknown": "how much memory is free", "memory_unknown": "how much memory is free",
            "floor_unknown": "how much memory the search model needs"}

AS_IN_016 = ("as set in hayfind 0.1.6 after going back (%s). `hayfind schedule set` switches to the new settings")
EQUAL = "From and until are the same time. Choose two different ones."
LENGTH = "The night hours need at least 30 minutes. Choose an earlier start or a later end."
CLASH = ("These quiet hours cover all of your night hours (%s), so big jobs would never run. Choose shorter quiet "
         "hours, or change the night hours first: hayfind schedule set night=FROM-TO --apply")
CLASH_NIGHT = "Your quiet hours are %s, and hayfind never works in those. Choose other night hours."
SLEEPS = ("This Mac goes to sleep after %d minutes on power, and hayfind never wakes it, so work at night may not get "
          "done. Turn on \"Prevent automatic sleeping on power adapter when the display is off\" in System Settings, or "
          "choose \"when you're away\".")
LID = "A closed MacBook sleeps whatever this is set to."
NOT_PAUSED = "hayfind isn't paused."
PAUSE_LONG = "A pause lasts a year at most, which is %dh."
PAUSE_SET = "Paused until %s. Searches keep working. `hayfind pause off` goes on now."
NO_MODEL = ("There is no search model on this Mac yet, so there is nothing to build. `hayfind setup --yes` downloads it and "
            "keeps your settings. Exact search works without it.")
NO_MODEL_SET = ("hayfind is set to exact search only, so there is nothing to build. For search by meaning too: `hayfind "
                "profile set-tier auto` chooses a model for this Mac, then `hayfind setup --yes` downloads it.")
GOING = "Indexing now. Ctrl-C stops it; the next run goes on from there."
NOT_NOW = "Not now: %s."
NOT_NOW_PAUSED = "hayfind is paused until %s, and `hayfind pause off` ends that"
NOT_NOW_HOT = "the Mac is hot"
NOT_NOW_MEMORY = "the Mac is short of memory: it needs %s GB free, %s GB is free now"
NOT_NOW_SHORT = "the Mac is short of memory"
NO_START = ("The index job didn't start. `hayfind doctor` says what is wrong, and the job's messages are in "
            "~/Library/Logs/hayfind.")
AFTER_THIS = "Another run is going on. This one starts when it ends."

TWICE = "%s is given twice. Give it once."
# What each setting takes, for `schedule set`.
VALUES = {"big": "big is idle, night or never", "new": "new is now, idle or night",
          "night": "night is two times, such as 23:00-07:00", "battery": "battery is on or off",
          "quiet": "quiet is two times, such as 22:00-07:00, or none"}

ASLEEP, IN_USE = "The Mac was asleep", "The Mac was in use"
REASONS = {"battery": "The Mac was on battery", "low_power": "Low Power Mode was on",
           "user_active": IN_USE, "user_returned": IN_USE, "thermal": "The Mac was too hot",
           "thermal_not_nominal": "The Mac was too hot", "memory": "memory", "pressure": "memory",
           "pressure_not_normal": "memory"}
NO_MEMORY = "Not enough memory was free: it needs %s GB"
QUIET_COVERS = "Your quiet hours cover the night hours"
SAYS_MORE = "`hayfind status` says more."
# Alerts: notify puts "hayfind: " before the subject.
MISSED_NIGHTS = ("the first index didn't run in the last two nights (%s)",
                 SAYS_MORE + " To change the hours: hayfind schedule set night=23:00-07:00 --apply")
MISSED_FIRST = ("the first index hasn't moved on for two days", SAYS_MORE + " To do it now: hayfind run now")
MISSED_NEW = ("new text has waited two days before it can be found by meaning",
              "Its exact words can be found already. " + SAYS_MORE)
MISSED_NEXT = ("the index of the new search model hasn't moved on for two days",
               SAYS_MORE + " To do it now: hayfind run now")

# ------------------------------------------------------------------ words


def hours(spec):
    """01:00-06:00 as "01:00 to 06:00"."""
    return "%s to %s" % tuple(spec.split("-", 1))


def moment(t, now):
    """A time to come: 15:40 today, "tomorrow, 06:00", "25 December, 06:00", and with its year when that isn't this
    one: "5 January 2027, 06:00". `now` gives the zone."""
    t = datetime.fromtimestamp(t, now.tzinfo) if isinstance(t, (int, float)) else t.astimezone(now.tzinfo)
    hm, days = t.strftime("%H:%M"), (t.date() - now.date()).days
    if days in (0, 1):
        return "tomorrow, " + hm if days else hm
    year = " %d" % t.year if t.year != now.year else ""
    return "%d %s%s, %s" % (t.day, MONTHS[t.month - 1], year, hm)


def gb(n):
    """7.2, and 8 for 8.0."""
    return ("%.1f" % n).replace(".0", "") if n is not None else "?"


def documents(n):
    return "Some documents" if n is None else "1 document" if n == 1 else "%d documents" % n


def percent(w):
    """How much of a build is done; 100 only when it is."""
    whole = w["covered"] + w["missing"]
    return 100 * w["covered"] // whole if whole else 0

# ------------------------------------------------------------------ one look


def look(env=None):
    """{eff, prof, sched, probes, tick, now, paused, job}: what everything below is told from. Reads the Mac (idle
    time, power, heat, memory) and the index, and writes nothing. ProfileError when the profile can't be used."""
    env = dict(os.environ) if env is None else env
    prof = config.load(env=env)
    eff = config.effective(prof, env=env)
    probes = SC.Probes(env)
    res = SC.tick(eff, probes, env, prof=prof)
    return {"env": env, "eff": eff, "prof": prof, "sched": res["schedule"], "probes": probes, "tick": res,
            "now": SC.local_now(eff, probes, res["zone"]), "paused": SC.pause_until(eff),
            "owner": SC.gpu_owner(SC.gpu_dir(env, eff)), "job": running(eff)}


def running(eff):
    """True while a run of the index job goes on."""
    return SC._held(os.path.join(eff["state_home"], "run", "job.lock"))


def _needs_heavy(k):
    """True when what waits is a big job: the first index and a new model's, but for a first index begun under
    0.1.6's setting, which the light runs finish as they did there."""
    w, res = k["tick"]["waiting"], k["tick"]
    return SC.big_waits(w) and not (w["what"] == "first" and not res["first_build"]
                                    and SC.new_text_now(k["sched"], res["readings"]))


def now(k):
    """{"code", "text"}: the first thing that is true of `status`'s list (VIEW-2). What keeps hayfind from reading new
    files is said whether or not something is known to wait; what only holds embedding back, when something does. Quiet
    hours come before what the person or the Mac could change, since nothing starts before they are over."""
    sched, res, w = k["sched"], k["tick"], k["tick"]["waiting"]
    snap, (big, new) = res["readings"], SC.when(sched)

    def say(code, text, *args):
        return {"code": code, "text": text % args if args else text}

    if k["paused"] is not None:
        return say("paused", PAUSED, moment(k["paused"], k["now"]))
    if big == "off":
        return say("off", OFF)
    heavy = _needs_heavy(k)
    text = w["what"] is not None and not heavy
    if SC.quiet_covers(sched["quiet_hours"], sched["night"]) and (
            big == new == "night" or heavy and big == "night" or text and new == "night"):
        return say("clash", CLASH_NOW, hours(sched["quiet_hours"]), hours(sched["night"]))
    if (k["owner"] or {}).get("role") == "embed":
        if w["what"] == "first":
            return say("building", BUILDING, percent(w))
        return say("building", BUILDING_NEXT if w["what"] == "next" else INDEXING)
    if k["job"]:
        return say("indexing", INDEXING)
    if SC.job_loaded(k["eff"]) is False:
        return say("no_job", NO_JOB)
    blocked = (SC._blocked(dict(sched, quiet_hours=None), snap) or (None,))[0]
    why = None
    if heavy and not (big == "never" and not snap["build_now"]):
        asked = bool(snap["build_now"])
        why = "battery" if snap["on_battery"] is True and (sched["heavy_needs_ac"] or asked) else \
            (SC._why_not_heavy(sched, snap, False, now=asked) or (None,))[0]
        if why in ("night_hours", "user_active", "idle_unknown") and _hot_or_short(sched, snap):
            why = _hot_or_short(sched, snap)
    if text and not SC.new_text_now(sched, snap):
        why = "night_hours" if new == "night" else "user_active"
    if SC.in_quiet_hours(sched["quiet_hours"], snap.get("local_hm")):
        end = SC.night_window(sched["quiet_hours"], k["now"])[1]
        if why != "night_hours" or SC.night_window(sched["night"], k["now"])[0] <= end:
            return say("quiet", QUIET, moment(end, k["now"]))
    if "battery" in (blocked, why):
        return say("battery", POWER)
    if blocked == "low_power":
        return say("low_power", LOW_POWER)
    if "thermal" in (blocked, why) or why == "thermal_not_nominal":
        return say("hot", HOT)
    if blocked == "pressure" or why in ("pressure_not_normal", "memory"):
        if heavy and snap["floor_gib"] is not None and snap["free_gib"] is not None and \
                snap["free_gib"] < snap["floor_gib"]:
            return say("memory", MEMORY, gb(snap["floor_gib"]), gb(snap["free_gib"]))
        return say("memory", SHORT)
    if why == "user_active":
        return say("away", AWAY)
    if why == "night_hours":
        return say("night", NIGHT, moment(SC.night_window(sched["night"], k["now"])[0], k["now"]))
    if heavy and big == "never" and not snap["build_now"]:
        if w["what"] == "next":
            return say("never", NEVER_NEXT)
        if not w["unread"]:
            return say("never", NEVER_NOW, documents(w["docs"]))
    if why in UNKNOWNS:
        return say("unknown", CANT_TELL, UNKNOWNS[why])
    if w["what"] is not None or w["unread"] or res["reading"] or _not_run_yet(k):
        return say("soon", SOON)
    return say("up_to_date", UP_TO_DATE)


def _not_run_yet(k):
    """Has no run over the folders started since this version came after an older one? Until one has, nothing knows what
    this version reads that the older one didn't."""
    from hayfind import whats_new
    since = whats_new.upgraded_at(k["env"])
    if since is None:
        return False
    try:
        db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(os.path.join(k["eff"]["state_home"], "index.db")),
                             uri=True, timeout=5)
        try:                                             # `started` has whole seconds
            return not db.execute("SELECT COUNT(*) FROM runs WHERE kind='collect' AND "
                                  "strftime('%s', started) + 0 >= ?", (int(since),)).fetchone()[0]
        finally:
            db.close()
    except (sqlite3.Error, OverflowError, ValueError):
        return False


def _hot_or_short(sched, snap):
    """Heat or memory that would hold a big job back once the person is away or the night begins: said first, since
    it is above those in the list."""
    why = (SC._why_not_heavy(sched, snap, False, now=True) or (None,))[0]
    return why if why in ("thermal_not_nominal", "pressure_not_normal", "memory") else None


def new_files(k):
    """The end of "~/Projects is read ...": when the next run reads new files (they aren't held back by schedule.new,
    which is about meaning). For the plan's "Added." sentence."""
    sched, snap = k["sched"], k["tick"]["readings"]
    if k["paused"] is not None:
        return "when the pause ends, %s. `hayfind pause off` ends it now" % moment(k["paused"], k["now"])
    if SC.when(sched)[0] == "off":
        return "once indexing is on again: hayfind schedule set big=idle new=now --apply"
    if SC.in_quiet_hours(sched["quiet_hours"], snap.get("local_hm")):
        return "when the quiet hours end, %s" % moment(SC.night_window(sched["quiet_hours"], k["now"])[1], k["now"])
    why = (SC._blocked(sched, snap) or (None,))[0]
    return {"battery": "when the Mac is on power", "low_power": "when Low Power Mode is off",
            "thermal": "when the Mac has cooled down",
            "pressure": "when the Mac has memory to spare"}.get(why, "within 15 minutes")

# ------------------------------------------------------------------ the schedule


def big_words(sched):
    return {"idle": "when you're away", "never": "never"}.get(sched["big"], "at night, " + hours(sched["night"]))


def new_words(sched):
    return {"now": "within 15 minutes", "idle": "when you're away"}.get(sched["new"],
                                                                      "at night, " + hours(sched["night"]))


def lines(k):
    """The schedule's part of VIEW-1, each line whole. One with nothing to say isn't there."""
    sched, w, plan = k["sched"], k["tick"]["waiting"], k["tick"]["plan"]
    out, (big, new) = [], SC.when(sched)

    def row(label, text):
        out.append(label.ljust(WIDTH) + text)

    if sched["why"] == "changed back":
        row("Schedule", AS_IN_016 % sched["policy"])
    if big != "off":
        if not plan["exact_only"]:
            text = big_words(sched) + (" and the Mac is on power" if big == "idle" and sched["heavy_needs_ac"] else "")
            first = w["what"] == "first" or w["unread"]
            row("First index" if first else "Big jobs", text + (". %d %% done" % percent(w) if first else ""))
        row("New files", new_words(sched) + (", on power" if new != "night" and not sched["light_on_battery"] else ""))
        if sched["quiet_hours"]:
            row("Quiet hours", hours(sched["quiet_hours"]) + ". Nothing runs then")
        if "night" in (big, new):
            row("Change the hours", "hayfind schedule set night=23:00-07:00 --apply")
    row("Now", now(k)["text"])
    if w["what"] == "new" and w["docs"]:
        out.append(" " * WIDTH + ("1 new file waits" if w["docs"] == 1 else "%d new files wait" % w["docs"]))
    return out


# What a setting of the schedule does, by its value, for a plan where changes() has nothing to say: when the settings
# can't be read, or are like that already.
_BIG = {"idle": "Sets big jobs to run when you're away.", "night": "Sets big jobs to run in the night hours.",
        "never": "Sets big jobs to never run."}
_NEW = {"now": "Sets new files to be read within 15 minutes.", "idle": "Sets new files to be read when you're away.",
        "night": "Sets new files to be read in the night hours."}
_HOURS = {"schedule.quiet_hours": "Sets the quiet hours to %s. Nothing runs then.",
          "schedule.night": "Sets the night hours to %s."}
OFF_SAID = "Switches indexing off: nothing new is read."


def setting(key, value):
    """What setting `key` to `value` does, in plain words, or None when there are none for it here."""
    if key == "schedule.policy" and value == "off":
        return OFF_SAID
    if key == "schedule.quiet_hours" and value is None:
        return "Removes the quiet hours."
    if not isinstance(value, str):
        return None
    if key in _HOURS:
        return _HOURS[key] % hours(value) if re.match(r"\d\d:\d\d-\d\d:\d\d\Z", value) else None
    return {"schedule.big": _BIG, "schedule.new": _NEW}.get(key, {}).get(value)


def changes(old, new):
    """What differs between two schedules (scheduler.schedule_settings), one sentence each (CMD-3)."""
    out, told = [], []
    was_off = old["big"] == "off" and new["big"] != "off"
    if was_off:
        out.append("Turns indexing back on. Big jobs: %s. New files: %s." % (big_words(new), new_words(new)))
        told = ["big", "new"]
    elif new["big"] == "off":
        if old["big"] != "off":
            out.append(OFF_SAID)
    else:
        for key, label, words in (("new", "New files", new_words), ("big", "Big jobs", big_words)):
            if old[key] != new[key]:
                out.append("%s: %s, instead of %s." % (label, words(new), words(old)))
                told.append(key)
    nightly = [key for key in ("big", "new") if new[key] == "night"]
    if old["night"] != new["night"] and not (nightly and set(nightly) <= set(told)):
        uses = {("big",): "Big jobs use them. New files don't.", ("new",): "New files use them. Big jobs don't.",
                ("big", "new"): "Big jobs and new files use them.",
                (): "Nothing is set to work at night."}[tuple(nightly)]
        out.append("The night hours: %s, instead of %s. %s" % (hours(new["night"]), hours(old["night"]), uses))
    if old["light_on_battery"] != new["light_on_battery"]:
        out.append("On battery: new files are read%s." % (", big jobs wait for power" if new["heavy_needs_ac"] else "")
                   if new["light_on_battery"] else "On battery: nothing runs.")
    if old["quiet_hours"] != new["quiet_hours"]:
        a, b = (hours(s["quiet_hours"]) if s["quiet_hours"] else "none" for s in (new, old))
        out.append("Quiet hours: %s, instead of %s.%s" % (a, b, " Nothing runs then." if new["quiet_hours"] else ""))
    return out


def _sched(prof, env=None):
    return SC.schedule_settings(config.effective(prof, env=env), prof)


def check_clash(prof):
    """For profile_store.CHECKS: quiet hours that leave nothing of the night hours, while something is set to work
    then."""
    s = _sched(prof)
    if "night" in SC.when(s) and SC.quiet_covers(s["quiet_hours"], s["night"]):
        return CLASH % hours(s["night"])
    return None


def check_length(prof):
    """For profile_store.CHECKS: night hours a big job can't get anywhere in."""
    a, b = (SC._minutes(x) for x in prof.get("schedule.night").split("-", 1))
    return LENGTH if (b - a) % 1440 < SC.NIGHT_MIN else None


def check_used_night(prof):
    """check_length, for any change of the schedule that leaves something set to work at night: hours written by hand
    were never checked."""
    return check_length(prof) if "night" in SC.when(_sched(prof)) else None


def sleep_note(env=None):
    """The warning for work at night when macOS lets this Mac sleep on power, else None: read from pmset."""
    probes = SC.Probes(env)
    m = re.search(r"^AC Power:\s*\n((?:[ \t]+.*\n?)*)", probes._text("pmset", "-g", "custom") or "", re.M)
    m = m and re.search(r"^\s*sleep\s+(\d+)", m.group(1), re.M)
    if not m or int(m.group(1)) == 0:
        return None
    laptop = "InternalBattery" in (probes._text("pmset", "-g", "batt") or "")
    return SLEEPS % int(m.group(1)) + (" " + LID if laptop else "")


def no_model(k):
    """The sentence when there is no search model here to build an index with, else None."""
    plan = k["tick"]["plan"]
    if plan["exact_only"]:
        return NO_MODEL_SET
    from hayfind import models as M
    if M.fake_models():
        return None
    key = plan["next_model"] if k["tick"]["waiting"]["what"] == "next" else plan["main_model"]
    try:
        return None if M.weights_present(key)[0] else NO_MODEL
    except (KeyError, OSError):
        return NO_MODEL


def build_now(env=None):
    """`Build it now`: the job builds at its next run and goes on until the build is done and no file is left to read,
    whatever schedule.big says.
    None, or the sentence why there is nothing to build with. scheduler.stop_build() ends it."""
    k = look(env)
    text = no_model(k)
    if text is None:
        SC.start_build(k["eff"])
    return text


def refusal(k):
    """Why `run now` doesn't go ahead, else None. Heat and memory count as for the work that waits: a big job needs a
    cool Mac and its model's memory, reading new files only what schedule.thermal_max and pressure_max allow."""
    sched, snap = k["sched"], k["tick"]["readings"]
    if k["paused"] is not None:
        return NOT_NOW % NOT_NOW_PAUSED % moment(k["paused"], k["now"])
    heavy = SC.big_waits(k["tick"]["waiting"])
    if SC._above(snap["thermal"], sched["thermal_max"], SC.THERMAL) or \
            heavy and SC._above(snap["thermal"], "nominal", SC.THERMAL):
        return NOT_NOW % NOT_NOW_HOT
    if heavy and None not in (snap["floor_gib"], snap["free_gib"]) and snap["free_gib"] < snap["floor_gib"]:
        return NOT_NOW % (NOT_NOW_MEMORY % (gb(snap["floor_gib"]), gb(snap["free_gib"])))
    if SC._above(snap["pressure"], sched["pressure_max"], SC.PRESSURE) or \
            heavy and SC._above(snap["pressure"], "normal", SC.PRESSURE):
        return NOT_NOW % NOT_NOW_SHORT
    return None

# ------------------------------------------------------------------ the alert about work that waits


def missed(env=None):
    """(subject, body) when work has waited through two whole nights, or two days without night hours, and nothing of it
    got done; else None. run/waiting.json says since when (scheduler.note_waiting). Not during a pause, not for what
    the person set to never, once until something moves on, and not while no job runs at all: that alert is the
    freshness check's own."""
    env = dict(os.environ) if env is None else env
    prof = config.load(env=env)
    eff = config.effective(prof, env=env)
    sched, probes = SC.schedule_settings(eff, prof), SC.Probes(env)
    big, new = SC.when(sched)
    w = SC._read_json(SC._run_file(eff, SC.WAITING))
    if not isinstance(w, dict) or w.get("told") or SC.pause_until(eff) is not None or \
            w.get("schedule") != [big, new, sched["night"]]:
        return None
    at = {"first": big, "next": big, "new": new}.get(w.get("what"))
    try:
        t, since = SC.local_now(eff, probes, SC.index_zone(eff["state_home"])), float(w["since"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if at in (None, "never", "off"):
        return None
    clash = at == "night" and SC.quiet_covers(sched["quiet_hours"], sched["night"])
    spans = _nights(sched["night"], since, t)[-2:] if at == "night" else [(t.timestamp() - MISSED_S, t.timestamp())]
    if at == "night" and len(spans) < 2 or at != "night" and since > t.timestamp() - MISSED_S:
        return None
    rows = _job_runs(eff, min(spans[0][0], t.timestamp() - STALE_S))
    if rows is None or not any(r[0] > t.timestamp() - STALE_S for r in rows):
        return None
    reason = QUIET_COVERS if clash else _reason([r for r in rows if any(a <= r[0] < b for a, b in spans)])
    if reason == "memory":
        reason = NO_MEMORY % gb(w["floor"]) if w.get("floor") else None
    subject, body = {"next": MISSED_NEXT, "new": MISSED_NEW}.get(w["what"], MISSED_FIRST)
    if w["what"] == "first" and at == "night":
        subject, body = MISSED_NIGHTS[0] % hours(sched["night"]), MISSED_NIGHTS[1]
    return subject, (reason + ". " if reason else "") + body


def _nights(spec, since, t):
    """The night hours that began after `since` and are over at `t`: [(start, end)] as seconds since 1970."""
    out, at = [], datetime.fromtimestamp(max(since, t.timestamp() - 14 * 86400), t.tzinfo)
    while True:
        start, end = SC.night_window(spec, at)
        if end.timestamp() > t.timestamp():
            return out
        if start.timestamp() >= since:
            out.append((start.timestamp(), end.timestamp()))
        at = datetime.fromtimestamp(end.timestamp() + 1, t.tzinfo)


def _job_runs(eff, since):
    """[(started, why it did no big job)] of the index job's runs since then; None when the index can't be read."""
    uri = "file:%s?mode=%%s" % urllib.parse.quote(os.path.join(eff["state_home"], "index.db"))
    for mode in ("ro", "rw"):                    # rw: a WAL index whose -shm is gone can't be opened read-only
        try:
            db = sqlite3.connect(uri % mode, uri=True, timeout=5)
            try:
                got = db.execute("SELECT (julianday(started) - 2440587.5) * 86400, stats FROM runs WHERE kind='job' "
                                 "AND julianday(started) >= ? / 86400.0 + 2440587.5", (since,)).fetchall()
            finally:
                db.close()
        except sqlite3.Error:
            continue
        out = []
        for started, stats in got:
            try:
                s = json.loads(stats or "{}")
            except ValueError:
                s = {}
            why = "user_returned" if s.get("deferred_user") else s.get("stopped") or s.get("reason")
            out.append((started, why))
        return out
    return None


def _reason(rows):
    """The most frequent thing that held those runs back, as a sentence; asleep when there was none."""
    if not rows:
        return ASLEEP
    said = collections.Counter(REASONS[why] for _t, why in rows if why in REASONS)
    return said.most_common(1)[0][0] if said else None


def told(env=None):
    """The alert was sent: not again until something moved on."""
    env = dict(os.environ) if env is None else env
    eff = config.effective(config.load(env=env), env=env)
    w = SC._read_json(SC._run_file(eff, SC.WAITING))
    if isinstance(w, dict):
        SC._keep(eff, SC.WAITING, dict(w, told=True))


def paused_lately(env=None, age_h=None):
    """True during a pause, and for STALE_S after one: a job that did nothing meanwhile isn't dead. `age_h`: the hours
    since it last did something; one that was dead for STALE_S before the pause began isn't excused by it."""
    env = dict(os.environ) if env is None else env
    eff = config.effective(config.load(env=env), env=env)
    p = SC._read_json(SC._run_file(eff, SC.PAUSE))
    try:
        if SC.pause_until(eff) is not None:
            return True
        now, at, until = time.time(), float(p.get("since", p["at"])), float(p["until"])
        return -60 < now - until < STALE_S and (age_h is None or age_h * 3600 - (now - at) < STALE_S)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False

# ------------------------------------------------------------------ the commands


def _say(text, code=0):
    print(text, file=sys.stderr if code else sys.stdout)
    return code


def _home(eff):
    """None, or what a command says without a state folder."""
    from hayfind import statefolder
    return None if os.path.isdir(eff["state_home"]) else statefolder.missing_text(eff["state_home"])


def schedule(a):
    print("\n".join(lines(look())))
    return 0


def _wanted(pairs):
    """{big, new, night, light_on_battery, quiet_hours} of `KEY=VALUE`s; ValueError names a value that can't be,
    or a key that is there twice."""
    out, keys = {}, [key for key, _value in pairs]
    for key, value in pairs:
        if keys.count(key) > 1:
            raise ValueError(TWICE % key)
        v = value.strip().lower()
        bad = ValueError(VALUES[key])
        if key in ("big", "new"):
            if v not in (config.BIG if key == "big" else config.NEW):
                raise bad
            out[key] = v
        elif key == "battery":
            if v not in ("on", "off"):
                raise bad
            out["light_on_battery"] = v == "on"
        elif key == "quiet" and v in ("none", "off"):
            out["quiet_hours"] = None
        else:
            m = re.match(r"(\d{1,2}):(\d\d)-(\d{1,2}):(\d\d)\Z", v)
            if not m or int(m.group(1)) > 23 or int(m.group(3)) > 23 or int(m.group(2)) > 59 or int(m.group(4)) > 59:
                raise bad
            v = "%02d:%s-%02d:%s" % (int(m.group(1)), m.group(2), int(m.group(3)), m.group(4))
            if v[:5] == v[6:]:
                raise ValueError(EQUAL)
            out["night" if key == "night" else "quiet_hours"] = v
    return out


def schedule_set(a):
    from hayfind import profile_store as store
    from hayfind.cli import EXIT_REFUSED, EXIT_USAGE, die
    typed = "hayfind schedule set " + " ".join(shlex.quote("%s=%s" % p) for p in a.settings)
    try:
        want = _wanted(a.settings)
    except ValueError as e:
        return die(EXIT_USAGE, str(e))

    def change(data):
        data = copy.deepcopy(data)
        if "big" in want or "new" in want:
            data = store.with_schedule(data, big=want.get("big"), new=want.get("new"))
        rest = {k: v for k, v in want.items() if k not in ("big", "new")}
        if rest:
            data.setdefault("schedule", {}).update(rest)
        return data

    seen = store.read()
    try:
        if seen.error:
            raise config.ProfileError(seen.error)
        after = config.loads(json.dumps(change(seen.data)).encode(), source=str(seen.path))
        before, after_s = _sched(seen.profile), _sched(after)
        if check_used_night(after):                  # said though nothing else would change
            return die(EXIT_REFUSED, LENGTH)
        if a.apply:
            store.mutate(change, "hayfind schedule set", seen=seen)
        else:
            store._check(after, store.difference(seen.data, change(seen.data)))
    except store.Refused as e:
        if str(e) == CLASH % hours(want.get("night", "00:00-00:00")) and "quiet_hours" not in want:
            return die(EXIT_REFUSED, CLASH_NIGHT % hours(after_s["quiet_hours"]))
        return die(EXIT_REFUSED, str(e))
    except store.Changed as e:
        return die(EXIT_REFUSED, e.text(typed + " --apply"))
    except (store.Busy, config.ProfileError, OSError) as e:
        return die(EXIT_REFUSED, str(e))
    if a.apply and "big" in want:
        SC.stop_build(config.effective(after))
    said = changes(before, after_s)
    note = sleep_note() if "night" in SC.when(after_s) else None
    if a.apply:
        print("Done. %s" % " ".join(said or ["Nothing to change."]))
        if said:
            print("`hayfind config undo` shows how to take this back.")
    elif said:
        print("Nothing has changed yet.\n" + "".join("  %s\n" % s for s in said) + "To do it: %s --apply" % typed)
    else:
        print("Nothing to change.")
    if note and said:
        print(note)
    return 0


def pause(a):
    from hayfind.cli import EXIT_NO_INDEX, EXIT_USAGE, die
    env = dict(os.environ)
    prof = config.load(env=env)
    eff = config.effective(prof, env=env)
    t = SC.local_now(eff, SC.Probes(env), SC.index_zone(eff["state_home"]))
    missing = _home(eff)
    if missing:
        return die(EXIT_NO_INDEX, missing)
    if a.until is None:
        until = SC.pause_until(eff)
        return _say(PAUSED % moment(until, t) if until is not None else NOT_PAUSED)
    if a.until == "off":
        SC.pause(eff, None)
        return _say(NOT_PAUSED)
    if a.until == "tonight":
        until = SC.night_window(prof.get("schedule.night"), t)[1].timestamp()
    else:
        length = int(a.until[:-1]) * 3600
        if length > SC.PAUSE_MAX_S:
            return die(EXIT_USAGE, PAUSE_LONG % (SC.PAUSE_MAX_S // 3600))
        until = time.time() + length
    SC.pause(eff, until)
    return _say(PAUSE_SET % moment(until, t))


def run_now(a):
    from hayfind.cli import EXIT_NO_INDEX, EXIT_REFUSED, EXIT_SERVER, die
    k = look()
    missing = _home(k["eff"])
    if missing:
        return die(EXIT_NO_INDEX, missing)
    why = refusal(k)
    if why:
        return _say(why, EXIT_REFUSED)
    nothing = no_model(k) if SC.big_waits(k["tick"]["waiting"]) else None
    if nothing:
        print(nothing)
    marker, me = SC._run_file(k["eff"], RUN_NOW), {"pid": os.getpid(), "at": time.time()}
    SC._keep(k["eff"], RUN_NOW, me)
    try:
        print(AFTER_THIS if running(k["eff"]) else GOING, flush=True)
        waited, ours = 0.0, False
        while True:
            ours = ours or SC._read_json(marker) != me            # the run that took it holds the lock until it ends
            busy = running(k["eff"])
            if ours and not busy:
                break
            if not ours and not busy:
                if waited >= RUN_NOW_WAIT_S:
                    return _say(NO_START, EXIT_SERVER)
                if waited % 10 < LOOK_S:
                    SC.start_run(k["eff"])
                waited += LOOK_S
            time.sleep(LOOK_S)
    finally:                                                      # after Ctrl-C the run sees that this process is gone
        if SC._read_json(marker) == me:
            SC._unlink(marker)
    said = now(look())["text"]
    print(said[0].upper() + said[1:] + ("" if said.endswith(".") else "."))
    return 0


def main(argv=None):
    """`missed` prints the alert's subject and body on a line each, nothing when there is none; `told` notes that it
    was sent; `paused [HOURS]` exits 0 during a pause and shortly after one (paused_lately; HOURS is its age_h)."""
    args = sys.argv[1:] if argv is None else argv
    word, more = args[:1], args[1:]
    try:
        if word == ["missed"]:
            print("\n".join(missed() or ()), end="")
        elif word == ["told"]:
            told()
        elif word == ["paused"]:
            return 0 if paused_lately(age_h=int(more[0]) if more and more[0].isdigit() else None) else 1
        else:
            print("usage: when missed|told|paused [HOURS]", file=sys.stderr)
            return 2
    except (config.ProfileError, OSError) as e:
        print("when: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
