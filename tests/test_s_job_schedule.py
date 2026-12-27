"""test_s_job_schedule.py: what the job runs on a tick, as the scheduler decides it (docs/contracts.md 4.4).

job_steps.sh runs from a made-up deploy in a temp state home (the package files the job and its alerts need, a
stub command line that records its calls, a stub venv) with the scheduler's readings given as HAYFIND_FAKE_*
values and its priority tool as a recording stand-in. The table: idle and on power runs heavy work; a busy user
gets light work only, at background priority, and a light tick never starts heavy work; on battery the tick defers
with 76 unless light_on_battery; heat, memory pressure and quiet hours defer; a live search yields (75); a user
who comes back during a heavy step ends it (77) and no heavy work follows, and one who comes back before the heavy
embed turns the tick light; the daily steps' gate and every time the job writes are in the index's zone. Which
models: a stub tiers module in the deploy selects as the package's does (state/selection.json changes it), and a
stub derived module records the re-derive steps. Tier 0 runs no model and needs no venv; a light tick embeds with
`--model main`, the space searches use alone, so it never builds the new space beside it (a model's key would
resolve to that one when both share it), and skips the embed during a first build; a heavy tick builds the new
space after main (`--model next`) when the scheduler names one. A heavy tick whose re-derive gate left a sample
waiting for its ranks runs `derived decide --rank` on the venv before `apply`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from _harness import LIBEXEC, PKG, require_temp_home
from _scheduler_checks import HOLDER

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_s_job_schedule")

from zoneinfo import ZoneInfo  # noqa: E402

PKG_FILES = ("__init__.py", "config.py", "registry.py", "notify.py", "statefolder.py", "scheduler.py")
LIBEXEC_FILES = ("job_steps.sh", "hayfind-run")

STUB_CLI = r'''
import json, os, sys
H = os.environ["HAYFIND_HOME"]
a = sys.argv[1:]
with open(os.path.join(H, "calls.jsonl"), "a") as f:
    f.write(json.dumps(a) + "\n")
if a[:1] == ["jobmeta"]:
    p = os.path.join(H, "jobmeta.json")
    d = json.load(open(p)) if os.path.exists(p) else {}
    if a[1] == "get":
        if a[2] in d:
            print(d[a[2]])
        sys.exit(0)
    d[a[2]] = a[3] if len(a) > 3 else ""
    json.dump(d, open(p, "w"))
    sys.exit(0)
if a[:2] == ["collect", "--incremental"] and os.environ.get("_STUB_ON_COLLECT"):
    for path, value in json.loads(os.environ["_STUB_ON_COLLECT"]).items():
        with open(path, "w") as f:
            f.write(value)
if a[:1] == ["record-run"]:
    with open(os.path.join(H, "runs.jsonl"), "a") as f:
        f.write(json.dumps(a) + "\n")
    sys.exit(0)
name = a[0].upper().replace("-", "_") if a else "NONE"
sys.exit(int(os.environ.get("STUB_%s_RC" % name, "0")))
'''

STUB_VENV = r'''#!/bin/bash
echo "$*" >> "$HAYFIND_HOME/venv-calls.txt"
while [ "${1#-}" != "${1:-}" ]; do shift; done      # the interpreter's own flags (-I -B) before the module
case "$1 ${2:-}" in
  *hayfind-run" embed")
    case " $* " in *" challenger "*) exit "${STUB_CHALLENGER_RC:-0}" ;; esac
    if [ -n "${_STUB_HOLD:-}" ]; then
      exec /usr/bin/python3 -I -B "$_STUB_HOLD" "$HAYFIND_GPU_DIR" "$HAYFIND_HOME/held" 0 embed
    fi
    case " $* " in *" --model main "*) if [ -n "${_STUB_MAIN_S:-}" ]; then /bin/sleep "$_STUB_MAIN_S"; fi ;; esac
    if [ -n "${_STUB_IDLE_AFTER:-}" ]; then /bin/sleep 1; printf 0 > "$_STUB_IDLE_AFTER"; fi
    exit "${STUB_EMBED_RC:-0}" ;;
  *hayfind-run" replay") exit "${STUB_REPLAY_RC:-0}" ;;
  *hayfind-run" derived") exit "${STUB_RANK_RC:-0}" ;;
esac
exit 0
'''

RECORDER = '#!/bin/bash\necho "$*" >> "%s"\nexit 0\n'

# The package's tiers.select, as far as the job needs it: what state/selection.json says, over a record-made main.
STUB_TIERS = r'''
import json, os
DEFAULT = {"exact_only": False, "main": "fake-emb", "main_from": "record", "next": None, "challenger": None}
def _sel():
    d = dict(DEFAULT)
    p = os.path.join(os.environ["HAYFIND_HOME"], "selection.json")
    if os.path.exists(p):
        with open(p) as f:
            d.update(json.load(f))
    return d
def select(profile, vec_dir=None, embedders=None, rerankers=None):
    d = _sel()
    d.pop("peaks", None)
    return d
def index_peak_gib(key):
    return (_sel().get("peaks") or {}).get(key)
'''

# hayfind.removal as the job calls it: `vectors-due` exits as told, `may-copy` answers a line for each store.
STUB_REMOVAL = r'''
import os, sys
if __name__ == "__main__":
    a = sys.argv[1:]
    with open(os.path.join(os.environ["HAYFIND_HOME"], "removal-calls.txt"), "a") as f:
        f.write(" ".join(a) + "\n")
    if a[0] == "may-copy":
        left_out = os.environ.get("STUB_LEFT_OUT", "nothing")
        print("\n".join("no" if left_out in p else "yes" for p in a[1:]))
        sys.exit(int(os.environ.get("STUB_MAY_COPY_RC", "0")))
    sys.exit(int(os.environ.get("STUB_%s_RC" % a[0].upper().replace("-", "_"), "0" if a[0] == "tidy" else "1")))
'''

STUB_DERIVED = r'''
import os
def main(argv):
    with open(os.path.join(os.environ["HAYFIND_HOME"], "derived-calls.txt"), "a") as f:
        f.write(" ".join(argv) + "\n")
    return int(os.environ.get("STUB_DERIVED_%s_RC" % (argv[0].upper() if argv else "NONE"), "0"))
'''

HEAVY_EMBED = "embed run --model main --incremental --wait-gpu 20 --max-minutes 60"
LIGHT_EMBED = "embed run --model main --incremental --wait-gpu 2 --max-minutes 10"   # the space searches use alone
LIGHT_EMBED_NO_TIERS = LIGHT_EMBED
NEXT_EMBED = "embed run --model next --incremental --wait-gpu 20 --max-minutes 60"
RANK = "derived decide --rank --wait-gpu 20"


def write_exec(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(0o755)


class Deploy(object):
    """A temp HOME, a state home holding a made-up deploy (code-1/) and a stub venv, the GPU lock's folder, the
    fake idle reading as a file, and the priority tool's recording stand-in."""

    def __init__(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-js-", dir="/tmp")))
        self.home = self.root / "h"
        self.state = self.root / "s"
        self.gpu = self.root / "g"
        for d in (self.home, self.state, self.gpu):
            d.mkdir(mode=0o700)
        self.pkg = self.state / "code-1" / "hayfind"
        self.libexec = self.pkg / "libexec"
        self.libexec.mkdir(parents=True)
        for f in PKG_FILES:
            shutil.copy2(str(PKG / f), str(self.pkg / f))
        for f in LIBEXEC_FILES:
            shutil.copy2(str(LIBEXEC / f), str(self.libexec / f))
        write_exec(self.libexec / "freshness_check.sh", "#!/bin/bash\nexit 0\n")
        (self.libexec / "hayfind").write_text(STUB_CLI)
        (self.pkg / "tiers.py").write_text(STUB_TIERS)
        (self.pkg / "derived.py").write_text(STUB_DERIVED)
        (self.pkg / "removal.py").write_text(STUB_REMOVAL)
        write_exec(self.state / "venv" / "bin" / "python", STUB_VENV)
        self.idle = self.root / "idle"
        self.idle.write_text("3600")
        self.taskpolicy_calls = self.root / "taskpolicy.txt"
        self.taskpolicy = self.root / "taskpolicy"
        write_exec(self.taskpolicy, RECORDER % self.taskpolicy_calls)
        self.holder = self.root / "holder.py"
        self.holder.write_text(HOLDER)
        self.profile_path = self.root / "profile.json"
        self.profile()

    def profile(self, **over):
        data = {"contract": "profile", "contract_version": 1}
        data.update(over)
        self.profile_path.write_text(json.dumps(data))

    def select(self, **sel):
        (self.state / "selection.json").write_text(json.dumps(sel))

    def space(self, key, covered=10, missing=0):
        d = self.state / "vec" / ("%s-0123abcd" % key)
        d.mkdir(parents=True, exist_ok=True)
        (d / "vec.db").write_text("")
        (d / "coverage.json").write_text(json.dumps({"key": key, "covered": covered, "missing": missing}))

    def derived_calls(self):
        p = self.state / "derived-calls.txt"
        return p.read_text().splitlines() if p.exists() else []

    def removal_calls(self):
        p = self.state / "removal-calls.txt"
        return p.read_text().splitlines() if p.exists() else []

    def index(self, zone):
        import sqlite3
        db = sqlite3.connect(str(self.state / "index.db"))
        db.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO meta VALUES ('timezone', ?)", (zone,))
        db.commit()
        db.close()

    def env(self, **kw):
        e = {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "HAYFIND_HOME": str(self.state), "HAYFIND_PROFILE": str(self.profile_path), "HAYFIND_FAKE_MODELS": "1",
             "HAYFIND_DRY_MAIL": "1", "HAYFIND_GPU_DIR": str(self.gpu), "HAYFIND_FAKE_NOW": "10:00",
             "HAYFIND_FAKE_IDLE": str(self.idle), "HAYFIND_FAKE_BATTERY": "0", "HAYFIND_FAKE_THERMAL": "nominal",
             "HAYFIND_FAKE_PRESSURE": "normal", "HAYFIND_FAKE_FREE_GIB": "48", "HAYFIND_FAKE_PEAK_GIB": "4",
             "HAYFIND_FAKE_SEARCH": "0", "_HAYFIND_TASKPOLICY": str(self.taskpolicy), "_HAYFIND_WATCH_POLL_S": "0.05",
             "STUB_MODELS_RC": "1"}
        e.update({k: str(v) for k, v in kw.items()})
        return {k: v for k, v in e.items() if v != "UNSET"}

    def argv(self):
        return ["/bin/bash", str(self.libexec / "job_steps.sh")]

    def run(self, **env):
        return subprocess.run(self.argv(), env=self.env(**env), capture_output=True, text=True, timeout=120)

    def calls(self):
        p = self.state / "calls.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def venv_calls(self):
        p = self.state / "venv-calls.txt"
        return p.read_text().splitlines() if p.exists() else []

    def runs(self):
        p = self.state / "runs.jsonl"
        out = []
        for l in (p.read_text().splitlines() if p.exists() else []):
            a = json.loads(l)
            out.append({"ok": int(a[a.index("--ok") + 1]), "started": a[a.index("--started") + 1],
                        "run_id": a[a.index("--run-id") + 1], "stats": json.loads(a[a.index("--stats") + 1])})
        return out

    def jobmeta(self):
        p = self.state / "jobmeta.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def log(self):
        return "\n".join(p.read_text() for p in sorted((self.state / "logs").glob("job-*.log")))

    def alerts(self):
        p = self.state / "state" / "alerts-dry.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def priority(self):
        return self.taskpolicy_calls.read_text().split() if self.taskpolicy_calls.exists() else []

    def reset(self, keep_meta=False):
        for n in ("calls.jsonl", "venv-calls.txt", "runs.jsonl", "derived-calls.txt", "removal-calls.txt") + (
                () if keep_meta else ("jobmeta.json",)):
            p = self.state / n
            if p.exists():
                p.unlink()
        if self.taskpolicy_calls.exists():
            self.taskpolicy_calls.unlink()

    def close(self):
        shutil.rmtree(str(self.root), ignore_errors=True)


HEAVY_CLI = (["report", "--min-found", "50", "--mail-once"], ["models", "challenger-ready"])


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Deploy()
        self.addCleanup(self.d.close)

    def tick(self, **env):
        r = self.d.run(**env)
        runs = self.d.runs()
        self.assertTrue(runs, r.stderr + self.d.log())
        return r, runs[-1]

    def assert_no_heavy_work(self, what, tiers=True):
        v = self.d.venv_calls()
        self.assertFalse([l for l in v if "challenger" in l or "replay" in l or "--max-minutes 60" in l], (what, v))
        # never the new space: not `--model next`, and not a model's key (it resolves to the new space when that
        # shares main's key); `tiers` is kept for the callers that pass it
        self.assertFalse([l for l in v if " --model next " in l + " " or "fake-emb" in l or "new-emb" in l
                          or " derived " in l + " "], (what, v))
        self.assertFalse([c for c in self.d.calls() if c in HEAVY_CLI], (what, self.d.calls()))
        self.assertFalse([c for c in self.d.derived_calls() if c.split()[0] in ("gate", "apply")],
                         (what, self.d.derived_calls()))
        self.assertNotIn("daily_day", self.d.jobmeta(), what)


class TestTheTable(Base):
    def test_idle_and_on_power_runs_heavy_work(self):
        r, run = self.tick()
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        s = run["stats"]
        self.assertEqual((run["ok"], s["mode"], s["reason"], s["steps_failed"], s["deferred_user"]),
                         (1, "heavy", "idle", 0, 0))
        v = self.d.venv_calls()
        self.assertTrue(any(l.endswith(HEAVY_EMBED) for l in v), v)
        self.assertTrue(any(l.endswith("hayfind-run replay run") for l in v), v)
        calls = self.d.calls()
        for c in HEAVY_CLI + (["collect", "--incremental"], ["collect", "--source", "page"], ["gc"]):
            self.assertIn(c, calls)
        self.assertIn("daily_day", self.d.jobmeta())
        self.assertEqual(self.d.priority()[:2], ["-B", "-p"])          # normal priority for heavy work
        self.assertIn("scheduler: heavy (idle)", self.d.log())

    def test_a_busy_user_gets_light_work_only(self):
        self.d.idle.write_text("12")
        r, run = self.tick()
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        s = run["stats"]
        self.assertEqual((s["mode"], s["reason"], s["steps_failed"]), ("light", "user_active", 0))
        v = self.d.venv_calls()
        self.assertEqual(len(v), 1, v)
        self.assertTrue(v[0].endswith(LIGHT_EMBED), v)
        self.assertIn(["collect", "--incremental"], self.d.calls())
        self.assert_no_heavy_work("busy")
        self.assertEqual(self.d.priority()[:2], ["-b", "-p"])          # background priority for light work

    def test_a_light_tick_never_starts_heavy_work(self):
        """Every way a tick ends up light: none of them runs the daily steps, the challenger, replay or a heavy
        embed, whatever the time of day."""
        cases = [("busy", {"HAYFIND_FAKE_IDLE": "1"}, {}), ("no peak", {"HAYFIND_FAKE_PEAK_GIB": "none"}, {}),
                 ("short of memory", {"HAYFIND_FAKE_FREE_GIB": "3"}, {}),
                 ("heat unknown", {"HAYFIND_FAKE_THERMAL": "unknown"}, {}),
                 ("pressure unknown", {"HAYFIND_FAKE_PRESSURE": "unknown"}, {}),
                 ("policy light", {}, {"schedule": {"policy": "light"}}),
                 ("battery, light allowed", {"HAYFIND_FAKE_BATTERY": "1"}, {"schedule": {"light_on_battery": True}})]
        for what, env, prof in cases:
            with self.subTest(what):
                self.d.reset()
                self.d.profile(**prof)
                r, run = self.tick(HAYFIND_FAKE_NOW="17:00", **env)
                self.assertEqual((r.returncode, run["stats"]["mode"]), (0, "light"), r.stderr + self.d.log())
                self.assert_no_heavy_work(what)
                self.assertTrue(any(l.endswith(LIGHT_EMBED) for l in self.d.venv_calls()), what)

    def test_on_battery_the_tick_defers_with_76(self):
        r, run = self.tick(HAYFIND_FAKE_BATTERY="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        s = run["stats"]
        self.assertEqual((run["ok"], s["mode"], s["reason"], s["deferred_battery"], s["steps_ok"]),
                         (1, "defer", "battery", 1, 0))
        self.assertEqual([c[0] for c in self.d.calls()], ["record-run"])   # nothing ran
        self.assertEqual(self.d.venv_calls(), [])
        self.assertEqual(self.d.priority(), [])
        self.assertIn("deferred: battery: nothing runs on this tick", self.d.log())

    def test_heat_pressure_and_quiet_hours_defer(self):
        cases = [("thermal", {"HAYFIND_FAKE_THERMAL": "fair"}, {}),
                 ("pressure", {"HAYFIND_FAKE_PRESSURE": "warn"}, {}),
                 ("quiet_hours", {"HAYFIND_FAKE_NOW": "23:30"}, {"schedule": {"quiet_hours": "22:00-07:00"}}),
                 ("policy_off", {}, {"schedule": {"policy": "off"}})]
        for reason, env, prof in cases:
            with self.subTest(reason):
                self.d.reset()
                self.d.profile(**prof)
                r, run = self.tick(**env)
                s = run["stats"]
                self.assertEqual((r.returncode, s["mode"], s["reason"], s["deferred_battery"]),
                                 (0, "defer", reason, 0))
                # no step ran; a tick that only the schedule puts off cleans up (its own tests below)
                self.assertEqual([c[0] for c in self.d.calls() if c[0] not in ("jobmeta", "gc") or reason != "policy_off"],
                                 ["record-run"])
                self.assertEqual(self.d.venv_calls(), [])

    def test_a_live_search_makes_the_gpu_steps_yield(self):
        r, run = self.tick(HAYFIND_FAKE_SEARCH="1")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        s = run["stats"]
        self.assertEqual((s["mode"], s["reason"], s["embed_exit"], s["deferred_gpu"], s["steps_failed"]),
                         ("yield", "search", 75, 1, 0))
        self.assertIn(["collect", "--incremental"], self.d.calls())       # what doesn't use the GPU still runs
        self.assertEqual(self.d.venv_calls(), [])
        self.assert_no_heavy_work("search")
        self.assertIn("deferred: yielded to a search (embed)", self.d.log())

    def test_a_manual_run_never_defers(self):
        r, run = self.tick(HAYFIND_FAKE_BATTERY="1", _HAYFIND_MANUAL="1")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        self.assertEqual((run["stats"]["mode"], run["stats"]["reason"]), ("light", "manual"))
        self.assertIn(["collect", "--incremental"], self.d.calls())
        self.assert_no_heavy_work("manual")


class TestTheUserComingBack(Base):
    def test_the_user_returns_during_the_heavy_embed(self):
        p = subprocess.Popen(self.d.argv(), env=self.d.env(_STUB_HOLD=str(self.d.holder)), stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        try:
            held = self.d.state / "held"
            t0 = time.time()
            while not held.exists():
                self.assertIsNone(p.poll(), "the job ended before the heavy embed held the GPU")
                self.assertLess(time.time() - t0, 60)
                time.sleep(0.02)
            self.d.idle.write_text("0")                                  # the user is back
            _out, err = p.communicate(timeout=60)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        self.assertEqual(p.returncode, 0, err + self.d.log())
        s = self.d.runs()[-1]["stats"]
        self.assertEqual((s["mode"], s["embed_exit"], s["deferred_user"], s["steps_failed"]), ("heavy", 77, 1, 0))
        log = self.d.log()
        self.assertIn("deferred: user returned (embed)", log)
        self.assertFalse(any("replay" in l for l in self.d.venv_calls()))
        self.assertFalse([c for c in self.d.calls() if c in HEAVY_CLI])
        self.assertNotIn("daily_day", self.d.jobmeta())
        self.assertFalse((self.d.gpu / "yield.request").exists())       # the watcher took its request back
        self.assertFalse(list(self.d.state.glob("run/stop.*")))
        self.assertEqual(self.d.derived_calls(), ["check"])             # no re-derive after it either

    def test_the_user_returns_between_heavy_steps(self):
        """The main embed finishes on its own as the user comes back. The scheduler, asked again before the
        challenger, answers 77 (the watcher, polling every 30 s here, normally doesn't see it first; if it does,
        the run is counted the same way)."""
        r, run = self.tick(_STUB_IDLE_AFTER=str(self.d.idle), _HAYFIND_WATCH_POLL_S="30")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        s = run["stats"]
        self.assertEqual((s["mode"], s["embed_exit"], s["deferred_user"]), ("heavy", 0, 1))
        log = self.d.log()
        self.assertTrue("deferred: user returned (before rederive)" in log
                        or "step embed: the user came back" in log, log)
        self.assertEqual(self.d.derived_calls(), ["check"])
        self.assertFalse([c for c in self.d.calls() if c in HEAVY_CLI])
        self.assertNotIn("daily_day", self.d.jobmeta())

    def test_a_search_during_the_heavy_embed_is_75_not_77(self):
        r, run = self.tick(STUB_EMBED_RC="75")
        s = run["stats"]
        self.assertEqual((s["embed_exit"], s["deferred_gpu"], s["deferred_user"]), (75, 1, 0))


class TestTheDailySteps(Base):
    def test_the_daily_gate_runs_in_the_indexs_zone(self):
        self.d.index("Pacific/Kiritimati")                              # UTC+14
        self.d.profile(timezone="Etc/GMT+12")                           # UTC-12: always another calendar day
        before = datetime.now(ZoneInfo("Pacific/Kiritimati")).strftime("%Y-%m-%d")
        r, run = self.tick()
        after = datetime.now(ZoneInfo("Pacific/Kiritimati")).strftime("%Y-%m-%d")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        day = self.d.jobmeta()["daily_day"]
        self.assertIn(day, (before, after))
        self.assertEqual(self.d.jobmeta()["pages_retry_day"], day)
        self.assertTrue(run["started"].endswith("+14:00"), run["started"])
        self.assertEqual(run["run_id"], "job-" + run["started"][:19].replace("-", "").replace(":", "")
                         .replace("T", "-"))
        self.assertTrue((self.d.state / "logs" / ("job-%s.log" % day)).exists())
        self.d.reset(keep_meta=True)
        r, run = self.tick()                                              # the same day: once only
        self.assertFalse([c for c in self.d.calls() if c in HEAVY_CLI[:1] + (["gc"],)])

    def test_the_clean_up_of_vectors_runs_once_a_day_on_any_schedule_and_at_once_when_due(self):
        self.d.idle.write_text("1")                                       # somebody works: light ticks all day
        r, run = self.tick()
        self.assertEqual(run["stats"]["mode"], "light")
        self.assertIn(["gc"], self.d.calls())
        self.d.reset(keep_meta=True)
        self.tick()
        self.assertNotIn(["gc"], self.d.calls())                          # done today, and nothing waits
        self.assertEqual(self.d.removal_calls(), ["vectors-due"])
        self.d.reset(keep_meta=True)
        self.tick(STUB_VECTORS_DUE_RC="0")                                # a text was forgotten since
        self.assertIn(["gc"], self.d.calls())

    def test_a_clean_up_of_vectors_that_failed_is_tried_on_the_next_tick(self):
        self.d.idle.write_text("1")
        r, run = self.tick(STUB_GC_RC="1")
        self.assertEqual(run["ok"], 0)
        self.assertNotIn("gc_day", self.d.jobmeta())
        self.d.reset(keep_meta=True)
        self.tick()
        self.assertIn(["gc"], self.d.calls())

    def test_a_tick_that_only_the_schedule_defers_cleans_up_and_reads_nothing(self):
        self.d.profile(schedule={"policy": "off"})
        r, run = self.tick()
        self.assertEqual((run["stats"]["mode"], run["stats"]["reason"]), ("defer", "policy_off"))
        self.assertEqual(self.d.removal_calls(), ["tidy"])
        self.assertIn(["gc"], self.d.calls())
        self.assertFalse([c for c in self.d.calls() if c[0] in ("collect", "pages", "embed", "report")])
        self.assertEqual(self.d.venv_calls(), [])
        self.d.reset(keep_meta=True)
        self.tick(HAYFIND_FAKE_BATTERY="1")                               # off, and on battery too: nothing at all
        self.assertEqual((self.d.removal_calls(), [c for c in self.d.calls() if c == ["gc"]]), ([], []))

    def test_a_store_that_is_left_out_isnt_copied(self):
        state = self.d.state / "state"
        state.mkdir(mode=0o700, exist_ok=True)
        (state / "apple-raw").write_text("")
        notes, rem = self.d.root / "NoteStore.sqlite", self.d.root / "rem"
        notes.write_text("notes")
        rem.mkdir()
        for n in ("Data-aaaa.sqlite", "Data-bbbb.sqlite"):
            (rem / n).write_text(n)
        raw = self.d.state / "stores" / "raw"
        env = {"HAYFIND_NOTES_DB": str(notes), "HAYFIND_REM_DIR": str(rem)}
        self.tick(**env)
        self.assertEqual(sorted(p.name for p in raw.iterdir()),
                         ["Data-aaaa.sqlite", "Data-bbbb.sqlite", "NoteStore.sqlite"])
        self.tick(STUB_LEFT_OUT="Data-bbbb", **env)                       # and the copy of before goes
        self.assertEqual(sorted(p.name for p in raw.iterdir()), ["Data-aaaa.sqlite", "NoteStore.sqlite"])
        before = (raw / "NoteStore.sqlite").stat().st_mtime_ns
        notes.write_text("notes, newer")
        self.tick(STUB_MAY_COPY_RC="1", **env)                            # nobody can tell: nothing is copied
        self.assertEqual((raw / "NoteStore.sqlite").stat().st_mtime_ns, before)
        self.assertIn("can't tell which stores are left out", self.d.log())

    def test_before_three_no_daily_steps(self):
        r, run = self.tick(HAYFIND_FAKE_NOW="02:59")
        self.assertEqual(run["stats"]["mode"], "heavy")
        self.assertTrue(any(l.endswith(HEAVY_EMBED) for l in self.d.venv_calls()))
        self.assertFalse([c for c in self.d.calls() if c in HEAVY_CLI])
        self.assertNotIn("--retry", [x for c in self.d.calls() for x in c])

    def test_the_challenger_runs_when_it_is_ready(self):
        r, run = self.tick(STUB_MODELS_RC="0")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        self.assertTrue(any(l.endswith("embed run --model challenger --incremental") for l in self.d.venv_calls()))
        self.assertEqual(run["stats"]["challenger_exit"], 0)
        self.d.reset()
        r, run = self.tick(STUB_MODELS_RC="4")                          # neither ready nor "nothing to build"
        self.assertEqual(r.returncode, 1)
        self.assertEqual(run["stats"]["steps_failed"], 1)
        self.assertIn("FAILED: challenger-ready exit 4", self.d.log())
        self.assertFalse(any("replay" in l for l in self.d.venv_calls()))
        self.assertNotIn("daily_day", self.d.jobmeta())


class TestTheUserComingBackBeforeTheEmbed(Base):
    """The tick was heavy when it started; collect and pages took a while; the scheduler is asked again before the
    heavy embed, and its answer now is what runs."""

    def on_collect(self, **files):
        paths = {}
        for name, (start, then) in files.items():
            f = self.d.root / name
            f.write_text(start)
            paths[str(f)] = then
        return json.dumps(paths)

    def test_the_user_comes_back_during_collect(self):
        r, run = self.tick(_STUB_ON_COLLECT=json.dumps({str(self.d.idle): "0"}))
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        s = run["stats"]
        self.assertEqual((s["mode"], s["reason"], s["deferred_user"], s["embed_exit"], s["steps_failed"]),
                         ("light", "user_returned", 1, 0, 0))
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()], [LIGHT_EMBED])
        self.assert_no_heavy_work("user back during collect")
        self.assertEqual(self.d.priority()[0::3], ["-B", "-b"])          # normal for collect, then background
        self.assertIn("the tick turns light before the embed: user_returned", self.d.log())

    def test_a_search_arrives_during_collect(self):
        env = self.on_collect(search=("0", "1"))
        r, run = self.tick(_STUB_ON_COLLECT=env, HAYFIND_FAKE_SEARCH=str(self.d.root / "search"))
        s = run["stats"]
        self.assertEqual((r.returncode, s["mode"], s["embed_exit"], s["deferred_gpu"], s["steps_failed"]),
                         (0, "yield", 75, 1, 0))
        self.assertEqual(self.d.venv_calls(), [])
        self.assert_no_heavy_work("search during collect")

    def test_the_charger_is_pulled_during_collect(self):
        env = self.on_collect(battery=("0", "1"))
        r, run = self.tick(_STUB_ON_COLLECT=env, HAYFIND_FAKE_BATTERY=str(self.d.root / "battery"))
        s = run["stats"]
        self.assertEqual((r.returncode, s["mode"], s["reason"], s["embed_exit"], s["deferred_battery"]),
                         (0, "light", "battery", 76, 1))
        self.assertEqual(self.d.venv_calls(), [])
        self.assert_no_heavy_work("battery during collect")

    def test_heat_rises_during_collect(self):
        env = self.on_collect(heat=("nominal", "serious"))
        r, run = self.tick(_STUB_ON_COLLECT=env, HAYFIND_FAKE_THERMAL=str(self.d.root / "heat"))
        s = run["stats"]
        self.assertEqual((r.returncode, s["mode"], s["reason"], s["embed_exit"], s["steps_failed"]),
                         (0, "light", "thermal", None, 0))
        self.assertEqual(self.d.venv_calls(), [])
        self.assert_no_heavy_work("heat during collect")


class TestTheModels(Base):
    def test_tier_zero_runs_no_model_and_needs_no_venv(self):
        self.d.select(exact_only=True, main=None, main_from=None)
        shutil.rmtree(str(self.d.state / "venv"))
        for what, env in (("busy", {"HAYFIND_FAKE_IDLE": "5"}), ("busy again", {"HAYFIND_FAKE_IDLE": "5"}),
                          ("idle", {})):
            with self.subTest(what):
                self.d.reset()
                r, run = self.tick(**env)
                s = run["stats"]
                self.assertEqual((r.returncode, run["ok"], s["embed_exit"], s["steps_failed"]), (0, 1, None, 0),
                                 r.stderr + self.d.log())
                self.assertEqual(self.d.venv_calls(), [])
                self.assertEqual(self.d.alerts(), [])
                self.assertIn(["collect", "--incremental"], self.d.calls())
        self.assertEqual(run["stats"]["mode"], "heavy")                  # tier 0 still gets its daily steps
        calls = self.d.calls()
        self.assertIn(["gc"], calls)
        self.assertIn(["report", "--min-found", "50", "--mail-once"], calls)
        self.assertNotIn(["models", "challenger-ready"], calls)
        self.assertIn("daily_day", self.d.jobmeta())
        self.assertIn("exact search only", self.d.log())

    def test_tier_zero_without_tiers(self):
        (self.d.pkg / "tiers.py").unlink()
        self.d.profile(tier="exact")
        shutil.rmtree(str(self.d.state / "venv"))
        r, run = self.tick(HAYFIND_FAKE_IDLE="5")
        self.assertEqual((r.returncode, run["ok"], run["stats"]["embed_exit"]), (0, 1, None), r.stderr + self.d.log())
        self.assertEqual((self.d.venv_calls(), self.d.alerts()), ([], []))

    def test_a_light_tick_never_builds_the_new_space(self):
        self.d.select(main="fake-emb", next="new-emb", main_from="record")
        r, run = self.tick(HAYFIND_FAKE_IDLE="5")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        v = self.d.venv_calls()
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in v], [LIGHT_EMBED])
        self.assertFalse([l for l in v if "new-emb" in l])
        self.assert_no_heavy_work("new space")
        self.d.reset()
        r, run = self.tick(HAYFIND_FAKE_NOW="02:00")                    # heavy: main, then the new space
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()], [HEAVY_EMBED, NEXT_EMBED])
        self.assertEqual((run["ok"], run["stats"]["mode"], run["stats"]["steps_failed"]), (1, "heavy", 0))

    def test_a_new_space_of_mains_own_key_is_heavy_work_too(self):
        """Another dtype or row of the same embedder: the new space shares main's key, so only `--model main`
        keeps a light tick on the space searches use (embed resolves the key itself to the new one)."""
        self.d.select(main="fake-emb", next="fake-emb", main_from="record")
        r, run = self.tick(HAYFIND_FAKE_IDLE="5")
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()], [LIGHT_EMBED])
        self.assert_no_heavy_work("same key")
        self.d.reset()
        r, run = self.tick(HAYFIND_FAKE_NOW="02:00")
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()], [HEAVY_EMBED, NEXT_EMBED])

    def test_without_a_new_space_a_heavy_tick_embeds_main_only(self):
        r, run = self.tick(HAYFIND_FAKE_NOW="02:00")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()], [HEAVY_EMBED])
        self.assertNotIn("embed-next", self.d.log())

    def test_the_new_space_gets_only_the_minutes_the_main_embed_left(self):
        """Real minutes on the real clock, since each reading is a process of its own: a main embed of 61 seconds, in
        a tick with a budget of one minute (the new space isn't started) and, at the same time, in one with three."""
        jobs = {}
        for budget in (1, 3):
            d = Deploy()
            self.addCleanup(d.close)
            p = d.pkg / "scheduler.py"
            text = p.read_text()
            line = 'HEAVY = {"embed_minutes": 60,'
            self.assertEqual(text.count(line), 1)
            p.write_text(text.replace(line, line.replace("60", str(budget))))
            d.select(main="fake-emb", next="new-emb", main_from="record")
            jobs[budget] = d, subprocess.Popen(d.argv(), env=d.env(HAYFIND_FAKE_NOW="02:00", _STUB_MAIN_S="61"),
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for d, p in jobs.values():
            self.addCleanup(p.wait)
            self.assertEqual(p.wait(150), 0, d.log())
        for budget, left in ((1, None), (3, 2)):
            with self.subTest(budget=budget):
                d = jobs[budget][0]
                want = [HEAVY_EMBED.replace("60", str(budget))]
                want += [] if left is None else [NEXT_EMBED.replace("60", str(left))]
                self.assertEqual([l.split("hayfind-run ", 1)[1] for l in d.venv_calls()], want, d.log())
                self.assertEqual("the main embed used this tick's heavy budget" in d.log(), left is None, d.log())

    def test_the_new_space_waits_when_main_didnt_end_0_or_the_user_came_back(self):
        self.d.select(main="fake-emb", next="new-emb", main_from="record")
        for what, env, want in (("main yielded to a search", {"STUB_EMBED_RC": "75"}, "deferred_gpu"),
                                ("main failed", {"STUB_EMBED_RC": "1"}, "steps_failed"),
                                ("the user came back as main ended",
                                 {"_STUB_IDLE_AFTER": str(self.d.idle), "_HAYFIND_WATCH_POLL_S": "30"},
                                 "deferred_user")):
            with self.subTest(what):
                self.d.idle.write_text("3600")
                self.d.reset()
                r, run = self.tick(HAYFIND_FAKE_NOW="02:00", **env)
                v = [l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()]
                self.assertEqual(v, [HEAVY_EMBED], (what, self.d.log()))
                self.assertEqual(run["stats"][want], 1, (what, run["stats"]))
        log = self.d.log()                                               # the scheduler asked again, or the watcher
        self.assertTrue("deferred: user returned (before embed-next)" in log
                        or "step embed: the user came back" in log, log)

    def test_the_first_build_waits_for_a_heavy_tick(self):
        self.d.select(main="fake-emb", main_from="profile")
        for what, setup in (("nothing built", lambda: None),
                            ("partly built", lambda: self.d.space("fake-emb", covered=5, missing=7)),
                            ("another model's space", lambda: self.d.space("other-emb"))):
            with self.subTest(what):
                setup()
                self.d.reset()
                r, run = self.tick(HAYFIND_FAKE_IDLE="5")
                s = run["stats"]
                self.assertEqual((r.returncode, s["mode"], s["embed_exit"], s["steps_failed"]),
                                 (0, "light", None, 0), r.stderr + self.d.log())
                self.assertEqual(self.d.venv_calls(), [])
                self.assertIn("its first build runs on heavy ticks only", self.d.log())
        self.d.reset()
        r, run = self.tick()
        self.assertEqual(run["stats"]["mode"], "heavy")
        self.assertTrue(any(l.endswith(HEAVY_EMBED) for l in self.d.venv_calls()), self.d.venv_calls())
        self.d.space("fake-emb", covered=12, missing=0)                  # complete once: light ticks keep it up
        self.d.reset()
        r, run = self.tick(HAYFIND_FAKE_IDLE="5")
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()], [LIGHT_EMBED])

    def test_without_tiers_a_light_tick_names_main(self):
        (self.d.pkg / "tiers.py").unlink()
        r, run = self.tick(HAYFIND_FAKE_IDLE="5")
        self.assertEqual(self.d.venv_calls(), [])                        # no space complete: a first build
        self.d.space("whichever")
        self.d.reset()
        r, run = self.tick(HAYFIND_FAKE_IDLE="5")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()], [LIGHT_EMBED_NO_TIERS])
        self.assert_no_heavy_work("no tiers", tiers=False)


