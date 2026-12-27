#!/bin/bash
# job_steps.sh — the job's steps, run from the DEPLOYED copy (~/.hayfind/code/hayfind/libexec/), which
# run_job.sh exec's after deploy. launchd starts the job every 15 minutes (run_job.sh's header). The scheduler
# (hayfind/scheduler.py, docs/contracts.md 4.4) decides once, before any step, what this tick may do, from what
# Apple's own tools say: idle time, power, heat, memory pressure, and whether a search holds the GPU.
#
#   defer   nothing runs: a pause, the schedule is off, on battery, Low Power Mode, quiet hours, too hot or memory
#           pressure too high. The runs row says why; a battery defer counts in deferred_battery.
#   yield   a search holds or wants the GPU: steps 1-3 run, the main embed waits for the next tick (75).
#   light   steps 1-4 at background priority (taskpolicy -b on this shell; every step inherits it), the main
#           space's incremental embed for up to 10 minutes, when schedule.new allows it now (gpu=1; else the tick
#           only collects). A light tick never starts heavy work: `embed run
#           --model main` builds the space searches use only, never the new space beside it (a model's key would
#           name that one when both are of one key, in another dtype or row), and it skips the embed while the
#           main space is still on its first build (first_build=1).
#   heavy   steps 1-5 at normal priority: the Mac is idle, the night hours are on, or the person asked for the work
#           (reason build_now or run_now: the embeds alone, without step 5). Just before the heavy embed the scheduler is asked again
#           (--during-heavy): collect and pages may have taken minutes, and if the user came back meanwhile the
#           tick turns light there (background priority, the light budget). Each GPU step runs exec'd on the venv,
#           so its pid is the GPU lock holder's, under `scheduler.py watch`, as does a light tick's embed: once the user is
#           back (not in the night hours, not for a build the person asked for), the night hours end, or power, heat,
#           memory pressure, Low Power Mode, quiet hours, a pause or a changed schedule say so, the watcher
#           asks it to yield through the GPU lock, it commits and exits 75 within one batch, and the job records 77
#           (user returned), 76 (battery) or 78 (any other reason) and starts no more heavy work; the next tick
#           decides again. Before each later heavy step the scheduler is asked again.
#
# While a tick runs, `caffeinate -i -w <this shell>` keeps the Mac from idle sleep; it ends with this process,
# however that ends.
#
#   1. health: the pinned weights present; the freshness and server agents loaded (alerts, continues)
#   2. collect --incremental (--verify-access on a `verify` manual run). A failure stops the run, except exit 6:
#      collect skipped only sources it couldn't read and alerted, so the run goes on.
#   3. pages fetch --new --max 60 (the first run after 03:00 also --retry, Wayback included), then
#      collect --source page; then `derived check` (stdlib, cheap: a producer that moved queues its documents)
#   4. the embed: `embed run --model main --incremental` with the light or the heavy budget; on a heavy tick, when
#      the scheduler names a new space being built beside main (next_model), then `embed run --model next
#      --incremental` in the minutes the main embed left (it becomes main once it covers every chunk). Not on
#      tier 0 (main_model none: exact search, no venv) and not on a tick without the GPU (gpu=0: a yield, or a
#      manual run held back by heat or memory pressure).
#   5. heavy only: the re-derive queue, `derived gate`; when a sample waits for its ranks (a logged search found
#      one of its documents), `derived decide --rank` on the venv under the GPU lock; then `derived apply
#      --limit N --minutes N` (counted from its own start, however long the embed took); then, once a day, the
#      first heavy tick after 03:00: the challenger's embed when `hayfind models challenger-ready` exits 0 (1:
#      nothing to build; any other exit fails the step), replay, report --min-found 50 --mail-once.
#      On tier 0 only the report. The day's stamp (index.db meta `daily_day`) is written only when all of them
#      finished, so a battery stop, a busy GPU or the user coming back retries on a later heavy tick. The
#      re-derive steps run only when this deploy has hayfind/derived.py.
# A tick that is deferred only because the schedule is off runs `removal tidy` (what a command that was cut off left to
# take out of the index, and the index's clean-up, when one is due)
# and `hayfind gc` when due, and nothing else.
#   6. on every tick that isn't deferred: `hayfind gc`, once a day and whenever vectors of a forgotten text wait
#   7. a runs row (kind job, STAT_KEYS["job"]: the tick's mode and reason as it ended); on failure one email.
#
# Every date and time the job writes or compares (its log's name, the run id, the runs row's start, "today" and
# "after 03:00" for the pages retry and the daily steps) is in the index's own zone, which the scheduler reads
# from index.db's meta, else the profile's, the zone a new index takes. A manual run (run/manual-run) never
# defers for the policy, the battery or quiet hours (it runs light); held back by heat or memory pressure it runs
# without the GPU. Exit 76 (battery), 77 (user returned), 78 (stopped by the schedule, the heat, …), exit 5 from a GPU step (GPU busy) and exit 75
# (yielded to a search) are logged as deferred, never as failures. One step failing marks the run failed but doesn't skip
# unrelated later steps; a collect failure stops the run, unless collect's only failure was a source it skipped
# (exit 6), which counts as done. A scheduler that gives no usable answer is a failed
# step: the tick runs light without the GPU (collect and pages only), and the owner is told. Exit 0 unless a step
# failed.
set -uo pipefail
# The time zone (HF_TZ) and the job PATH (HF_PATH) from the profile, through hayfind.config: its zone, else
# the system's; /usr/bin:/bin:/usr/sbin:/sbin plus its tools.extra_path. With no readable profile: the
# system's zone and that base PATH. hf_date is /bin/date in that zone, hf_iso its ISO time with the offset.
HF_TZ=""; HF_PATH="/usr/bin:/bin:/usr/sbin:/sbin"
if _hf="$(/usr/bin/python3 -I -B -c 'import sys
sys.path.insert(0, sys.argv[1])
from hayfind import config as P
e = P.effective(P.load())
v = [e["timezone"], e["path"]]
sys.exit(3) if any("\n" in x for x in v) else print("\n".join(v))' "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)" 2>/dev/null)"; then
  { read -r HF_TZ; read -r HF_PATH; } <<< "$_hf"
