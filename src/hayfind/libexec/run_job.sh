#!/bin/bash
# run_job.sh: the index job's bootstrap, started by its LaunchAgent every 15 minutes (docs/contracts.md 4.4).
#
# It does only this:
#   1. No window: it runs at any hour. What a tick does (defer, yield, light or heavy) is the scheduler's call
#      (hayfind/scheduler.py), made in job_steps.sh before any step. A run/manual-run is consumed by the run that
#      finds it: that run never defers, and `verify` in it makes the collect step pass --verify-access, which
#      proves the job's own Full Disk Access.
#   2. Single instance: /usr/bin/lockf on run/job.lock around the rest (another run → exit 0), so a heavy run
#      longer than 15 minutes just skips the ticks it spans.
#   3. Materialises deploy.sh (a file a synced folder evicted is downloaded first), then runs it. A failed
#      deploy keeps the previous code and says so by email; the job runs on that code.
#   4. exec's the DEPLOYED job_steps.sh, so nothing after this line is read from iCloud except by the
#      collector, which handles eviction itself.
#
# What it expects of its LaunchAgent (setup renders the plist; scheduler.AGENT_KEYS and AGENT_ABSENT_KEYS):
#   - ProgramArguments: /bin/bash <this file>. A setup hook may wrap it (a plug-in whose code lives in a synced
#     folder adds a guard that downloads an evicted file first); the core's template doesn't. bash, so the job
#     keeps the Full Disk Access /bin/bash holds under launchd; every protected read below it stays stdlib on
#     /usr/bin/python3, the scheduler's included, and only Apple binaries run in between.
#   - StartInterval 900 and RunAtLoad false. No StartCalendarInterval or KeepAlive: launchd has no idle or power
#     key, so the job decides for itself on every tick.
#   - No ProcessType, Nice or LowPriorityIO: job_steps.sh sets its own priority (background for light and yield
#     ticks, normal for heavy ones), which every step inherits.
#   - WorkingDirectory ~; stdout and stderr in ~/Library/Logs/hayfind/; EnvironmentVariables PATH
#     /usr/bin:/bin:/usr/sbin:/sbin, LANG, HF_HUB_OFFLINE=1, and HAYFIND_HOME and HAYFIND_PROFILE when they
#     aren't the defaults.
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
HERE="$(cd "$(dirname "$0")" && pwd)"
FAKE=0; [ "${HAYFIND_FAKE_MODELS:-}" = 1 ] && FAKE=1

log() { echo "[$(hf_date '+%Y-%m-%d %H:%M:%S')] run_job: $*" >&2; }

alert() {   # kind subject body: through the deployed notify.py when there is one
  if [ -f "$H/code/hayfind/notify.py" ]; then
    /usr/bin/python3 -I -B "$H/code/hayfind/libexec/hayfind-run" notify "$1" "$2" "$3" >&2 || true
  else
    log "ALERT (no notify.py yet): $2 — $3"
  fi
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

if [ "${1:-}" != "__locked" ]; then
  [ -d "$H" ] || { log "$H doesn't exist (\`hayfind setup\` hasn't run): nothing to do"; exit 0; }
  state_dir "$H/run"
  /usr/bin/lockf -s -t 0 "$H/run/job.lock" /bin/bash "$0" __locked
  rc=$?
  if [ "$rc" -eq 75 ]; then log "another run holds run/job.lock: nothing to do"; exit 0; fi
  exit "$rc"
fi

# ---------------------------------------------------------------- holding job.lock
VERIFY=0; MANUAL=0
if [ -e "$H/run/manual-run" ]; then
  MANUAL=1
  /usr/bin/grep -q verify "$H/run/manual-run" 2>/dev/null && VERIFY=1
  /bin/rm -f "$H/run/manual-run"
  log "manual run$( [ "$VERIFY" = 1 ] && echo ' (verify: collect --verify-access)')"
fi

RUN_NOW=0                                      # the pid of the `hayfind run now` that asked for this run
if [ -e "$H/run/run-now" ]; then
  RUN_NOW="$(/usr/bin/sed -n 's/^.*"pid": \([1-9][0-9]*\).*$/\1/p' "$H/run/run-now" 2>/dev/null)"
  /bin/rm -f "$H/run/run-now"
  case "$RUN_NOW" in ''|*[!0-9]*) RUN_NOW=0 ;; esac
  if [ "$RUN_NOW" != 0 ] && ! kill -0 "$RUN_NOW" 2>/dev/null; then RUN_NOW=0; fi
  [ "$RUN_NOW" = 0 ] || log "asked for by \`hayfind run now\` (pid $RUN_NOW)"
fi

# An evicted deploy.sh (code in a synced folder) would kill bash at exec, silently: download it first.
DEPLOY="$HERE/deploy.sh"
TRIES=15; NAP=2
if [ "$FAKE" = 1 ] && [ -n "${_HAYFIND_SELFHEAL_TRIES:-}" ]; then TRIES="$_HAYFIND_SELFHEAL_TRIES"; NAP=0; fi
dataless() {
  if [ "$FAKE" = 1 ] && [ -n "${_HAYFIND_FAKE_DATALESS:-}" ]; then
    case "$1" in *"$_HAYFIND_FAKE_DATALESS"*) return 0 ;; esac
  fi
  b=$(/usr/bin/stat -f %b "$1" 2>/dev/null || echo 1)
  [ "$b" -eq 0 ]
}
if dataless "$DEPLOY"; then
  log "self-heal: $DEPLOY was iCloud-evicted; downloading"
  [ "$FAKE" = 1 ] || /usr/bin/brctl download "$DEPLOY" 2>/dev/null
  i=0
  while [ "$i" -lt "$TRIES" ] && dataless "$DEPLOY"; do /bin/sleep "$NAP"; i=$((i+1)); done
fi

DEPLOYED=0; DEPLOY_RC=0
if dataless "$DEPLOY"; then
  DEPLOY_RC=1
  log "self-heal FAILED: $DEPLOY still dataless after $((TRIES*NAP)) s"
  alert deploy "deploy.sh is stuck in iCloud" "deploy.sh stayed dataless for $((TRIES*NAP)) s, so the index job didn't deploy. It runs on the previous code if there is one."
else
  out=$(/bin/bash "$DEPLOY" 2>&1); DEPLOY_RC=$?
  printf '%s\n' "$out" >&2
  case "$out" in *"deploy: deployed code-"*) DEPLOYED=1 ;; esac
  if [ "$DEPLOY_RC" -ne 0 ]; then
    alert deploy "deploy failed" "deploy.sh exited $DEPLOY_RC; the previous code stays and the index job runs on it. Its message is in ~/Library/Logs/hayfind/launchd.err.log."
  fi
fi

[ -f "$H/code/hayfind/libexec/job_steps.sh" ] || { log "no deployed code at $H/code: nothing to run"; exit 1; }
export _HAYFIND_VERIFY="$VERIFY" _HAYFIND_MANUAL="$MANUAL" _HAYFIND_DEPLOYED="$DEPLOYED" _HAYFIND_DEPLOY_RC="$DEPLOY_RC"
export _HAYFIND_RUN_NOW="$RUN_NOW"
exec /bin/bash "$H/code/hayfind/libexec/job_steps.sh"