class TestAManualRun(Base):
    def test_too_hot_or_under_pressure_it_loads_no_model(self):
        for what, env, reason in (("heat", {"HAYFIND_FAKE_THERMAL": "critical"}, "manual_thermal"),
                                  ("pressure", {"HAYFIND_FAKE_PRESSURE": "critical"}, "manual_pressure"),
                                  ("pressure on battery", {"HAYFIND_FAKE_PRESSURE": "warn",
                                                           "HAYFIND_FAKE_BATTERY": "1"}, "manual_pressure")):
            with self.subTest(what):
                self.d.reset()
                r, run = self.tick(_HAYFIND_MANUAL="1", _HAYFIND_VERIFY="1", **env)
                s = run["stats"]
                self.assertEqual((r.returncode, run["ok"], s["mode"], s["reason"], s["embed_exit"]),
                                 (0, 1, "light", reason, None), r.stderr + self.d.log())
                self.assertIn(["collect", "--incremental", "--verify-access"], self.d.calls())
                self.assertEqual(self.d.venv_calls(), [])
                self.assert_no_heavy_work(what)


class TestTheRederive(Base):
    def test_a_light_or_yield_tick_only_checks(self):
        for what, env in (("light", {"HAYFIND_FAKE_IDLE": "5"}), ("yield", {"HAYFIND_FAKE_SEARCH": "1"})):
            with self.subTest(what):
                self.d.reset()
                r, run = self.tick(**env)
                self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
                self.assertEqual(self.d.derived_calls(), ["check"])
        self.d.reset()
        self.tick(HAYFIND_FAKE_BATTERY="1")                              # deferred: nothing at all
        self.assertEqual(self.d.derived_calls(), [])

    def test_no_step_is_given_a_time_of_day(self):
        """A step that starts after midnight would read an HH:MM as the next evening's (common.deadline_left)."""
        self.samples()
        for now in ("22:50", "23:59", "12:00"):
            with self.subTest(now):
                self.d.reset()
                r, run = self.tick(HAYFIND_FAKE_NOW=now)
                self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
                self.assertEqual(self.d.derived_calls()[-1], "apply --limit 500 --minutes 20")
                steps = self.d.derived_calls() + [l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()]
                self.assertIn(HEAVY_EMBED, steps)
                self.assertFalse([s for s in steps if re.search(r"[0-9]:[0-9]|--deadline", s)], steps)

    def test_a_heavy_tick_gates_and_applies_for_its_minutes(self):
        r, run = self.tick(HAYFIND_FAKE_NOW="10:00")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        self.assertEqual(self.d.derived_calls(), ["check", "gate", "apply --limit 500 --minutes 20"])
        self.assertEqual(run["stats"]["steps_failed"], 0)

    def test_a_failed_gate_applies_nothing(self):
        r, run = self.tick(STUB_DERIVED_GATE_RC="1")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.d.derived_calls(), ["check", "gate"])
        self.assertIn("FAILED: rederive-gate exit 1", self.d.log())

    def samples(self, n=1):
        """A derived.db whose rederive_sample holds n rows: a decision kept them, waiting for ranks."""
        import sqlite3
        db = sqlite3.connect(str(self.d.state / "derived.db"))
        db.execute("CREATE TABLE rederive_sample(source_kind TEXT, to_key TEXT, doc_id TEXT, chunks TEXT, "
                   "made_at TEXT, tries INTEGER)")
        db.executemany("INSERT INTO rederive_sample VALUES ('pdf', 'k', ?, '[]', 'x', 0)",
                       [("d%d" % i,) for i in range(n)])
        db.commit()
        db.close()

    def test_a_sample_waiting_for_ranks_gets_them_on_the_venv_before_apply(self):
        self.samples()
        r, run = self.tick(HAYFIND_FAKE_NOW="02:00")                    # before 03:00: no daily steps
        self.assertEqual((r.returncode, run["stats"]["steps_failed"]), (0, 0), r.stderr + self.d.log())
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()], [HEAVY_EMBED, RANK])
        self.assertEqual(self.d.derived_calls(), ["check", "gate", "apply --limit 500 --minutes 20"])
        log = self.d.log()
        self.assertLess(log.index("step rederive-rank:"), log.index("step rederive-apply:"))

    def test_ranks_only_when_a_sample_waits_and_a_model_runs(self):
        r, run = self.tick()                                             # nothing waits
        self.assertFalse([l for l in self.d.venv_calls() if " derived " in l + " "], self.d.venv_calls())
        self.samples()
        self.d.select(exact_only=True, main=None, main_from=None)        # tier 0: nothing ranks
        self.d.reset()
        r, run = self.tick()
        self.assertEqual((r.returncode, self.d.venv_calls()), (0, []), r.stderr + self.d.log())
        self.assertEqual(self.d.derived_calls()[-1], "apply --limit 500 --minutes 20")
        self.d.select(main="fake-emb", main_from="record")              # light: no re-derive past the check
        self.d.reset()
        r, run = self.tick(HAYFIND_FAKE_IDLE="5")
        self.assertEqual(self.d.derived_calls(), ["check"])
        self.assert_no_heavy_work("light, a sample waiting")

    def test_a_store_that_cant_be_read_read_only_lets_decide_look(self):
        """A WAL store whose -wal and -shm a venv write removed: /usr/bin/sqlite3 can't read it read-only, so the
        job can't count the samples, and decide --rank (which can) runs."""
        import sqlite3
        p = self.d.state / "derived.db"
        db = sqlite3.connect(str(p))
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE rederive_sample(doc_id TEXT)")
        db.commit()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.close()
        for side in ("-wal", "-shm"):
            q = self.d.state / ("derived.db" + side)
            if q.exists():
                q.unlink()
        r, run = self.tick(HAYFIND_FAKE_NOW="02:00")
        self.assertEqual((r.returncode, run["stats"]["steps_failed"]), (0, 0), r.stderr + self.d.log())
        self.assertEqual([l.split("hayfind-run ", 1)[1] for l in self.d.venv_calls()], [HEAVY_EMBED, RANK])

    def test_a_busy_gpu_defers_the_ranks_and_apply_still_runs(self):
        self.samples()
        r, run = self.tick(STUB_RANK_RC="5")
        s = run["stats"]
        self.assertEqual((r.returncode, s["steps_failed"], s["deferred_gpu"]), (0, 0, 1), r.stderr + self.d.log())
        self.assertEqual(self.d.derived_calls()[-1], "apply --limit 500 --minutes 20")
        self.assertIn("deferred: GPU busy (rederive-rank)", self.d.log())

    def test_hayfind_run_starts_the_derived_module(self):
        """The rank step's program: the package's own hayfind-run with the derived module's command line."""
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", str(LIBEXEC / "hayfind-run"), "derived", "status"],
                           env=self.d.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "derived: no store yet"), r.stderr)

    def test_a_deploy_without_it(self):
        (self.d.pkg / "derived.py").unlink()
        r, run = self.tick()
        self.assertEqual((r.returncode, run["stats"]["steps_failed"]), (0, 0), r.stderr + self.d.log())
        self.assertEqual(self.d.derived_calls(), [])
        self.assertIn("this deploy has no hayfind/derived.py", self.d.log())