fi
[ -n "$HF_PATH" ] || HF_PATH="/usr/bin:/bin:/usr/sbin:/sbin"
hf_date() { if [ -n "$HF_TZ" ]; then TZ="$HF_TZ" /bin/date "$@"; else /bin/date "$@"; fi; }
hf_iso() { local s; s="$(hf_date +%Y-%m-%dT%H:%M:%S%z)"; echo "${s%??}:${s: -2}"; }
export PATH="$HF_PATH"

H="${HAYFIND_HOME:-$HOME/.hayfind}"
LIBEXEC="$(cd "$(dirname "$0")" && pwd -P)"  # this deploy's libexec folder: a swap mid-run doesn't change it
CODE="$(cd "$LIBEXEC/../.." && pwd -P)"        # this deploy's code-<stamp> folder
# The system Python, always run as "$PY" -I -B: no PYTHON* variable, user site-packages or bytecode.
PY=/usr/bin/python3
CLI="$LIBEXEC/hayfind"
MODRUN="$LIBEXEC/hayfind-run"
VENV="${HAYFIND_VENV_PYTHON:-$H/venv/bin/python}"
FAKE=0; [ "${HAYFIND_FAKE_MODELS:-}" = 1 ] && FAKE=1

# The Mac's priority tool. Under fake models only a stand-in runs: _HAYFIND_TASKPOLICY by its absolute path,
# never the real one; unnamed, relative or the real tool: /usr/bin/false.
TASKPOLICY=/usr/sbin/taskpolicy
if [ "$FAKE" = 1 ]; then
  TASKPOLICY=/usr/bin/false
  case "${_HAYFIND_TASKPOLICY:-}" in
    /*) if [ -x "$_HAYFIND_TASKPOLICY" ] && ! [ "$_HAYFIND_TASKPOLICY" -ef /usr/sbin/taskpolicy ]; then
          TASKPOLICY="$_HAYFIND_TASKPOLICY"
        fi ;;
  esac
fi
# What keeps the Mac awake, the same way: under fake models only a stand-in, _HAYFIND_CAFFEINATE, else none.
CAFFEINATE=/usr/bin/caffeinate
if [ "$FAKE" = 1 ]; then
  CAFFEINATE=""
  case "${_HAYFIND_CAFFEINATE:-}" in
    /*) if [ -x "$_HAYFIND_CAFFEINATE" ] && ! [ "$_HAYFIND_CAFFEINATE" -ef /usr/bin/caffeinate ]; then
          CAFFEINATE="$_HAYFIND_CAFFEINATE"
        fi ;;
  esac
fi
WATCH_POLL=10                                  # seconds between the watcher's looks at the Mac
if [ "$FAKE" = 1 ] && [ -n "${_HAYFIND_WATCH_POLL_S:-}" ]; then WATCH_POLL="$_HAYFIND_WATCH_POLL_S"; fi

now_hm() {   # HH:MM in the profile's zone; tests may fix it (fake models only). Only if the scheduler can't answer.
  if [ "$FAKE" = 1 ] && [ -n "${HAYFIND_FAKE_NOW:-}" ]; then echo "$HAYFIND_FAKE_NOW"; return; fi
  hf_date +%H:%M
}
mono() {     # whole seconds on the clock hayfind's own time limits count on (common.deadline_left): SECONDS is the
             # time of day in this bash, so a changed system time moves it. Not time.monotonic(): Apple's 3.9 counts
             # that from each process's own start, and each reading here is a new one. Nothing when python can't say.
  "$PY" -I -B -c 'import time; print(int(time.clock_gettime(time.CLOCK_UPTIME_RAW)))' 2>/dev/null
}
mins() { local t="$1"; echo $(( 10#${t%%:*} * 60 + 10#${t##*:} )); }

SCHED_PY='import sys
sys.path.insert(0, sys.argv[1])
from hayfind import scheduler
sys.exit(scheduler.main(sys.argv[2:]))'
sched() {        # sched ARG…: this deploy's scheduler on the system Python (stdlib: every protected read stays there)
  "$PY" -I -B -c "$SCHED_PY" "$CODE" "$@"
}
sched_exec() {   # the same in place of the shell it runs in: started with &, its pid is the scheduler's own
  exec "$PY" -I -B -c "$SCHED_PY" "$CODE" "$@"
}
# The derived-text store's re-derive queue (hayfind/derived.py), on the system Python like collect: it reads the
# originals and writes the index. Only when this deploy has it.
DERIVED_PY='import sys
sys.path.insert(0, sys.argv[1])
from hayfind import derived
sys.exit(derived.main(sys.argv[2:]))'
derived() {
  "$PY" -I -B -c "$DERIVED_PY" "$CODE" "$@"
}
derived_exec() {   # the same, in place of the shell it runs in
  exec "$PY" -I -B -c "$DERIVED_PY" "$CODE" "$@"
}
HAS_DERIVED=0; [ -f "$CODE/hayfind/derived.py" ] && HAS_DERIVED=1

# ---------------------------------------------------------------- the scheduler's call for this tick
S_STATE=""; S_CODE=""; S_REASON=""; S_ZONE=""; S_TODAY=""; S_NOW_M=""; S_STAMP=""; S_STARTED=""
S_EMBED_MIN=""; S_WAIT_GPU=""; S_DAILY_M=""; S_DETAIL=""; S_MAIN_MODEL=""; S_FIRST_BUILD=""; S_GPU=""
S_RD_MIN=""; S_RD_LIMIT=""; S_NEXT_MODEL=""; S_EMBED_MAIN=""; S_ONLY_OFF=""; S_MAIN_TEXT=""
parse_decision() {   # parse_decision TEXT: the scheduler's name=value lines into the S_* variables
  local k v
  while IFS='=' read -r k v; do
    case "$k" in
      state) S_STATE="$v" ;; code) S_CODE="$v" ;; reason) S_REASON="$v" ;; zone) S_ZONE="$v" ;;
      today) S_TODAY="$v" ;; now_m) S_NOW_M="$v" ;; stamp) S_STAMP="$v" ;; started) S_STARTED="$v" ;;
      embed_minutes) S_EMBED_MIN="$v" ;; wait_gpu) S_WAIT_GPU="$v" ;; daily_after_m) S_DAILY_M="$v" ;;
      detail) S_DETAIL="$v" ;; main_model) S_MAIN_MODEL="$v" ;; first_build) S_FIRST_BUILD="$v" ;;
      gpu) S_GPU="$v" ;; rederive_minutes) S_RD_MIN="$v" ;; rederive_limit) S_RD_LIMIT="$v" ;;
      next_model) S_NEXT_MODEL="$v" ;; embed_main) S_EMBED_MAIN="$v" ;; only_off) S_ONLY_OFF="$v" ;;
      main_text) S_MAIN_TEXT="$v" ;;
    esac
  done <<< "$1"
}
valid_decision() {   # every value in its shape: they go into a file name, arithmetic, argv and the runs row's JSON
  case "$S_STATE" in defer|yield|light|heavy) ;; *) return 1 ;; esac
  case "$S_CODE" in 0|75|76|77) ;; *) return 1 ;; esac
  case "$S_FIRST_BUILD$S_GPU" in 00|01|10|11) ;; *) return 1 ;; esac
  case "$S_EMBED_MAIN$S_ONLY_OFF" in 00|01|10|11) ;; *) return 1 ;; esac
  case "$S_MAIN_TEXT" in first|new) ;; *) return 1 ;; esac
  [[ "$S_REASON" =~ ^[a-z_]{1,40}$ ]] && [[ "$S_ZONE" =~ ^[A-Za-z0-9_+./-]{1,64}$ ]] \
    && [[ "$S_TODAY" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] && [[ "$S_NOW_M" =~ ^[0-9]{1,4}$ ]] \
    && [[ "$S_STAMP" =~ ^[0-9]{8}-[0-9]{6}$ ]] && [[ "$S_STARTED" =~ ^[0-9T:+-]{19,32}$ ]] \
    && [[ "$S_EMBED_MIN" =~ ^[0-9]{1,4}$ ]] && [[ "$S_WAIT_GPU" =~ ^[0-9]{1,4}$ ]] && [[ "$S_DAILY_M" =~ ^[0-9]{1,4}$ ]] \
    && [[ "$S_MAIN_MODEL" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]] && [[ "$S_RD_MIN" =~ ^[0-9]{1,4}$ ]] \
    && [[ "$S_RD_LIMIT" =~ ^[0-9]{1,6}$ ]] && [[ "$S_NEXT_MODEL" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]]
}

# state_dir DIR...: each DIR, a folder inside the state folder ($H), made one level at a time (never with -p, so a
# parent comes before its child) and set to 0700 outright, as `hayfind setup` leaves the state folder's own folders;
# a link to a folder is used as it is, never chmod'ed (that would change the folder it points to). Never the state
# folder itself: only `hayfind setup` makes it, with its Time Machine exclusion, so without it the mkdir fails and
# nothing is made. Returns 1 at the first DIR it can't make, that isn't inside $H, or that has a `..` after $H
# (refused before anything is made for it).
state_dir() {
  local d
  for d in "$@"; do
    case "$d" in "$H"/?*) ;; *) return 1 ;; esac
    case "/${d#"$H"/}/" in */../*) return 1 ;; esac
    [ -d "$H" ] || return 1
    /bin/mkdir -m 700 "$d" 2>/dev/null || [ -d "$d" ] || return 1
    [ -L "$d" ] || /bin/chmod 700 "$d" || return 1
  done
}

state_dir "$H/run"
"$PY" -I -B "$MODRUN" whats_new note >/dev/null 2>&1   # the version from before an upgrade, before anything else runs
/bin/rm -f "$H"/run/stop.[0-9]* "$H"/run/scheduler-[0-9]*.err   # what a killed run left: this one holds job.lock
SCHED_ERR="$H/run/scheduler-$$.err"
RUN_NOW="${_HAYFIND_RUN_NOW:-0}"; [[ "$RUN_NOW" =~ ^[1-9][0-9]{0,9}$ ]] || RUN_NOW=0   # `hayfind run now`'s own pid
dargs=(decide); [ "${_HAYFIND_MANUAL:-0}" = 1 ] && dargs+=(--manual)
[ "$RUN_NOW" = 0 ] || dargs+=(--run-now "$RUN_NOW")
D_OUT="$(sched "${dargs[@]}" 2>"$SCHED_ERR")"; D_RC=$?
parse_decision "$D_OUT"
SCHED_OK=0
if valid_decision && [ "$D_RC" = "$S_CODE" ]; then SCHED_OK=1; fi
if [ "$SCHED_OK" = 1 ]; then
  HF_TZ="$S_ZONE"                              # every time from here on: the index's zone
  TODAY="$S_TODAY"; NOW_M="$S_NOW_M"; RUN_ID="job-$S_STAMP"; STARTED="$S_STARTED"
else   # no usable answer: collect and pages only, no model loads (the readings it needed are unknown)
  S_STATE=light; S_CODE=0; S_REASON=scheduler_error; S_EMBED_MIN=10; S_WAIT_GPU=2; S_DAILY_M=180
  S_MAIN_MODEL=main; S_FIRST_BUILD=0; S_GPU=0; S_RD_MIN=0; S_RD_LIMIT=0; S_NEXT_MODEL=none
  S_EMBED_MAIN=0; S_ONLY_OFF=0; S_MAIN_TEXT=new
  TODAY="$(hf_date +%Y-%m-%d)"; NOW_M=$(mins "$(now_hm)"); RUN_ID="job-$(hf_date +%Y%m%d-%H%M%S)"; STARTED="$(hf_iso)"
fi
export _HAYFIND_JOB_RUN="$RUN_ID"
MODE="$S_STATE"; REASON="$S_REASON"
MAIN_MODEL="$S_MAIN_MODEL"; NEXT_MODEL="$S_NEXT_MODEL"; FIRST_BUILD="$S_FIRST_BUILD"; GPU="$S_GPU"
MAIN_TEXT="$S_MAIN_TEXT"                        # kept up by redecide: collect may have read the first files
CAFF_PID=""

state_dir "$H/logs"
LOG="$H/logs/job-$TODAY.log"
# This run's code folder stays in use until it ends (well over an hour on a heavy tick): a session's deploys
# meanwhile must not prune it, or every later step fails with "can't open file". The marker
# lives under run/, not in the folder, so it never changes the folder's mtime, which deploy.sh orders by.
INUSE="$H/run/code-inuse/$(/usr/bin/basename "$CODE").$$"
state_dir "$H/run" "$H/run/code-inuse" && : > "$INUSE"
trap '/bin/rm -f "$INUSE" "$SCHED_ERR"; [ -z "$CAFF_PID" ] || kill "$CAFF_PID" 2>/dev/null' EXIT

log() { echo "[$(hf_date '+%Y-%m-%d %H:%M:%S')] $*" >> "$LOG"; }

steps_ok=0; steps_failed=0; deferred_battery=0; deferred_gpu=0; deferred_user=0
embed_exit=null; challenger_exit=null; replay_exit=null
STOPPED=""                                     # why the last step that had to end did (scheduler.stop_cause), else empty
FAILED=""
RC=0
HEAVY_STOP=0                                   # 1 once heavy work must stop on this tick (the user came back, …)

run() {   # run NAME CMD… : runs it with output in the job log, sets RC
  local name="$1"; shift
  log "step $name: $*"
  "$@" >> "$LOG" 2>&1
  RC=$?
  log "step $name: exit $RC"
}
gc_when_due() {   # `hayfind gc` once a day, and at once while the vectors of a forgotten text wait for it. Sets RC;
                  # exit 1 when nothing is due
  if [ "$("$PY" -I -B "$CLI" jobmeta get gc_day 2>/dev/null || true)" = "$TODAY" ] &&
     ! "$PY" -I -B "$MODRUN" removal vectors-due 2>> "$LOG"; then
    return 1
  fi
  run gc "$PY" -I -B "$CLI" gc
  [ "$RC" = 0 ] && "$PY" -I -B "$CLI" jobmeta set gc_day "$TODAY" >> "$LOG" 2>&1
  return 0
}
venv() {  # the venv from $HOME, offline
  (cd "$HOME" && HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false "$VENV" -I -B "$@")
}
venv_exec() {   # the same, in place of the shell it runs in: started with &, its pid is the venv process's
  cd "$HOME" || exit 1
  export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
  exec "$VENV" -I -B "$@"
}
run_watched() {   # run_watched KIND NAME CMD… : a step under the scheduler's watch (header); sets RC. KIND is what the
                  # step is held to: heavy, light, or term (heavy, and it never takes the GPU lock: a TERM ends it)
  local kind="$1" name="$2"; shift 2
  local mark="$H/run/stop.$$" pid wpid why
  local wargs=(--kind "$kind"); [ "$kind" = term ] && wargs=(--kind heavy --term)
  [ "$RUN_NOW" = 0 ] || wargs+=(--run-now "$RUN_NOW")
  case "$REASON" in manual*) wargs+=(--manual) ;; esac
  [ "$name" != embed ] || wargs+=(--text "$MAIN_TEXT")   # the main space's: the first index, or new text
  /bin/rm -f "$mark"
  log "step $name: $*"
  "$@" >> "$LOG" 2>&1 &
  pid=$!
  sched_exec watch --pid "$pid" --mark "$mark" --poll "$WATCH_POLL" "${wargs[@]}" >> "$LOG" 2>&1 &
  wpid=$!
  wait "$pid"; RC=$?
  kill "$wpid" 2>/dev/null; wait "$wpid" 2>/dev/null
  if [ -e "$mark" ]; then
    HEAVY_STOP=1
    why="$(/usr/bin/sed -n 's/.*"reason": *"\([a-z_]*\)".*/\1/p' "$mark" 2>/dev/null)"
    [[ "$why" =~ ^[a-z_]{1,40}$ ]] || why=stopped
    STOPPED="$why"
    case "$RC" in
      75|143) case "$why" in                   # it yielded or ended because we asked: judge counts the reason
                user_returned) RC=77 ;; battery) RC=76 ;; *) RC=78 ;;
              esac ;;
      *) [ "$why" != user_returned ] || deferred_user=$((deferred_user+1)) ;;   # it ended on its own meanwhile
    esac
    if [ "$why" = user_returned ]; then
      log "step $name: the user came back; heavy work stops until the next tick"
    else
      log "step $name: asked to stop: $why; heavy work stops until the next tick"
    fi
    /bin/rm -f "$mark"
  fi
  log "step $name: exit $RC"
}
run_heavy() {   # run_heavy NAME ARG… : a heavy tick's GPU step on the venv, watched (header); sets RC
  local name="$1"; shift
  if [ "$MODE" != heavy ]; then
    log "step $name: refused: heavy work on a $MODE tick"; RC=1; return
  fi
  run_watched heavy "$name" venv_exec "$@"
}
VERDICT=""
judge() { # judge NAME RC [gpu]: counts it and sets VERDICT to ok | deferred | failed (never in a subshell:
          # the counters are this shell's variables). Exit 5 means "GPU busy" only for a step that waits for the
          # GPU lock (embed, challenger, replay: pass `gpu`); from collect it is a refused root (a credential
          # store or browser profile under a source), which must fail the run and alert.
  local name="$1" rc="$2" kind="${3:-}"
  [ "$rc" = 5 ] && [ "$kind" != gpu ] && rc=5x
  case "$rc" in
    0)  steps_ok=$((steps_ok+1)); VERDICT=ok ;;
    76) deferred_battery=$((deferred_battery+1)); log "deferred: battery ($name)"; VERDICT=deferred ;;
    77) deferred_user=$((deferred_user+1)); log "deferred: user returned ($name)"; VERDICT=deferred ;;
    78) log "deferred: ${STOPPED:-stopped} ($name)"; VERDICT=deferred ;;
    5)  deferred_gpu=$((deferred_gpu+1)); log "deferred: GPU busy ($name)"; VERDICT=deferred ;;
    75) deferred_gpu=$((deferred_gpu+1)); log "deferred: yielded to a search ($name)"; VERDICT=deferred ;;
    *)  steps_failed=$((steps_failed+1)); FAILED="$FAILED $name(exit $2)"; log "FAILED: $name exit $2"; VERDICT=failed ;;
  esac
}
R_STATE=""; R_CODE=""; R_REASON=""; R_EMBED_MIN=""; R_WAIT_GPU=""; R_RC=""; R_GPU=""; R_MAIN=""; R_RD_MIN=""
redecide() {   # asks the scheduler again in the middle of a heavy tick (--during-heavy), into the R_* variables;
               # R_STATE stays empty when the answer is unusable (a shape, or an exit that isn't its code)
  local out k v text=""
  local dargs=(decide --during-heavy); [ "$RUN_NOW" = 0 ] || dargs+=(--run-now "$RUN_NOW")
  R_GPU=""; R_MAIN=""; R_RD_MIN=""
  R_STATE=""; R_CODE=""; R_REASON=""; R_EMBED_MIN=""; R_WAIT_GPU=""
  out="$(sched "${dargs[@]}" 2>> "$LOG")"; R_RC=$?
  while IFS='=' read -r k v; do
    case "$k" in
      state) R_STATE="$v" ;; code) R_CODE="$v" ;; reason) R_REASON="$v" ;;
      embed_minutes) R_EMBED_MIN="$v" ;; wait_gpu) R_WAIT_GPU="$v" ;;
      gpu) R_GPU="$v" ;; embed_main) R_MAIN="$v" ;; rederive_minutes) R_RD_MIN="$v" ;;
      main_text) text="$v" ;;
    esac
  done <<< "$out"
  [[ "$R_REASON" =~ ^[a-z_]{1,40}$ ]] || R_REASON=""
  [[ "$R_EMBED_MIN" =~ ^[0-9]{1,4}$ ]] || R_EMBED_MIN=10
  [[ "$R_WAIT_GPU" =~ ^[0-9]{1,4}$ ]] || R_WAIT_GPU=2
  [[ "$R_RD_MIN" =~ ^[0-9]{1,4}$ ]] || R_RD_MIN=0
  case "$R_STATE" in defer|yield|light|heavy) ;; *) R_STATE="" ;; esac
  if [ -z "$R_REASON" ] || [ "$R_RC" != "$R_CODE" ]; then R_STATE=""; fi
  if [ -n "$R_STATE" ]; then case "$text" in first|new) MAIN_TEXT="$text" ;; esac; fi
}
still_heavy() {   # still_heavy NAME: may heavy work go on before step NAME? Asks the scheduler again. When not,
                  # heavy work stops for this tick, the deferral is counted once, and R_* hold the answer.
  if [ "$HEAVY_STOP" = 1 ]; then log "step $1: not started: heavy work stopped on this tick"; R_STATE=""; R_RC=""; return 1; fi
  redecide
  if [ "$R_STATE" = heavy ]; then return 0; fi
  HEAVY_STOP=1
  case "$R_RC" in
    77) deferred_user=$((deferred_user+1)); log "deferred: user returned (before $1): heavy work waits for the next tick" ;;
    76) deferred_battery=$((deferred_battery+1)); log "deferred: battery (before $1)" ;;
    75) deferred_gpu=$((deferred_gpu+1)); log "deferred: yielded to a search (before $1)" ;;
    *)  STOPPED="${R_REASON:-no_answer}"; log "heavy work stops before $1: ${R_REASON:-no usable answer} (scheduler exit $R_RC)" ;;
  esac
  return 1
}
set_priority() {   # set_priority -b | -B: this shell into background priority, or out of it; later steps inherit it
  "$TASKPOLICY" "$1" -p $$ >> "$LOG" 2>&1 || log "priority: taskpolicy $1 failed (exit $?); the steps keep launchd's"
}

