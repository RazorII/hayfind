#!/bin/bash
# count_job.sh LABEL WHO — the one-shot count of the files in the folders the profile names (hayfind/estimate.py).
#
# launchd runs it once, when estimate.start_count loads it (launchd/count.plist.in). LABEL is the job's own label
# (<prefix>.count), WHO is app or person: what it may look at depends on it. It opens no file; the numbers go to
# <state>/run/folder-counts.json. The count ends itself after half an hour. The job goes away by itself: first
# its plist, so that nothing starts it at the next login, whatever becomes of this run, and at the very end, also after
# a failure, the job in launchd.
set -uo pipefail
export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
LABEL="${1:-}"; WHO="${2:-app}"
case "$LABEL" in   # only a job of this kind is ever removed
  */*|.*|*[!A-Za-z0-9.-]*) echo "count_job.sh: not a label: $LABEL" >&2; exit 2 ;;
  ?*.count) ;;
  *) echo "usage: count_job.sh <prefix>.count app|person" >&2; exit 2 ;;
esac
HERE="$(cd "$(dirname "$0")" && pwd)"
H="${HAYFIND_HOME:-$HOME/.hayfind}"
LAUNCHCTL=/bin/launchctl
if [ "${HAYFIND_FAKE_MODELS:-}" = 1 ]; then   # under fake models only the stand-in, by its absolute path
  LAUNCHCTL="${_HAYFIND_LAUNCHCTL:-/usr/bin/false}"
  case "$LAUNCHCTL" in /*) ;; *) LAUNCHCTL=/usr/bin/false ;; esac
  if [ "$LAUNCHCTL" -ef /bin/launchctl ]; then LAUNCHCTL=/usr/bin/false; fi
fi

/bin/rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
trap '"$LAUNCHCTL" bootout "gui/$(/usr/bin/id -u)/$LABEL" > /dev/null 2>&1' EXIT

[ -d "$H" ] || exit 0
/usr/bin/python3 -I -B "$HERE/hayfind-run" estimate job --by "$WHO"
