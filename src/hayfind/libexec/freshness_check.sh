#!/bin/bash
# freshness_check.sh — a dead job can't report itself, so a second one watches it.
#
#   freshness_check.sh          the freshness job (<prefix>.freshness, daily; `hayfind setup` renders it), run
#                               from the installed package, or from the deployed copy when the package sits in
#                               a synced or protected folder. Alerts when: the newest ok `job` run that
#                               wasn't deferred is older than 30 h, but for a pause; the first index or new
#                               text waited through two nights (or two days) and nothing of it was done; the
#                               index job (<prefix>.index) isn't loaded; a pinned model's weights are missing;
#                               the state folder is gone. Prints "fresh" and exits 0 when none of that holds.
#   freshness_check.sh --job    the index job's health step (the deployed copy): the weights, and the freshness
#                               and server jobs loaded. Alerts, and always exits 0 (the job continues).
#
# <prefix> is the profile's launchd.label_prefix. Only bash, /usr/bin/sqlite3 and /usr/bin/python3 running
# notify.py from this file's own package, so the freshness job shares nothing with a broken venv or Homebrew.
# Each problem is its own alert signature, sent at most once a day. The weight check is
# models.weights_present's, in shell, for the models the profile runs only (none on the exact tier): the
# pinned snapshot folder exists, and its config and every weight file resolve to non-empty, non-dataless blobs.
set -uo pipefail
export PATH="/usr/bin:/bin:/usr/sbin:/sbin"   # Apple binaries only, whatever the profile adds
# The time zone (HF_TZ) and the job PATH (HF_PATH) from the profile, through hayfind.config: its zone, else
# the system's; /usr/bin:/bin:/usr/sbin:/sbin plus its tools.extra_path. With no readable profile: the
# system's zone and that base PATH. hf_date is /bin/date in that zone, hf_iso its ISO time with the offset.
# HF_PREFIX is the profile's launchd label prefix; HF_MODELS the model keys it runs, space-separated: none on
# the exact tier, else models.embedder, .challenger and .reranker, and the space the index searches now (the
# key vec/main.json records, while a new embedder is built beside it); HF_PLUGINS its plug-in folders, one per
# line. With no readable profile, no model is checked (the index job fails on it and goes stale, which alerts).
HF_TZ=""; HF_PATH="/usr/bin:/bin:/usr/sbin:/sbin"; HF_PREFIX=""; HF_MODELS=""; HF_PLUGINS=""
if _hf="$(/usr/bin/python3 -I -B -c 'import json, os, sys
sys.path.insert(0, sys.argv[1])
from hayfind import config as P
e = P.effective(P.load())
keys = []
if e["tier"] != "exact":
    keys = [e["models.embedder"], e["models.challenger"], e["models.reranker"]]
    try:
        with open(os.path.join(P.state_home(), "vec", "main.json"), encoding="utf-8") as f:
            keys.append(json.load(f).get("key"))
    except (OSError, ValueError, AttributeError):
        pass
keys = [k for i, k in enumerate(keys) if isinstance(k, str) and k.strip() and k not in keys[:i]]
v = [e["timezone"], e["path"], e["launchd.label_prefix"], " ".join(k.replace(" ", "_") for k in keys)]
v += list(e["plugin_paths"])
sys.exit(3) if any("\n" in x for x in v) else print("\n".join(v))' "$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)" 2>/dev/null)"; then
  { read -r HF_TZ; read -r HF_PATH; read -r HF_PREFIX; read -r HF_MODELS; HF_PLUGINS="$(/bin/cat)"; } <<< "$_hf"
fi
[ -n "$HF_PREFIX" ] || HF_PREFIX="io.github.razorii.hayfind"
INDEX_LABEL="$HF_PREFIX.index"; SERVER_LABEL="$HF_PREFIX.server"; FRESH_LABEL="$HF_PREFIX.freshness"
[ -n "$HF_PATH" ] || HF_PATH="/usr/bin:/bin:/usr/sbin:/sbin"
hf_date() { if [ -n "$HF_TZ" ]; then TZ="$HF_TZ" /bin/date "$@"; else /bin/date "$@"; fi; }
hf_iso() { local s; s="$(hf_date +%Y-%m-%dT%H:%M:%S%z)"; echo "${s%??}:${s: -2}"; }