finish() {
  local ok=1
  [ "$steps_failed" -eq 0 ] || ok=0
  local stats
  stats=$(printf '{"steps_ok": %d, "steps_failed": %d, "embed_exit": %s, "challenger_exit": %s, "replay_exit": %s, "deferred_battery": %d, "deferred_gpu": %d, "deployed": %d, "mode": "%s", "reason": "%s", "deferred_user": %d, "stopped": "%s"}' \
    "$steps_ok" "$steps_failed" "$embed_exit" "$challenger_exit" "$replay_exit" "$deferred_battery" "$deferred_gpu" \
    "${_HAYFIND_DEPLOYED:-0}" "$MODE" "$REASON" "$deferred_user" "$STOPPED")
  "$PY" -I -B "$CLI" record-run --run-id "$RUN_ID" --kind job --started "$STARTED" --ok "$ok" \
    --stats "$stats" >> "$LOG" 2>&1 || log "could not write the runs row"
  log "job $RUN_ID done: ok=$ok $stats"
  if [ "$ok" = 0 ]; then
    "$PY" -I -B "$MODRUN" notify job "index job failed" \
      "Run $RUN_ID: $steps_failed step(s) failed:$FAILED. Steps ok: $steps_ok. Deferred: battery $deferred_battery, GPU $deferred_gpu, user $deferred_user. Log: $LOG" \
      >> "$LOG" 2>&1 || true
    exit 1
  fi
  exit 0
}

