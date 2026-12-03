#!/bin/bash
# build_full.sh KEY — the first full embed of one model (main | challenger | a MODELS key), from the deployed
# copy. A long one-off job: start it in the background, or under a job watcher; it needs no one at the Mac.
#
# Loops `hayfind-run embed run --model KEY --full --wait-gpu 0` (the embed is resumable by construction: its work
# list is "texts with no vector yet"):
#   exit 0   done, the loop ends
#   exit 75  yielded to a search → `hayfind gpu wait-free`, then again
#   exit 76  on battery → `hayfind wait-ac` (holds no lock and no model), then again, so a search on battery
#            during the build finds the GPU free
#   exit 5   GPU busy (a search server or another model process holds it) → gpu wait-free, then again
#   other    ends the job with that code
#   exit 2   no venv (tier 0 needs none; the model tiers make it with `hayfind setup --venv`)
set -uo pipefail
export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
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

KEY="${1:-}"
[ -n "$KEY" ] || { echo "usage: build_full.sh main|challenger|KEY" >&2; exit 2; }
H="${HAYFIND_HOME:-$HOME/.hayfind}"
# Each pass runs the CURRENT deployed copy (the symlink, not this file's own folder): a build takes hours, and
# deploy.sh keeps only the two previous code-* folders.
CODE="$H/code"
# The system Python, always run as "$PY" -I -B: no PYTHON* variable, user site-packages or bytecode.
PY=/usr/bin/python3
VENV="${HAYFIND_VENV_PYTHON:-$H/venv/bin/python}"
NAP=5; [ "${HAYFIND_FAKE_MODELS:-}" = 1 ] && NAP="${_HAYFIND_LOOP_SLEEP:-0}"
[ -x "$VENV" ] || { echo "build_full $KEY: no venv at $VENV: run \`hayfind setup --venv\`" >&2; exit 2; }

say() { echo "[$(hf_date '+%Y-%m-%d %H:%M:%S')] build_full $KEY: $*"; }

n=0
while :; do
  n=$((n+1))
  say "pass $n"
  (cd "$HOME" && HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false \
     "$VENV" -I -B "$CODE/hayfind/libexec/hayfind-run" embed run --model "$KEY" --full --wait-gpu 0)
  rc=$?
  case "$rc" in
    0)  say "done after $n pass(es)"; exit 0 ;;
    75) say "yielded to a search; waiting for the GPU"; "$PY" -I -B "$CODE/hayfind/libexec/hayfind" gpu wait-free ;;
    5)  say "GPU busy; waiting for it"; "$PY" -I -B "$CODE/hayfind/libexec/hayfind" gpu wait-free ;;
    76) say "on battery; waiting for AC (no lock, no model held)"; "$PY" -I -B "$CODE/hayfind/libexec/hayfind" wait-ac ;;
    *)  say "embed exited $rc; stopping"; exit "$rc" ;;
  esac
  /bin/sleep "$NAP"
done