class TestWithoutAnAnswer(Base):
    def test_no_scheduler_runs_light_and_tells_the_owner(self):
        (self.d.pkg / "scheduler.py").unlink()                           # a deploy from before the scheduler
        r, run = self.tick()
        self.assertEqual(r.returncode, 1, r.stderr + self.d.log())
        s = run["stats"]
        self.assertEqual((s["mode"], s["reason"], s["steps_failed"], s["embed_exit"]),
                         ("light", "scheduler_error", 1, None))
        self.assertIn(["collect", "--incremental"], self.d.calls())       # collect and pages still run
        self.assertEqual(self.d.venv_calls(), [])                        # no reading: no model loads
        self.assertIn("step embed: not started: scheduler_error: no model loads on this tick", self.d.log())
        self.assert_no_heavy_work("no scheduler")
        self.assertTrue(any("index job failed" in a["subject"] and "scheduler(exit 1)" in a["body"]
                            for a in self.d.alerts()), self.d.alerts())

    def test_the_real_priority_tool_is_never_the_stand_in(self):
        self.d.idle.write_text("1")
        r, run = self.tick(_HAYFIND_TASKPOLICY="/usr/sbin/taskpolicy")
        self.assertEqual(r.returncode, 0, r.stderr + self.d.log())
        self.assertIn("priority: taskpolicy -b failed", self.d.log())
        self.assertEqual(self.d.priority(), [])


if __name__ == "__main__":
    unittest.main()