log "job $RUN_ID start (code $(basename "$CODE"), deployed=${_HAYFIND_DEPLOYED:-0}, manual=${_HAYFIND_MANUAL:-0}, verify=${_HAYFIND_VERIFY:-0})"
if [ -s "$SCHED_ERR" ]; then log "scheduler stderr:"; /bin/cat "$SCHED_ERR" >> "$LOG"; fi
if [ "$SCHED_OK" = 1 ]; then
  log "scheduler: $MODE ($REASON) · $S_DETAIL"
else
  steps_failed=$((steps_failed+1)); FAILED="$FAILED scheduler(exit $D_RC)"
  log "FAILED: scheduler exit $D_RC, no usable answer: this tick runs light, without the GPU"
fi

if [ "$MODE" = defer ]; then
  if [ "$S_CODE" = 76 ]; then deferred_battery=$((deferred_battery+1)); fi
  if [ "$S_ONLY_OFF" = 1 ]; then
    # The schedule is off and nothing else keeps this tick from working. What the person said yes to taking out leaves
    # the index, and what was taken out is cleaned out of the files all the same, when that is due; no document is read,
    # indexed or embedded. Every other reason (pause, battery, Low Power Mode, quiet hours, heat, memory) waits.
    run tidy "$PY" -I -B "$MODRUN" removal tidy
    [ "$RC" = 0 ] || log "tidy: the clean-up failed (exit $RC); the next tick tries again"
    gc_when_due && [ "$RC" != 0 ] && log "gc: failed (exit $RC); the next tick tries again"
  fi
  log "deferred: $REASON: nothing runs on this tick"
  finish
