#!/bin/bash
# Run hayfind's tests, one test file per process.
#
# Each test file sets up the package for itself when it is imported (its folders, its profile, the plug-ins
# it loads), so two files never share a process: this runs pytest once per file and sums up. tests/conftest.py
# gives every process its own scratch home, the test profile and the network guard.
#
# usage: scripts/run-tests.sh [--suite stdlib|venv|all] [--offline] [--part K/N] [FILE...] [-- PYTEST-ARGS...]
#
#   --suite stdlib  the test_s_* files and those that set SUITE = "stdlib": the standard library alone, on
#                   $STDLIB_PYTHON (default python3), any Python from 3.9
#   --suite venv    the test_v_* files and those that set SUITE = "venv": they need the store extra (numpy,
#                   sqlite-vec), on $VENV_PYTHON (default python3)
#   --suite all     both (the default)
#   --offline       every file under sandbox-exec with the network denied: no IP traffic and no name lookups;
#                   unix sockets stay allowed, since the search client and server talk over one
#   --part K/N      only the K-th of N parts: every N-th file of the suite by name, from the K-th on. The N parts
#                   together are the whole suite, each file in exactly one of them; CI runs them side by side
#   FILE...         only these test files (paths or names, with or without .py); with --suite, each must be
#                   in that suite
#
# Each Python needs the test extra (pip install -e '.[test]'), the venv suite's also the store extra.
# Exit 0 when every file passed; 1 when any failed or collected nothing, or when no file ran at all; 2 on a
# usage error (an unknown option, a file that isn't there, a file named that isn't in --suite), before any runs.
set -euo pipefail

suite=all
offline=0
part=1
parts=1
files=()
extra=()
while [ $# -gt 0 ]; do
  case "$1" in
    --suite) suite="${2:?--suite needs stdlib, venv or all}"; shift 2 ;;
    --offline) offline=1; shift ;;
    --part)
      [[ "${2:-}" =~ ^([1-9][0-9]?)/([1-9][0-9]?)$ ]] && [ "${BASH_REMATCH[1]}" -le "${BASH_REMATCH[2]}" ] ||
        { echo "run-tests.sh: --part K/N, with K from 1 to N" >&2; exit 2; }
      part="${BASH_REMATCH[1]}"; parts="${BASH_REMATCH[2]}"; shift 2 ;;
    --) shift; extra=("$@"); break ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    -*) echo "run-tests.sh: unknown option $1" >&2; exit 2 ;;
    *) files+=("$1"); shift ;;
  esac
done
case "$suite" in stdlib|venv|all) ;; *) echo "run-tests.sh: --suite stdlib, venv or all" >&2; exit 2 ;; esac

repo="$(cd "$(dirname "$0")/.." && pwd -P)"
cd "$repo"
stdlib_py="${STDLIB_PYTHON:-python3}"
venv_py="${VENV_PYTHON:-python3}"

# The network rules for --offline, passed as text (sandbox-exec -p), never as a file a test could rewrite.
offline_rules='(version 1)
(allow default)
(deny network*)
(allow network* (local unix-socket))
(allow network* (remote unix-socket))
(deny network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))'

suite_of() {   # stdlib, venv or nothing, for one test file
  local f="$1" b
  b="$(basename "$f")"
  case "$b" in
    test_s_*) echo stdlib; return ;;
    test_v_*) echo venv; return ;;
  esac
  sed -n -E 's/^SUITE = "(stdlib|venv)"[[:space:]]*(#.*)?$/\1/p' "$f" | head -n 1
}

picked=()
if [ ${#files[@]} -gt 0 ]; then
  for f in "${files[@]}"; do
    case "$f" in */*) p="$f" ;; *) p="tests/$f" ;; esac
    case "$p" in *.py) ;; *) p="$p.py" ;; esac
    [ -f "$p" ] || { echo "run-tests.sh: no test file $p" >&2; exit 2; }
    picked+=("$p")
  done
else
  for p in tests/test_*.py; do [ -f "$p" ] && picked+=("$p"); done
fi
if [ ${#files[@]} -gt 0 ] && [ "$suite" != all ]; then
  for p in "${picked[@]}"; do
    s="$(suite_of "$p")"
    if [ -n "$s" ] && [ "$s" != "$suite" ]; then
      echo "run-tests.sh: $p is in the $s suite, not --suite $suite" >&2
      exit 2
    fi
  done
fi

ok=0
nth=0
failed=()
for p in "${picked[@]}"; do
  s="$(suite_of "$p")"
  if [ -z "$s" ]; then
    echo "run-tests.sh: $p belongs to no suite (name it test_s_* or test_v_*, or set SUITE)" >&2
    failed+=("$p (no suite)")
    continue
  fi
  [ "$suite" = all ] || [ "$suite" = "$s" ] || continue
  nth=$((nth + 1))
  [ $(((nth - 1) % parts + 1)) -eq "$part" ] || continue
  if [ "$s" = stdlib ]; then py="$stdlib_py"; else py="$venv_py"; fi
  cmd=("$py" -B -m pytest -p no:cacheprovider -q -rs "$p")
  if [ ${#extra[@]} -gt 0 ]; then cmd+=("${extra[@]}"); fi
  if [ "$offline" = 1 ]; then cmd=(/usr/bin/sandbox-exec -p "$offline_rules" "${cmd[@]}"); fi
  echo "== $p ($s)"
  rc=0
  "${cmd[@]}" || rc=$?
  if [ "$rc" = 0 ]; then
    ok=$((ok + 1))
  else
    failed+=("$p (pytest exit $rc)")
  fi
done

echo
if [ $((ok + ${#failed[@]})) -eq 0 ]; then
  echo "run-tests.sh: no test file ran (--suite $suite)" >&2
  exit 1
fi
echo "run-tests.sh: $ok file(s) passed, ${#failed[@]} failed"
if [ ${#failed[@]} -gt 0 ]; then
  printf '  %s\n' "${failed[@]}"
  exit 1
fi