MODE=fresh; [ "${1:-}" = "--job" ] && MODE=job
HERE="$(cd "$(dirname "$0")" && pwd)"
PKG="$(cd "$HERE/.." && pwd)"
H="${HAYFIND_HOME:-$HOME/.hayfind}"
HF="${HF_HUB_CACHE:-${HF_HOME:-$HOME/.cache/huggingface}/hub}"
FAKE=0; [ "${HAYFIND_FAKE_MODELS:-}" = 1 ] && FAKE=1
LAUNCHCTL=/bin/launchctl
if [ "$FAKE" = 1 ]; then   # under fake models only the stand-in, never the real launchctl (unnamed: /usr/bin/false)
  LAUNCHCTL="${_HAYFIND_LAUNCHCTL:-/usr/bin/false}"
  case "$LAUNCHCTL" in   # used by the absolute path it resolves to on this PATH; anything else is /usr/bin/false
    /*) ;;
    -*|*$'\n'*) LAUNCHCTL=/usr/bin/false ;;
    *) LAUNCHCTL="$(type -P "$LAUNCHCTL" || echo /usr/bin/false)" ;;
  esac
  case "$LAUNCHCTL" in /*) ;; *) LAUNCHCTL=/usr/bin/false ;; esac
  if [ "$LAUNCHCTL" -ef /bin/launchctl ]; then LAUNCHCTL=/usr/bin/false; fi
fi
MAX_AGE_H=30

# The pinned rows of models.py's MODELS and RERANKERS, by key: "key repo revision". Only the rows HF_MODELS
# names are checked. test_s_freshness_models checks every row against models.py, and that it has all of them.
PINS="nemotron3-8b nvidia/Nemotron-3-Embed-8B-BF16 d1f2f25730bbd775b99b29185134bc86653bf2d1
f2llm-v2-4b codefuse-ai/F2LLM-v2-4B 3e5652543fb453386a9bba24d82702da4f3a0427
f2llm-v2-0.6b codefuse-ai/F2LLM-v2-0.6B 8786315a8711c242ee03ec67c74dd9ad0a61e2cf
voyage-4-nano MongoDB/voyage-4-nano 433ece5e27a1611e9360dd7134ecaaf79fb3681d
nemotron35-rerank-8b nvidia/Nemotron-3.5-Rerank-8B-BF16 f88f8d9104726747791283ab156d2fcdb29e90a7"

# hayfind-run, notify.py, the package modules it imports, the plug-in modules it may load (a plug-in notify
# backend) and the helpers plug-ins put in vendor/ must be real files before python opens them: under launchd an evicted file fails with EDEADLK
# instead of downloading. The package's list is notify's imports (a test checks it covers every one). (The
# profile read runs before this step; the profile is outside any synced folder.)
materialise() {
  local f="$1" b i=0
  [ -e "$f" ] || return 0
  b=$(/usr/bin/stat -f %b "$f" 2>/dev/null || echo 1)
  [ "$b" -eq 0 ] || return 0
  [ "$FAKE" = 1 ] || /usr/bin/brctl download "$f" 2>/dev/null
  while [ "$i" -lt 15 ]; do
    b=$(/usr/bin/stat -f %b "$f" 2>/dev/null || echo 1)
    [ "$b" -gt 0 ] && return 0
    /bin/sleep 2; i=$((i+1))
  done
}
for f in "$HERE/hayfind-run" "$PKG/__init__.py" "$PKG/notify.py" "$PKG/common.py" \
         "$PKG/sources.py" "$PKG/schema.py" "$PKG/records.py" "$PKG/results.py" "$PKG/config.py" "$PKG/registry.py" \
         "$PKG/hooks.py" "$PKG/statefolder.py" "$PKG/when.py" "$PKG/scheduler.py" "$PKG/whats_new.py" \
         "$PKG/newcommands.py" "$PKG/../vendor/"*.py; do
  materialise "$f"
done
while IFS= read -r d; do
  [ -n "$d" ] || continue
  for f in "$d"/*.py; do materialise "$f"; done
done <<< "$HF_PLUGINS"

PROBLEMS=0
alert() {   # signature-subject body
  PROBLEMS=$((PROBLEMS+1))
  echo "PROBLEM: $1 — $2"
  /usr/bin/python3 -I -B "$HERE/hayfind-run" notify freshness "$1" "$2"
}
when() { /usr/bin/python3 -I -B "$HERE/hayfind-run" when "$@"; }   # hayfind/when.py: missed, told, paused

dataless_target() {   # follows the snapshot's symlink to its blob
  local flags
  flags=$(/usr/bin/stat -L -f %f "$1" 2>/dev/null) || return 0
  [ $(( flags & 0x40000000 )) -ne 0 ]
}

check_weights() {
  local key repo rev dir w n missing=""
  [ -n "$HF_MODELS" ] || return 0
  while read -r key; do
    [ -n "$key" ] || continue
    read -r repo rev <<< "$(printf '%s\n' "$PINS" | /usr/bin/awk -v k="$key" '$1 == k { print $2, $3; exit }')"
    if [ -z "$repo" ]; then missing="$missing $key(no pinned revision known here)"; continue; fi
    dir="$HF/models--${repo%%/*}--${repo#*/}/snapshots/$rev"
    if [ ! -d "$dir" ] || [ ! -s "$dir/config.json" ] || dataless_target "$dir/config.json"; then
      missing="$missing $repo@${rev:0:8}"; continue
    fi
    n=0
    for w in "$dir"/*.safetensors; do
      [ -e "$w" ] || continue
      n=$((n+1))
      if [ ! -s "$w" ] || dataless_target "$w"; then missing="$missing $repo@${rev:0:8}"; n=-1000; break; fi
    done
    [ "$n" -gt 0 ] || { case "$missing" in *"$repo@"*) ;; *) missing="$missing $repo@${rev:0:8}" ;; esac; }
  done < <(printf '%s\n' "$HF_MODELS" | /usr/bin/tr ' ' '\n')
  if [ -n "$missing" ]; then
    alert "model weights missing" "Pinned weights are missing or incomplete in $HF:$missing. Nothing downloads them on its own (every process runs offline): download them again with \`hayfind setup --models\`."
  fi
}

loaded() { "$LAUNCHCTL" print "gui/$(id -u)/$1" > /dev/null 2>&1; }

if [ ! -d "$H" ]; then
  alert "state folder gone" "$H doesn't exist, so nothing is indexed and nothing searches by meaning. Make it again with \`hayfind setup --no-deploy\`; \`hayfind doctor\` then says what else is missing."
  [ "$MODE" = job ] && exit 0
  exit 1
fi

check_weights

if [ "$MODE" = fresh ]; then
  loaded "$INDEX_LABEL" || alert "index agent not loaded" "$INDEX_LABEL isn't loaded, so the index stops updating. Load it with \`hayfind setup --load all\`."
  if [ ! -f "$H/index.db" ]; then
    alert "no index" "$H/index.db doesn't exist: the index job has never collected."
  else
    # Work that waited through two nights (or two days) with nothing of it done: once, until something moves on. It
    # names the reason, so a job that ran and only had to wait isn't called dead or stale as well.
    missed="$(when missed)"
    if [ -n "$missed" ]; then alert "${missed%%$'\n'*}" "${missed#*$'\n'}" && when told; fi
    # The newest ok job run that did work: a deferred tick (stats.mode "defer") writes ok 1 and collects
    # nothing. Newest by instant, not by text (offsets differ when the zone changed). A read-only open can't
    # read a WAL index that lost its -shm (a venv writer closed it last), so that case opens plainly.
    q="SELECT started FROM runs WHERE kind='job' AND ok=1 AND COALESCE(CASE WHEN json_valid(stats) THEN json_extract(stats, '\$.mode') END, '') <> 'defer' ORDER BY julianday(started) DESC, rowid DESC LIMIT 1"
    last=$(/usr/bin/sqlite3 -readonly "$H/index.db" "$q" 2>/dev/null) || last=$(/usr/bin/sqlite3 "$H/index.db" "$q" 2>/dev/null) || last=""
    if [ -n "$missed" ]; then :
    elif [ -z "$last" ]; then
      alert "index job never succeeded" "The runs table has no successful index job yet."
    else
      age=$(/usr/bin/python3 -I -B -c 'import sys, datetime as d
t = d.datetime.fromisoformat(sys.argv[1])
if not t.tzinfo:                                     # no offset: a time in the profile zone
    import zoneinfo
    t = t.replace(tzinfo=zoneinfo.ZoneInfo(sys.argv[2])) if sys.argv[2] else t.astimezone()
print(int((d.datetime.now(d.timezone.utc) - t).total_seconds() // 3600))' "$last" "$HF_TZ" 2>/dev/null || echo 9999)
      if [ "$age" -gt "$MAX_AGE_H" ] && ! when paused "$age"; then
        alert "index job stale" "The last successful index job started $age h ago ($last), more than $MAX_AGE_H h. The Mac may have been asleep or away from power; if it was on, check ~/Library/Logs/hayfind/launchd.err.log and the newest job log."
      fi
    fi
  fi
else
  loaded "$FRESH_LABEL" || alert "freshness agent not loaded" "$FRESH_LABEL isn't loaded, so a dead index job would go unnoticed. Load it with \`hayfind setup --load all\`."
  loaded "$SERVER_LABEL" || alert "server agent not loaded" "$SERVER_LABEL isn't loaded: searches fall back to a directly spawned server at the caller's priority. Load it with \`hayfind setup --load server\`."
fi

# After an upgrade nobody has looked at: one notification, a day later. It isn't a problem, so nothing here counts it.
[ "$MODE" = fresh ] && /usr/bin/python3 -I -B "$HERE/hayfind-run" whats_new notice >/dev/null 2>&1

if [ "$PROBLEMS" -eq 0 ]; then
  [ "$MODE" = fresh ] && echo "fresh" || echo "health ok"
  exit 0
fi
[ "$MODE" = job ] && exit 0
exit 1