fi
if [ -n "$CAFFEINATE" ]; then "$CAFFEINATE" -i -w $$ >/dev/null 2>&1 & CAFF_PID=$!; fi
if [ "$MODE" = heavy ]; then set_priority -B; else set_priority -b; fi

# 1. health ------------------------------------------------------------------------------------
/bin/bash "$LIBEXEC/freshness_check.sh" --job >> "$LOG" 2>&1 || log "health: problems found (alerted, continuing)"

# 2. collect ------------------------------------------------------------------------------------
# The /bin/cp fallback, switched on only by the flag file state/apple-raw (made by hand when a run under
# launchd shows /usr/bin/python3 refused on the Group Containers): this bash, which holds the FDA
# grant, copies the stores and their -wal/-shm into stores/raw/, and collect reads those copies.
if [ -f "$H/state/apple-raw" ]; then
  RAW="$H/stores/raw"
  state_dir "$H/stores" "$RAW"
  NOTES_DB="${HAYFIND_NOTES_DB:-$HOME/Library/Group Containers/group.com.apple.notes/NoteStore.sqlite}"
  REM_DIR="${HAYFIND_REM_DIR:-$HOME/Library/Group Containers/group.com.apple.reminders/Container_v1/Stores}"
  raw_ok=1
  dbs=("$NOTES_DB" "$REM_DIR"/Data-*.sqlite)
  if ! may="$("$PY" -I -B "$MODRUN" removal may-copy "${dbs[@]}" 2>> "$LOG")"; then      # one line a store: yes or no
    raw_ok=0; dbs=(); may=""
    log "apple-raw: can't tell which stores are left out, so none is copied"
  fi
  i=0
  for db in ${dbs[@]+"${dbs[@]}"}; do
    i=$((i + 1))
    [ -f "$db" ] || continue
    b="$(/usr/bin/basename "$db")"
    /bin/rm -f "$RAW/$b" "$RAW/$b-wal" "$RAW/$b-shm" "$RAW/$b-journal"
    [ "$(/usr/bin/sed -n "${i}p" <<< "$may")" = yes ] || continue     # left out, or its app is off
    for suf in "" -wal -shm; do
      [ -z "$suf" ] || [ -f "$db$suf" ] || continue
      /bin/cp -p "$db$suf" "$RAW/$b$suf" 2>> "$LOG" || raw_ok=0
    done
  done
  [ "$raw_ok" = 1 ] || log "apple-raw: a /bin/cp failed (see above); collect reports the store it couldn't read"
  export HAYFIND_APPLE_RAW=1
  log "apple-raw: stores copied by bash into $RAW"
