#!/bin/bash
# deploy.sh — copy the package, and the plug-in folders the profile names, out of any synced folder into
# <state>/code-<stamp>/ and swap the `code` symlink to it, only when a source changed.
#
#   the package (no __pycache__, *.pyc, .DS_Store)            → code/hayfind/
#   each folder in the profile's plugin_paths (the same)      → code/plugins/<id>/ (id: 12 hex of its path)
#   each file a plug-in module's DEPLOY_FILES names           → code/<the path it names>
#
# The package is the one this script sits in. Run from a deploy (code-<stamp>/hayfind/libexec), it is the
# package that deploy was made from (DEPLOYED.json's "source"), while that is still there, so the jobs, which
# run the deployed copy when the package sits in a synced or protected folder, still pick up its changes.
# The plug-in folders are always the profile's own, never the copies a deploy's config maps them to.
# DEPLOYED.json's "plugins" maps each plug-in folder to its copy. DEPLOY_FILES is the deploy hook: a
# module-level literal in a plug-in folder's module (as the registry loads them: *.py, not _* or test_*),
# {"<path in code/>": "<absolute or ~/ source file>"}, read with ast and never run. A path in code/ is
# relative and plain (no empty, "." or ".." part) and lies outside hayfind/ and plugins/.
#
# 1. Every source is materialised first (the house self-heal: brctl download, up to 30 s). One still
#    dataless, or missing, a plug-in folder that can't be listed and a DEPLOY_FILES entry that can't be used
#    each abort the deploy (exit 1) and keep the current `code`.
# 2. Only when something changed: sha256 of every source against code/SOURCES.sha256. Equal → exit 0
#    "up to date", nothing written, so a warm server keeps running.
# 3. Otherwise /bin/cp -p into a new code-<stamp>/, verified by hash, with DEPLOYED.json (the sources map,
#    tree_hash, deployed_at, the source package, the plug-in copies, and the git commit when the caller asks
#    for it and the package sits in a git work tree).
# 4. Atomic swap: ln -s code-<stamp> code.tmp && mv -fh code.tmp code. macOS `mv -h` renames over the
#    symlink without following it, so `code` always exists. The two previous code-* folders are kept (a
#    running server or job may still execute from one); older ones are deleted, except one a running
#    job or server has marked in run/code-inuse/.
#
# Callers: run_job.sh, `hayfind setup`, `hayfind deploy`, the command line's auto-deploy. Apple binaries and
# /usr/bin/python3 only; it never writes outside the state folder, and never creates it (`hayfind setup`
# does, with its Time Machine exclusion). Exit: 0 up to date or deployed · 1 aborted (the old code stays).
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

H="${HAYFIND_HOME:-$HOME/.hayfind}"
ROOT_SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"   # the folder holding this package
FAKE=0; [ "${HAYFIND_FAKE_MODELS:-}" = 1 ] && FAKE=1

say() { echo "deploy: $*"; }
err() { echo "deploy: $*" >&2; }

if [ ! -d "$H" ]; then                          # the words of statefolder.missing_text
  if [ -e "${HAYFIND_PROFILE:-$HOME/.config/hayfind/profile.json}" ]; then
    err "$H doesn't exist: \`hayfind setup --no-deploy\` creates it, with its Time Machine exclusion"
  else
    err "hayfind isn't set up yet: run \`hayfind setup\` in Terminal"
  fi
  exit 1
fi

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

# One deploy at a time (the index job and a session's `hayfind deploy` can meet).
if [ -z "${_HAYFIND_DEPLOY_LOCKED:-}" ]; then
  state_dir "$H/run"
  export _HAYFIND_DEPLOY_LOCKED=1
  exec /usr/bin/lockf -k -t 300 "$H/run/deploy.lock" /bin/bash "$0" "$@"
fi

