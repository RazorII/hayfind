"""_decide_016.py: the decision of hayfind 0.1.6, word for word from its scheduler.py, for the check that a profile
nobody touched since gets the same one now (_schedule_checks). Not to be changed."""
from __future__ import annotations

from hayfind.scheduler import (EXIT_OK, EXIT_ON_BATTERY, EXIT_USER_RETURNED, EXIT_YIELDED, POLICIES, PRESSURE,
                               THERMAL, _above, in_quiet_hours)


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