fi
args=(collect --incremental)
[ "${_HAYFIND_VERIFY:-0}" = 1 ] && args+=(--verify-access)
run collect "$PY" -I -B "$CLI" "${args[@]}"
if [ "$RC" = 6 ]; then        # only sources it couldn't read were skipped, and collect alerted: the run goes on
  log "collect: skipped the sources it couldn't read (alerted); the run goes on"
  RC=0
fi
judge collect "$RC"
if [ "$VERDICT" = failed ]; then
  log "collect failed: the run stops here"
  finish
fi
if [ -e "$H/run/pause" ]; then                 # paused meanwhile: a collect isn't cut off, but it's the last step
  redecide
  if [ "$R_REASON" = paused ]; then
    HEAVY_STOP=1; STOPPED=paused
    log "deferred: paused: the run stops here"
    finish
  fi
fi

# 3. pages ------------------------------------------------------------------------------------
pargs=(pages fetch --new --max 60)
retry_day=$("$PY" -I -B "$CLI" jobmeta get pages_retry_day 2>/dev/null || true)
if [ "$NOW_M" -ge 180 ] && [ "$retry_day" != "$TODAY" ]; then pargs+=(--retry); fi
run pages "$PY" -I -B "$CLI" "${pargs[@]}"
judge pages "$RC"
if [ "$VERDICT" = ok ]; then
  case " ${pargs[*]} " in *" --retry "*) "$PY" -I -B "$CLI" jobmeta set pages_retry_day "$TODAY" >> "$LOG" 2>&1 ;; esac