# ---------------------------------------------------------------- the package: this one, or a deploy's source
PKG="$ROOT_SELF/hayfind"
SELF=0                       # 1: a deploy redeploying itself, because its source is gone or out of reach
H_REAL="$(cd "$H" && pwd -P)"
case "$ROOT_SELF/" in
  "$H_REAL"/*)
    rec=$(/usr/bin/python3 -I -B -c 'import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        v = json.load(f).get("source")
    print(v if isinstance(v, str) and "\n" not in v else "")
except Exception:
    pass' "$ROOT_SELF/DEPLOYED.json" 2>/dev/null)
    if [ -n "$rec" ] && [ -f "$rec/__init__.py" ] && [ -d "$rec/libexec" ]; then PKG="$rec"; else SELF=1; fi ;;
esac

# ---------------------------------------------------------------- the source list (src → path in code/)
SRC=(); DST=(); PLUGIN_DIRS=(); PLUGIN_SLOTS=()
add() { SRC+=("$1"); DST+=("$2"); }
# The package, every file below it in C order, less bytecode and Finder litter.
tree_files() {   # tree_files DIR: relative paths, one per line
  [ -d "$1" ] || return 0
  (cd "$1" && /usr/bin/find . -type f ! -name '*.pyc' ! -name '.DS_Store' ! -path '*/__pycache__/*' \
     | /usr/bin/sed 's|^\./||' | LC_ALL=C /usr/bin/sort)
}
while IFS= read -r rel; do
  [ -n "$rel" ] && add "$PKG/$rel" "hayfind/$rel"
done < <(tree_files "$PKG")
[ "${#SRC[@]}" -gt 10 ] || { err "no engine files found under $PKG"; exit 1; }

# The plug-in folders and the files their DEPLOY_FILES name, planned by /usr/bin/python3 from the profile:
# "P<TAB>folder<TAB>plugins/<id>" and "F<TAB>source<TAB>path in code/" lines. Any problem aborts the deploy.
PLAN=$(/usr/bin/python3 -I -B - "$ROOT_SELF" <<'PY'
import ast, hashlib, os, sys
sys.path.insert(0, sys.argv[1])
from hayfind import config as P


def stop(msg):
    sys.stderr.write("deploy: %s\n" % msg)
    sys.exit(1)


def line(*parts):
    for x in parts:
        if any(c in x for c in "\t\n\r"):
            stop("a path holds a tab or a line break: %r" % x)
    print("\t".join(parts))


def plain(dest):
    parts = dest.split("/")
    return (not dest.startswith(("/", "~")) and all(p not in ("", ".", "..") for p in parts)
            and parts[0] not in ("hayfind", "plugins") and dest not in ("DEPLOYED.json", "SOURCES.sha256"))


def hooks(folder, taken):
    for n in sorted(os.listdir(folder)):
        p = os.path.join(folder, n)
        if not n.endswith(".py") or n.startswith(("_", "test_")) or not os.path.isfile(p):
            continue
        try:
            with open(p, "rb") as f:
                tree = ast.parse(f.read(), filename=p)
        except (OSError, SyntaxError, ValueError) as e:
            stop("the plug-in module %s can't be read: %s" % (p, e))
        for node in tree.body:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(
                node, ast.AnnAssign) else []
            if not any(isinstance(t, ast.Name) and t.id == "DEPLOY_FILES" for t in targets):
                continue
            try:
                val = ast.literal_eval(node.value)
            except (ValueError, TypeError, SyntaxError):
                stop("%s: DEPLOY_FILES is no literal" % p)
            if not isinstance(val, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                    for k, v in val.items()):
                stop("%s: DEPLOY_FILES maps a path in code/ to a source file, both strings" % p)
            for dest, src in sorted(val.items()):
                if not plain(dest):
                    stop("%s: DEPLOY_FILES names %r, which isn't a plain path outside hayfind/ and plugins/"
                         % (p, dest))
                src = P.expand(src)
                if not os.path.isabs(src):
                    stop("%s: DEPLOY_FILES[%r] isn't an absolute or ~/ path" % (p, dest))
                if dest in taken:
                    stop("%s: DEPLOY_FILES names %r, which %s names too" % (p, dest, taken[dest]))
                taken[dest] = p
                line("F", src, dest)


try:
    raw = P.load().get("plugin_paths")
except P.ProfileError as e:
    stop("the profile can't be used: %s" % e)
# The profile's own folders, ~ expanded. Never path_list's answer: run from a deploy, that names the deploy's own
# copies, and planning from those would make a new deploy on every run, one copy behind the folder.
folders = [P.expand(x) for x in ([raw] if isinstance(raw, str) else (raw or []))]
seen, taken = set(), {}
for folder in folders:
    folder = os.path.abspath(folder)
    if folder in seen:
        continue
    seen.add(folder)
    slot = "plugins/" + hashlib.sha256(folder.encode("utf-8")).hexdigest()[:12]
    try:
        os.listdir(folder)
    except OSError as e:
        stop("the plug-in folder %s can't be listed (%s)" % (folder, e.strerror or e))
    line("P", folder, slot)
    files = []
    for dp, dns, fns in os.walk(folder, onerror=lambda e: stop("the plug-in folder %s can't be listed (%s)"
                                                                % (e.filename, e.strerror))):
        dns[:] = sorted(d for d in dns if d != "__pycache__" and not d.startswith("."))
        for n in sorted(fns):
            if n.startswith(".") or n.endswith(".pyc"):
                continue
            p = os.path.join(dp, n)
            if os.path.isfile(p):
                files.append((p, slot + "/" + os.path.relpath(p, folder)))
    if len(files) > 2000:
        stop("the plug-in folder %s holds %d files; a plug-in folder holds its modules, not data" % (folder, len(files)))
    for p, d in files:
        line("F", p, d)
    hooks(folder, taken)
PY
) || { err "the plug-in folders can't be deployed: keeping the current code"; exit 1; }
while IFS=$'\t' read -r kind a b; do
  case "$kind" in
    P) PLUGIN_DIRS+=("$a"); PLUGIN_SLOTS+=("$b") ;;
    F) add "$a" "$b" ;;
  esac
done <<< "$PLAN"

# Two sources for one path in code/ (a DEPLOY_FILES entry and the package's own) abort: neither may silently win.
dups=$(printf '%s\n' "${DST[@]}" | LC_ALL=C /usr/bin/sort | /usr/bin/uniq -d)
[ -z "$dups" ] || { err "two sources for $(printf '%s' "$dups" | /usr/bin/tr '\n' ' ')in code/ — keeping the current code"; exit 1; }

# ---------------------------------------------------------------- 1. materialise
TRIES=15; NAP=2
if [ "$FAKE" = 1 ] && [ -n "${_HAYFIND_SELFHEAL_TRIES:-}" ]; then TRIES="$_HAYFIND_SELFHEAL_TRIES"; NAP=0; fi

is_dataless() {   # 0 = an evicted iCloud placeholder (SF_DATALESS, or no blocks behind a non-empty size)
  local f="$1" flags blocks size
  if [ "$FAKE" = 1 ] && [ -n "${_HAYFIND_FAKE_DATALESS:-}" ]; then
    case "$f" in *"$_HAYFIND_FAKE_DATALESS"*) return 0 ;; esac
  fi
  flags=$(/usr/bin/stat -f %f "$f" 2>/dev/null) || return 1
  [ $(( flags & 0x40000000 )) -ne 0 ] && return 0
  blocks=$(/usr/bin/stat -f %b "$f" 2>/dev/null || echo 1)
  size=$(/usr/bin/stat -f %z "$f" 2>/dev/null || echo 0)
  [ "$blocks" -eq 0 ] && [ "$size" -gt 0 ]
}

for f in "${SRC[@]}"; do
  [ -f "$f" ] || { err "source missing: $f — keeping the current code"; exit 1; }
  if is_dataless "$f"; then
    err "$f is iCloud-evicted; downloading"
    [ "$FAKE" = 1 ] || /usr/bin/brctl download "$f" 2>/dev/null
    i=0
    while [ "$i" -lt "$TRIES" ] && is_dataless "$f"; do /bin/sleep "$NAP"; i=$((i+1)); done
    if is_dataless "$f"; then err "still dataless after $((TRIES*NAP)) s: $f — keeping the current code"; exit 1; fi
  fi
done

# ---------------------------------------------------------------- 2. only when something changed
hashes=$(/usr/bin/shasum -a 256 "${SRC[@]}") || { err "shasum failed"; exit 1; }
MAN=""
i=0
while IFS= read -r line; do
  MAN="$MAN${DST[$i]}	${line:0:64}
"
  i=$((i+1))
done <<< "$hashes"
[ "$i" -eq "${#SRC[@]}" ] || { err "hash count mismatch ($i of ${#SRC[@]})"; exit 1; }
MAN=$(printf '%s' "$MAN" | LC_ALL=C /usr/bin/sort)

if [ -L "$H/code" ] && [ -f "$H/code/SOURCES.sha256" ] && [ "$(/bin/cat "$H/code/SOURCES.sha256")" = "$MAN" ]; then
  say "up to date ($(/usr/bin/readlink "$H/code"))"
  exit 0
fi
if [ -e "$H/code" ] && [ ! -L "$H/code" ]; then
  err "$H/code is not a symlink; refusing to replace it"; exit 1
fi

# ---------------------------------------------------------------- 3. copy into a new code-<stamp>/
stamp="$(hf_date +%Y%m%d-%H%M%S)-$$"
NEW="$H/code-$stamp"
/bin/mkdir -m 700 "$NEW" || { err "can't create $NEW"; exit 1; }
cleanup_new() { /bin/rm -rf "$NEW"; }
for ((i = 0; i < ${#SRC[@]}; i++)); do
  d="$NEW/${DST[$i]}"
  /bin/mkdir -p "$(/usr/bin/dirname "$d")" || { cleanup_new; err "mkdir failed for $d"; exit 1; }
  /bin/cp -p "${SRC[$i]}" "$d" || { cleanup_new; err "copy failed: ${SRC[$i]}"; exit 1; }
done
/bin/chmod -R go-rwx "$NEW"

# The copies must hash like the sources did (a file changing mid-copy makes the next run redeploy anyway).
CHK=""
for ((i = 0; i < ${#DST[@]}; i++)); do
  h=$(/usr/bin/shasum -a 256 "$NEW/${DST[$i]}") || { cleanup_new; err "shasum failed on the copy"; exit 1; }
  CHK="$CHK${DST[$i]}	${h:0:64}
"
done
CHK=$(printf '%s' "$CHK" | LC_ALL=C /usr/bin/sort)
[ "$CHK" = "$MAN" ] || { cleanup_new; err "a source changed while it was copied; try again"; exit 1; }

printf '%s\n' "$MAN" > "$NEW/SOURCES.sha256"
tree_hash=$(printf '%s\n' "$MAN" | /usr/bin/shasum -a 256 | /usr/bin/cut -c1-64)
git_rev=""
# Only when the caller asks for it (_HAYFIND_DEPLOY_GIT=1: `hayfind setup` and `hayfind deploy`, run from a
# terminal) and the package sits in a git work tree (src/hayfind beside .git). /usr/bin/git is the Command Line
# Tools shim, not a platform binary: under a launchd job it could raise a prompt nobody is at the keyboard for
# (on a Mac without the tools, an install dialog), and once lockf has run no variable tells a job apart
# (lockf hands its child XPC_SERVICE_NAME=0). So a run that doesn't ask, the jobs' among them, never runs git.
if [ "$FAKE" != 1 ] && [ "${_HAYFIND_DEPLOY_GIT:-}" = 1 ] && [ -e "$PKG/../../.git" ]; then
  git_rev=$(/usr/bin/git -C "$PKG" rev-parse --short HEAD 2>/dev/null || true)
fi
json_str() { printf '"%s"' "$(printf '%s' "$1" | /usr/bin/sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')"; }
{
  printf '{\n "deployed_at": %s,\n "tree_hash": %s,\n "git": %s,\n "code": %s,\n "source": %s,\n "plugins": {' \
    "$(json_str "$(hf_iso)")" "$(json_str "$tree_hash")" \
    "$( [ -n "$git_rev" ] && json_str "$git_rev" || printf null )" "$(json_str "code-$stamp")" \
    "$(json_str "$(cd "$PKG" && pwd -P)")"
  sep=""
  for ((i = 0; i < ${#PLUGIN_DIRS[@]}; i++)); do
    printf '%s\n  %s: %s' "$sep" "$(json_str "${PLUGIN_DIRS[$i]}")" "$(json_str "${PLUGIN_SLOTS[$i]}")"
    sep=","
  done
  printf '%s},\n "sources": {' "$( [ -n "$sep" ] && printf '\n ' )"
  sep=""
  while IFS='	' read -r rel h; do
    [ -n "$rel" ] || continue
    printf '%s\n  %s: %s' "$sep" "$(json_str "$rel")" "$(json_str "$h")"
    sep=","
  done <<< "$MAN"
  printf '\n }\n}\n'
} > "$NEW/DEPLOYED.json"
/bin/chmod 600 "$NEW/DEPLOYED.json" "$NEW/SOURCES.sha256"

# ---------------------------------------------------------------- 4. atomic swap, keep two previous
/bin/rm -f "$H/code.tmp"
/bin/ln -s "code-$stamp" "$H/code.tmp" && /bin/mv -fh "$H/code.tmp" "$H/code" \
  || { err "the symlink swap failed; the current code stays"; /bin/rm -f "$H/code.tmp"; cleanup_new; exit 1; }

# Newest first by modification time (two deploys can share a second), so the current one and the two
# before it are the first three; the folder `code` points at is never deleted whatever its age, and neither
# is one a running job or server still uses (job_steps.sh and the server mark it in
# run/code-inuse/<folder>.<pid>).
in_use() {
  local m pid
  for m in "$H/run/code-inuse/$1".*; do
    [ -e "$m" ] || continue
    pid="${m##*.}"
    case "$pid" in ''|*[!0-9]*) continue ;; esac
    if /bin/kill -0 "$pid" 2>/dev/null; then return 0; fi
    /bin/rm -f "$m"                                   # its job has ended without removing it
  done
  return 1
}
n=0
while IFS= read -r d; do
  n=$((n+1))
  [ "$n" -le 3 ] && continue
  b="$(/usr/bin/basename "$d")"
  case "$b" in
    "code-$stamp") ;;
    code-[0-9]*)
      if in_use "$b"; then say "kept $b: a running job still uses it"; continue; fi
      [ -d "$d" ] && [ ! -L "$d" ] && /bin/rm -rf "$d" ;;
  esac
done < <(/bin/ls -1dt "$H"/code-[0-9]* 2>/dev/null)
say "deployed code-$stamp (tree $(printf '%s' "$tree_hash" | /usr/bin/cut -c1-12))"
exit 0