fi
run collect-pages "$PY" -I -B "$CLI" collect --source page
judge collect-pages "$RC"
if [ "$HAS_DERIVED" = 1 ]; then   # queues only; the re-derive itself waits for a heavy tick (step 5)
  run rederive-check derived check
  judge rederive-check "$RC"
else
  log "re-derive: this deploy has no hayfind/derived.py: the queue isn't checked"
fi

# 4. embed (main) ------------------------------------------------------------------------------------
ON_BATTERY=""; [ "$RUN_NOW" = 0 ] || ON_BATTERY=--on-battery   # `run now` works on battery too
light_embed() {   # light_embed MINUTES WAIT_GPU: the main space's incremental embed only, never a first build
                  # and never a new space (`--model main` is the space searches use alone; a model's key resolves
                  # to the new space when it shares main's key)
  if [ "$FIRST_BUILD" = 1 ]; then
    log "step embed: not started: the main vector space has never been complete, and its first build runs on heavy ticks only"
    return
  fi
  run_watched light embed venv_exec "$MODRUN" embed run --model main --incremental --wait-gpu "$2" --max-minutes "$1" $ON_BATTERY
  embed_exit=$RC; judge embed "$RC" gpu
}
next_embed() {    # next_embed MINUTES: a heavy tick's new space, built beside main in the minutes the main embed
                  # left, once the main embed ended 0 and heavy work may go on (the scheduler is asked again)
  if [ "$NEXT_MODEL" = none ] || { [ "$embed_exit" != 0 ] && [ "$R_MAIN" != 0 ]; } || [ "$HEAVY_STOP" = 1 ]; then return; fi
  if [ "$1" -lt 1 ]; then
    log "step embed-next: not started: the main embed used this tick's heavy budget ($NEXT_MODEL waits)"
    return
  fi
  still_heavy embed-next || return
  run_heavy embed-next "$MODRUN" embed run --model next --incremental --wait-gpu "$R_WAIT_GPU" --max-minutes "$1" $ON_BATTERY
  judge embed-next "$RC" gpu
}
if [ "$MAIN_MODEL" = none ]; then
  log "step embed: not started: exact search only, the profile runs no embedder (nothing to embed)"
elif [ "$MODE" = yield ]; then
  log "step embed: not started: a search holds or wants the GPU"
  embed_exit=75; judge embed 75 gpu
elif [ "$GPU" != 1 ]; then
  log "step embed: not started: $REASON: no model loads on this tick"
elif [ "$MODE" != heavy ]; then
  light_embed "$S_EMBED_MIN" "$S_WAIT_GPU"
elif still_heavy embed; then
  REASON="$R_REASON"
  if [ "$R_MAIN" = 0 ]; then                   # big jobs may run now, new text not yet
    log "step embed: not started: new text waits for its own time"
    next_embed "$R_EMBED_MIN"
  else
    t_embed="$(mono)"
    S_EMBED_MIN="$R_EMBED_MIN"                 # what is left of the window now, not when the tick began
    run_heavy embed "$MODRUN" embed run --model main --incremental --wait-gpu "$R_WAIT_GPU" --max-minutes "$S_EMBED_MIN" $ON_BATTERY
    embed_exit=$RC; judge embed "$RC" gpu
    t_after="$(mono)"
    if [[ "$t_embed" =~ ^[0-9]+$ && "$t_after" =~ ^[0-9]+$ ]]; then
      next_embed $(( 10#$S_EMBED_MIN - (t_after - t_embed) / 60 ))
    else
      next_embed 0
    fi
  fi
else   # no longer heavy (collect and pages took a while): what the scheduler says now; still_heavy counted it
  case "$R_STATE" in
    yield) MODE=yield; REASON="$R_REASON"; embed_exit=75
           log "step embed: not started: a search holds or wants the GPU" ;;
    light) MODE=light; REASON="$R_REASON"
           log "the tick turns light before the embed: $REASON"
           set_priority -b
           if [ "$R_GPU" = 1 ]; then light_embed "$R_EMBED_MIN" "$R_WAIT_GPU"
           else log "step embed: not started: $REASON: no model loads on this tick"; fi ;;
    *)     MODE=light; REASON="${R_REASON:-no_answer}"
           set_priority -b
           if [ "$R_RC" = 76 ]; then embed_exit=76; fi
           log "step embed: not started: $REASON" ;;
  esac
fi

# 5. heavy ticks only: the re-derive queue, then once a day the daily steps ---------------------------
samples_waiting() {   # the re-derive samples a decision keeps (a kind that waits for its ranks or a retry): their
                      # count; 0 with no store; 1 when the store can't be read read-only (Apple's SQLite can't while
                      # a venv write took its -shm away), so decide --rank looks for itself
  local n
  [ -f "$H/derived.db" ] || { echo 0; return; }
  n="$(/usr/bin/sqlite3 -readonly "$H/derived.db" "SELECT COUNT(*) FROM rederive_sample" 2>/dev/null)"
  [[ "$n" =~ ^[0-9]{1,9}$ ]] && echo "$n" || echo 1
}
case "$REASON" in build_now|run_now) HEAVY_STOP=1 ;; esac   # the person asked for the index, not for the upkeep
if [ "$MODE" = heavy ] && [ "$HAS_DERIVED" = 1 ] && still_heavy rederive; then
  run rederive-gate derived gate
  judge rederive-gate "$RC"
  if [ "$VERDICT" = ok ]; then
    # A kind whose sample a logged search found waits for its ranks: decide --rank compares them on the venv, under
    # the GPU lock (5: busy, deferred). Not on tier 0, where nothing ranks.
    if [ "$MAIN_MODEL" != none ] && [ "$(samples_waiting)" -gt 0 ] && still_heavy rederive-rank; then
      run_heavy rederive-rank "$MODRUN" derived decide --rank --wait-gpu "$R_WAIT_GPU"
      judge rederive-rank "$RC" gpu
    fi
    if still_heavy rederive-apply; then
      run_watched term rederive-apply derived_exec apply --limit "$S_RD_LIMIT" --minutes "$R_RD_MIN"
      judge rederive-apply "$RC"
    fi
  fi
fi
if [ "$MODE" = heavy ] && [ "$HEAVY_STOP" = 0 ] && [ "$NOW_M" -ge "$S_DAILY_M" ]; then
  daily_day=$("$PY" -I -B "$CLI" jobmeta get daily_day 2>/dev/null || true)
  if [ "$daily_day" != "$TODAY" ]; then
    all_ok=1
    if [ "$MAIN_MODEL" = none ]; then
      log "challenger and replay: skipped: exact search only"
    else
      if still_heavy challenger; then
        "$PY" -I -B "$CLI" models challenger-ready >> "$LOG" 2>&1; ready=$?
        case "$ready" in
          0) run_heavy challenger "$MODRUN" embed run --model challenger --incremental
             challenger_exit=$RC
             judge challenger "$RC" gpu; [ "$VERDICT" = ok ] || all_ok=0 ;;
          1) log "challenger: nothing to build (models challenger-ready exit 1), skipped" ;;
          *) judge challenger-ready "$ready"; all_ok=0 ;;
        esac
      else
        all_ok=0
      fi
      if [ "$all_ok" = 1 ] && still_heavy replay; then
        run_heavy replay "$MODRUN" replay run
        replay_exit=$RC
        judge replay "$RC" gpu; [ "$VERDICT" = ok ] || all_ok=0
      else
        all_ok=0
      fi
    fi
    if [ "$all_ok" = 1 ]; then
      run report "$PY" -I -B "$CLI" report --min-found 50 --mail-once
      judge report "$RC"; [ "$VERDICT" = ok ] || all_ok=0
    fi
    if [ "$all_ok" = 1 ]; then
      "$PY" -I -B "$CLI" jobmeta set daily_day "$TODAY" >> "$LOG" 2>&1
      log "daily steps done for $TODAY"
    fi
  fi
fi
# On every schedule, not only on a heavy tick: once a day, and at once while the vectors of a forgotten text wait.
if gc_when_due; then judge gc "$RC"; fi

finish
