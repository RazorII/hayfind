"""test_s_launchd_reload.py: setup loading a job that is loaded already, and a direct server in the way, on the system
Python (3.9).

    scripts/run-tests.sh test_s_launchd_reload

- a stand-in launchctl whose bootout leaves the job listed as SIGTERMed for a few looks (or for 2 s of wall time,
  at the default budget and look interval) and whose bootstrap fails with 5 while it is listed: the old sequence
  (print, bootout, bootstrap at once) fails on it and leaves the job unloaded, setup now loads it; one that never
  lets go is a problem naming the job, its state and what to run, within the budget, and so is a look that keeps
  failing (only launchd's own "not listed" counts as gone); a bootstrap failing with 5 is tried again, any other
  failure is reported as launchctl said it, and so is a 5 while the job is listed as running (loaded meanwhile),
  at once; every wait for one job ends at its one deadline; --unload waits as the load does and drops the job's
  failed-load record; a record from before the last boot is left out;
- nothing waits where nothing goes away: a job launchd doesn't list, and one it lets go of at once, are loaded
  with no pause (the look interval set long, so a pause would show);
- a direct server stand-in of the state folder (holding run/server.lock, recorded in run/server.json, running
  `hayfind-run server serve --bind` on the folder's socket) is asked to leave before the server job's bootstrap,
  and one that starts during the bootstrap after it; a launchd server stand-in then takes the lock. Another
  folder's direct server, a pid the record names that another program has, and launchd's own server are left
  alone; command lines close to a direct server's are each refused by one rule of direct_server_process alone
  (code or a module joined to its flag, and a program read from stdin, among them);
- a direct server a search starts in the gap (as launchd lets go of the old job, or during the bootstrap) that
  takes the lock and writes its record only a moment later, or whose shell hasn't started it yet: setup waits for
  it and asks it to leave; one that never records itself, and a lock holder nothing names, are problems within
  the budget and are never signalled; launchd's own server starting meanwhile is waited for only until its record
  says so; another folder's server and code run before the program are neither waited for nor signalled. A hook
  that starts such a process returns only once it runs its own code (a real server: once it has recorded itself),
  so no test depends on how fast a runner forks and execs;
- doctor: a job listed as SIGTERMed or SIGKILLed warns that it is going away, one in another state warns in
  neutral words, a job listed after a failed last load warns, the server job listed while a direct server holds
  the lock fails (naming the state it is listed in when that isn't a steady one), each with the line to run; a
  direct server with the job not loaded is the fallback and fails nothing; doctor writes nothing, and doctor
  --share keeps those rows' words and names no path.

The stand-ins keep their state in their own folder; no real launchctl ever runs, and every process signalled is a
stand-in this file started. stdlib only; runs on /usr/bin/python3 3.9 (test_v_launchd_reload runs the same tests
on the venv's Python).
"""
from __future__ import annotations

import errno
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_launchd_reload")

from hayfind import labels          # noqa: E402
from hayfind import setup as S      # noqa: E402
from test_s_doctor import Doctor, tools   # noqa: E402
from test_s_setup import write_exec        # noqa: E402

PID = 4242                                  # the pid the stand-in launchctl lists a job with
SERVER = labels.label("server")

# A launchctl that keeps each job's state in files beside itself: <label>.loaded (listed, with a running process),
# <label>.going (listed as SIGTERMed for as many more looks as it holds), <label>.until (listed as SIGTERMed until
# that Unix time), and conf files the test writes: polls (how many looks a booted-out job stays SIGTERMed), going_s
# (how many seconds of wall time it stays SIGTERMed instead), bootout_rc, fail_first (how many bootstraps fail with
# fail_rc even when nothing is listed), fail_rc, lock (a lock file whose state each bootstrap records), taken (the
# next bootstrap finds the job loaded by someone else first), print_fail_after_bootout (how many looks after a
# bootout fail with print_fail_rc, saying nothing). A bootstrap of a job that is listed fails with 5. Every call is
# logged, and a bootstrap made while the job is listed in bootstrap-while-listed.txt. Two hooks a test may write:
# during-bootstrap (run by a bootstrap that loads the job, before it does) and on-unlisted (run by the first look
# that finds a booted-out job gone: the moment a search would find the job not loaded).
LAUNCHCTL = r'''#!/bin/bash
D="$(cd "$(dirname "$0")" && pwd -P)/lc"
mkdir -p "$D"
echo "$*" >> "$D/calls.txt"
conf() { if [ -f "$D/$1" ]; then cat "$D/$1"; else echo "$2"; fi; }
unlisted() {   # "not listed"; the first such look after a bootout runs on-unlisted
  if [ -f "$D/$L.after-bootout" ]; then
    rm -f "$D/$L.after-bootout"
    [ -x "$D/on-unlisted" ] && "$D/on-unlisted"
  fi
  exit 113
}
before() {   # true while the time in file $1 is still to come
  /usr/bin/python3 -I -c 'import sys, time; sys.exit(0 if time.time() < float(open(sys.argv[1]).read()) else 1)' "$1"
}
case "$1" in
  print)
    L="${2##*/}"
    if [ -f "$D/print_fail" ]; then
      n="$(cat "$D/print_fail")"
      if [ "$n" -gt 0 ]; then
        echo $((n - 1)) > "$D/print_fail"
        exit "$(conf print_fail_rc 1)"
      fi
    fi
    if [ -f "$D/$L.until" ]; then
      if before "$D/$L.until"; then
        printf '%s = {\n\tstate = SIGTERMed\n\tpid = %s\n}\n' "$2" 4242
        exit 0
      fi
      rm -f "$D/$L.until"
      unlisted
    fi
    if [ -f "$D/$L.going" ]; then
      n="$(cat "$D/$L.going")"
      if [ "$n" -gt 0 ]; then
        echo $((n - 1)) > "$D/$L.going"
        printf '%s = {\n\tstate = SIGTERMed\n\tpid = %s\n\tsockets = {\n\t\tstate = active\n\t}\n}\n' "$2" 4242
        exit 0
      fi
      rm -f "$D/$L.going"
      unlisted
    fi
    if [ -f "$D/$L.loaded" ]; then
      printf '%s = {\n\tstate = running\n\tpid = %s\n}\n' "$2" 4242
      exit 0
    fi
    unlisted ;;
  bootout)
    L="${2##*/}"
    if [ -f "$D/$L.loaded" ]; then
      rm -f "$D/$L.loaded"
      touch "$D/$L.after-bootout"
      s="$(conf going_s "")"
      n="$(conf polls 0)"
      if [ -n "$s" ]; then
        /usr/bin/python3 -I -c 'import sys, time; print(time.time() + float(sys.argv[1]))' "$s" > "$D/$L.until"
      elif [ "$n" -gt 0 ]; then echo "$n" > "$D/$L.going"; fi
      n="$(conf print_fail_after_bootout 0)"
      [ "$n" -gt 0 ] && echo "$n" > "$D/print_fail"
    fi
    exit "$(conf bootout_rc 0)" ;;
  bootstrap)
    L="$(basename "$3" .plist)"
    lock="$(conf lock "")"
    if [ -n "$lock" ]; then
      if /usr/bin/lockf -s -t 0 "$lock" /usr/bin/true; then echo "lock free" >> "$D/bootstrap-lock.txt"
      else echo "lock held" >> "$D/bootstrap-lock.txt"; fi
    fi
    if [ -f "$D/$L.until" ] && ! before "$D/$L.until"; then rm -f "$D/$L.until"; fi
    if [ -f "$D/$L.going" ] || [ -f "$D/$L.until" ]; then
      echo "$L" >> "$D/bootstrap-while-listed.txt"
      echo "Bootstrap failed: 5: Input/output error" >&2
      echo "Try re-running the command as root for richer errors." >&2
      exit 5
    fi
    if [ -f "$D/taken" ]; then rm -f "$D/taken"; touch "$D/$L.loaded"; fi
    if [ -f "$D/$L.loaded" ]; then
      echo "Bootstrap failed: 5: Input/output error" >&2
      exit 5
    fi
    n="$(conf fail_first 0)"
    if [ "$n" -gt 0 ]; then
      echo $((n - 1)) > "$D/fail_first"
      echo "Bootstrap failed: $(conf fail_rc 5): stand-in failure" >&2
      exit "$(conf fail_rc 5)"
    fi
    [ -x "$D/during-bootstrap" ] && "$D/during-bootstrap"
    touch "$D/$L.loaded"
    exit 0 ;;
esac
exit 64
'''

# A server stand-in, run as `<python> <folder>/hayfind-run server serve --bind SOCK` (a direct server) or
# `... server serve --launchd` (launchd's): it takes the state folder's run/server.lock as the server does, writes
# run/server.json, says it is ready, and on SIGTERM waits STANDIN_EXIT_S (a server with a model loaded takes about
# 2 s), removes the record, lets go and writes why it left. A launchd one started with STANDIN_PROBE=1 only tries
# the lock and exits 0 when it got it, 3 when it was held. It leaves by itself after STANDIN_LIFE_S. STANDIN_DELAY_S
# (before it tries the lock: a real server's imports take about 0.14 s) and STANDIN_RECORD_DELAY_S (between taking
# the lock and writing the record) make it start as slowly as a test needs; one that finds the lock held writes
# why it left too. Its first act is out/began-<pid>, BEGAN's mark that it runs, which a hook that starts it waits for.
SERVER_STANDIN = r'''import fcntl, json, os, signal, sys, time
mode = "launchd" if sys.argv[-1] == "--launchd" else "bind"
run = os.environ["STANDIN_RUN"]
out = os.environ["STANDIN_OUT"]
open(os.path.join(out, "began-%d" % os.getpid()), "w").close()
time.sleep(float(os.environ.get("STANDIN_DELAY_S") or "0"))
fd = os.open(os.path.join(run, "server.lock"), os.O_RDWR | os.O_CREAT, 0o600)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    if os.environ.get("STANDIN_PROBE") != "1":
        with open(os.path.join(out, "left-%d" % os.getpid()), "w") as f:
            f.write("already running")
    sys.exit(3)
if os.environ.get("STANDIN_PROBE") == "1":
    sys.exit(0)
time.sleep(float(os.environ.get("STANDIN_RECORD_DELAY_S") or "0"))
info = {"pid": os.getpid(), "mode": mode, "sock": sys.argv[-1] if mode == "bind" else os.path.join(run, "server.sock"),
        "started": "2026-01-01T00:00:00+00:00", "tree_hash": None}
if os.environ.get("STANDIN_RECORD") != "0":
    with open(os.path.join(run, "server.json"), "w") as f:
        json.dump(info, f)
stop = []
signal.signal(signal.SIGTERM, lambda *a: stop.append("signal 15"))
with open(os.path.join(out, "ready-%d" % os.getpid()), "w") as f:
    f.write("ready")
end = time.monotonic() + float(os.environ.get("STANDIN_LIFE_S", "60"))
while not stop and time.monotonic() < end:
    time.sleep(0.02)
time.sleep(float(os.environ.get("STANDIN_EXIT_S", "0")) if stop else 0)
try:
    with open(os.path.join(run, "server.json")) as f:
        mine = json.load(f).get("pid") == os.getpid()
except (OSError, ValueError):
    mine = False
if mine:
    os.unlink(os.path.join(run, "server.json"))
fcntl.flock(fd, fcntl.LOCK_UN)
with open(os.path.join(out, "left-%d" % os.getpid()), "w") as f:
    f.write(stop[0] if stop else "idle")
'''

# What a process a hook starts does first, as the server stand-in does: out/began-<pid> (in STANDIN_OUT), written once
# it runs its own code, past every exec on its way (/bin/sh's, a Python launcher's), so setup's look at this user's
# processes finds it with the name and arguments it keeps. Code run with -c begins with it.
BEGAN = "import os; open(os.path.join(os.environ['STANDIN_OUT'], 'began-%d' % os.getpid()), 'w').close()"


class Box(object):
    """A temp tree: a fake HOME, a state folder, the stand-in launchctl and the server stand-in's folder."""

    def __init__(self, case):
        self.case = case
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-lr-", dir="/tmp"))
        case.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "h")
        self.state = os.path.join(self.root, "st")
        self.run = os.path.join(self.state, "run")
        self.out = os.path.join(self.root, "out")
        self.bin = os.path.join(self.root, "bin")
        self.libexec = os.path.join(self.root, "pkg", "libexec")
        for d in (self.home, self.run, self.out, self.bin, self.libexec):
            os.makedirs(d, 0o700)
        self.launchctl = os.path.join(self.bin, "lc-stand-in")
        write_exec(self.launchctl, LAUNCHCTL)
        self.lc = os.path.join(self.bin, "lc")
        os.mkdir(self.lc)
        self.standin = os.path.join(self.libexec, "hayfind-run")
        with open(self.standin, "w") as f:
            f.write(SERVER_STANDIN)
        self.env = {"HOME": self.home, "HAYFIND_FAKE_MODELS": "1"}
        self.said = []
        self.procs = []

    # -- the stand-in launchctl

    def conf(self, **kw):
        for k, v in kw.items():
            with open(os.path.join(self.lc, k), "w") as f:
                f.write("%s\n" % v)

    def loaded(self, label=SERVER):
        with open(os.path.join(self.lc, label + ".loaded"), "w"):
            pass

    def is_loaded(self, label=SERVER):
        return os.path.exists(os.path.join(self.lc, label + ".loaded"))

    def calls(self):
        p = os.path.join(self.lc, "calls.txt")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [ln.split()[0] for ln in f.read().splitlines()]

    def lc_run(self, *args):
        r = subprocess.run([self.launchctl] + list(args), capture_output=True, text=True, timeout=30)
        return r.returncode, r.stderr

    # -- setup's functions on this tree

    def rendered(self, kinds=("server",)):
        return {k: (labels.label(k), b"<plist/>") for k in kinds}

    def load(self, kinds=("server",), budget=10.0, poll=0.05):
        t0 = time.monotonic()
        problems = S.load_agents(list(kinds), self.rendered(kinds), self.state, self.launchctl, self.env,
                                 self.said.append, budget=budget, poll=poll)
        return problems, time.monotonic() - t0

    # -- server stand-ins

    def start(self, args, run=None, record=True, exit_s="0", life_s="60", name="hayfind-run", probe=False):
        """A server stand-in started as `<python> <name> server serve ARGS`, its run/ folder `run`; its pid once it
        is ready (a probe: its exit code)."""
        prog = self.standin if name == "hayfind-run" else os.path.join(self.libexec, name)
        if prog != self.standin and not os.path.exists(prog):
            shutil.copy(self.standin, prog)
        env = {"PATH": "/usr/bin:/bin", "STANDIN_RUN": run or self.run, "STANDIN_OUT": self.out,
               "STANDIN_RECORD": "1" if record else "0", "STANDIN_EXIT_S": exit_s, "STANDIN_LIFE_S": life_s,
               "STANDIN_PROBE": "1" if probe else "0"}
        argv = [sys.executable, "-I", "-B", prog, "server", "serve"] + list(args)
        if probe:
            return subprocess.run(argv, env=env, capture_output=True, timeout=30).returncode
        p = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        threading.Thread(target=p.wait, daemon=True).start()    # reaped at once, so it never lingers as a zombie
        self.procs.append(p)
        self.case.addCleanup(self._end, p)
        t_end = time.monotonic() + 20
        while not os.path.exists(os.path.join(self.out, "ready-%d" % p.pid)):
            if time.monotonic() > t_end or p.poll() is not None:
                raise AssertionError("the server stand-in didn't start")
            time.sleep(0.02)
        return p.pid

    @staticmethod
    def _end(p):
        if p.poll() is None:
            p.kill()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass

    def left(self, pid):
        p = os.path.join(self.out, "left-%d" % pid)
        if not os.path.exists(p):
            return None
        with open(p) as f:
            return f.read()

    def wait_left(self, pid, s=10):
        t_end = time.monotonic() + s
        while self.left(pid) is None and time.monotonic() < t_end:
            time.sleep(0.02)
        return self.left(pid)

    def record(self, **d):
        with open(os.path.join(self.run, "server.json"), "w") as f:
            json.dump(d, f)

    @property
    def sock(self):
        return os.path.join(self.run, "server-direct.sock")

    def listed_bootstraps(self):
        p = os.path.join(self.lc, "bootstrap-while-listed.txt")
        return os.path.exists(p)

    def direct_during_bootstrap(self, exit_s):
        """A search starting a direct server of this folder while launchctl bootstraps the job: the stand-in's
        bootstrap starts one (leaving `exit_s` seconds after a SIGTERM) and returns once it is ready. Every such
        server is killed when the test ends."""
        q = shlex.quote
        write_exec(os.path.join(self.lc, "during-bootstrap"),
                   "#!/bin/bash\nSTANDIN_RUN=%s STANDIN_OUT=%s STANDIN_EXIT_S=%s %s -I -B %s server serve --bind %s "
                   "</dev/null >/dev/null 2>&1 &\nfor i in $(seq 1 500); do ls %s/ready-* >/dev/null 2>&1 && exit 0; "
                   "sleep 0.02; done\n" % (q(self.run), q(self.out), q(str(exit_s)), q(sys.executable),
                                           q(self.standin), q(self.sock), q(self.out)))
        self.case.addCleanup(self.kill_started)

    def standin_cmd(self, args=None, run=None, before=("-I", "-B"), delay_s=0, record_delay_s=0, exit_s=0.3,
                    record=True, life_s=60, wrapper_s=None, wrapper_fifo=None):
        """(environment, argv) of a server stand-in as client.spawn_direct starts one, `<python> -I -B
        <libexec>/hayfind-run server serve ARGS` (by default --bind this folder's socket; `before` in place of
        -I -B), slow to start as delay_s and record_delay_s say; with wrapper_s, under the /bin/sh that starts it,
        which first marks that it runs (out/began-<pid>, as BEGAN does), waits that long and then becomes it; with
        wrapper_fifo, under such a shell that reads a line from that FIFO instead (with no process of its own
        meanwhile, which a sleep would be) and then becomes it."""
        q = shlex.quote
        env = {"STANDIN_RUN": run or self.run, "STANDIN_OUT": self.out, "STANDIN_EXIT_S": str(exit_s),
               "STANDIN_DELAY_S": str(delay_s), "STANDIN_RECORD_DELAY_S": str(record_delay_s),
               "STANDIN_RECORD": "1" if record else "0", "STANDIN_LIFE_S": str(life_s)}
        argv = [sys.executable] + list(before) + [self.standin, "server", "serve"] + list(args or ["--bind", self.sock])
        if wrapper_s is not None or wrapper_fifo is not None:
            wait = "sleep %s" % wrapper_s if wrapper_fifo is None else "read line < %s" % q(wrapper_fifo)
            argv = ["/bin/sh", "-c", ': > %s$$; %s; exec "$@"' % (q(os.path.join(self.out, "began-")), wait),
                    "sh"] + argv
        return env, argv

    def on_hook(self, hook, *cmds):
        """The stand-in launchctl's hook `hook` (on-unlisted or during-bootstrap) starts each (environment, argv) of
        `cmds` in the background, as a search starting a server of its own does, and returns once each runs its own
        code (its mark out/began-<pid>: the stand-in's, the wrapper shell's, BEGAN's) or has gone: setup looks right
        after the hook, so how fast a runner forks and execs decides nothing. Their pids go into out/spawned-<i>.
        None outlives the test."""
        q = shlex.quote
        lines = ["#!/bin/bash", "pids="]
        for i, (env, argv) in enumerate(cmds):
            lines.append("%s %s </dev/null >/dev/null 2>&1 &" % (" ".join("%s=%s" % (k, q(v)) for k, v in
                                                                            sorted(env.items())),
                                                                   " ".join(q(a) for a in argv)))
            lines.append("echo $! > %s" % q(os.path.join(self.out, "spawned-%d" % i)))
            lines.append('pids="$pids $!"')
        lines.append(self.until_each("$pids", '[ -e %s"$p" ]' % q(os.path.join(self.out, "began-"))))
        write_exec(os.path.join(self.lc, hook), "\n".join(lines) + "\n")
        self.case.addCleanup(self.kill_spawned)

    @staticmethod
    def until_each(pids, test):
        """The bash loop a hook ends with: for each pid p of `pids` (unquoted words), wait until the bash test `test`
        (of "$p") holds or p has gone, looking every 0.01 s, 2000 looks at most."""
        return ('for p in %s; do n=0; until %s || ! kill -0 "$p" 2>/dev/null || [ "$n" -ge 2000 ]; do sleep 0.01; '
                'n=$((n + 1)); done; done' % (pids, test))

    def spawned(self):
        """The pids the hook started, in its order (empty before it ran)."""
        out = []
        while os.path.exists(os.path.join(self.out, "spawned-%d" % len(out))):
            with open(os.path.join(self.out, "spawned-%d" % len(out))) as f:
                out.append(int(f.read()))
        return out

    def kill_spawned(self):
        for pid in self.spawned():                               # each still this test's, by its arguments
            got = S.process_args(pid)
            if got and any(a.startswith(self.root) or a == self.sock for a in got[1]):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass

    def alive(self, pid, s=2.0):
        """True when the process `pid` this test started runs (its arguments name this tree), looked at for up to
        `s` seconds: one started a moment ago may still be between its shell's fork and its exec."""
        t_end = time.monotonic() + s
        while True:
            got = S.process_args(pid)
            if got and any(a.startswith(self.root) for a in got[1]):
                return True
            if time.monotonic() >= t_end:
                return False
            time.sleep(0.05)

    def started(self):
        return [int(n[6:]) for n in os.listdir(self.out) if n.startswith("ready-")]

    def kill_started(self):
        for pid in self.started():                               # never outlives its test
            if not os.path.exists(os.path.join(self.out, "left-%d" % pid)):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass


class TestTheReload(unittest.TestCase):
    """A loaded job as launchd lets go of it after a bootout: listed as SIGTERMed for a few looks."""

    def test_the_old_sequence_fails_on_the_stand_in(self):
        b = Box(self)
        b.loaded()
        b.conf(polls=4)
        dom = "gui/%d/%s" % (os.getuid(), SERVER)
        self.assertEqual(b.lc_run("print", dom)[0], 0)
        self.assertEqual(b.lc_run("bootout", dom)[0], 0)
        rc, err = b.lc_run("bootstrap", "gui/%d" % os.getuid(), os.path.join(b.home, SERVER + ".plist"))
        self.assertEqual(rc, 5)
        self.assertIn("Bootstrap failed: 5: Input/output error", err)
        for _ in range(4):
            self.assertEqual(b.lc_run("print", dom)[0], 0)        # still SIGTERMed
        self.assertEqual(b.lc_run("print", dom)[0], 113)          # then gone, and not loaded again
        self.assertFalse(b.is_loaded())

    def test_setup_waits_for_the_old_job_then_loads_it(self):
        b = Box(self)
        b.loaded()
        b.conf(polls=4)
        problems, took = b.load()
        self.assertEqual(problems, [])
        self.assertTrue(b.is_loaded())
        self.assertEqual(b.calls(), ["print", "bootout"] + ["print"] * 5 + ["bootstrap"])
        self.assertIn("  loaded %s" % SERVER, b.said)
        self.assertTrue(any(s.startswith("  waited ") and SERVER in s for s in b.said), b.said)
        self.assertEqual(S.load_record(b.state), {})

    def test_setup_on_the_command_line_loads_all_three(self):
        w = Doctor(self)
        b = Box(self)
        for kind in labels.KINDS:
            b.loaded(labels.label(kind))
        b.conf(polls=3)
        r = w.setup("--no-deploy", "--load", "all", _HAYFIND_LAUNCHCTL=b.launchctl)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for kind in labels.KINDS:
            self.assertIn("  loaded %s" % labels.label(kind), r.stdout)
            self.assertTrue(b.is_loaded(labels.label(kind)))
        self.assertNotIn("problem", r.stdout)
        self.assertEqual(b.calls().count("bootstrap"), 3)

    def test_a_job_that_never_lets_go_is_a_problem_within_the_budget(self):
        b = Box(self)
        b.loaded()
        b.conf(polls=100000)
        problems, took = b.load(budget=0.6, poll=0.05)
        self.assertLess(took, 60)                       # all its looks would take over an hour
        self.assertEqual(len(problems), 1, problems)
        p = problems[0]
        for s in (SERVER, "SIGTERMed (pid %d)" % PID, "after the bootout", "launchctl print gui/%d/%s" % (
                os.getuid(), SERVER), "`hayfind setup --load server`"):
            self.assertIn(s, p)
        self.assertNotIn("bootstrap", b.calls())
        self.assertIn("SIGTERMed", S.load_record(b.state)[SERVER])
        b.conf(polls=0)
        os.unlink(os.path.join(b.lc, SERVER + ".going"))
        problems, _ = b.load()                                    # a later load that works drops the record
        self.assertEqual(problems, [])
        self.assertEqual(S.load_record(b.state), {})
        self.assertFalse(os.path.exists(os.path.join(b.state, *S.LOAD_RECORD)))

    def test_load_all_names_the_load_all_line(self):
        b = Box(self)
        b.loaded(labels.label("index"))
        b.conf(polls=100000)
        problems, _ = b.load(kinds=labels.KINDS, budget=0.3, poll=0.05)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("`hayfind setup --load all`", problems[0])
        self.assertIn(labels.label("index"), problems[0])
        self.assertTrue(b.is_loaded(SERVER) and b.is_loaded(labels.label("freshness")))

    def test_a_transient_bootstrap_failure_is_tried_again(self):
        self.assertEqual(S.BOOTSTRAP_TRANSIENT, (5,))             # the one code seen while launchd lets go
        b = Box(self)
        b.conf(fail_first=2, fail_rc=5)
        problems, _ = b.load()
        self.assertEqual(problems, [])
        self.assertTrue(b.is_loaded())
        self.assertEqual(b.calls(), ["print", "bootstrap", "print", "bootstrap", "print", "bootstrap"])

    def test_codes_never_seen_in_the_gap_arent_tried_again(self):
        for rc in (17, 37):
            with self.subTest(rc=rc):
                b = Box(self)
                b.conf(fail_first=1, fail_rc=rc)
                problems, took = b.load()
                self.assertEqual(b.calls(), ["print", "bootstrap"])
                self.assertEqual(problems, ["%s: launchctl bootstrap exited %d Bootstrap failed: %d: stand-in "
                                            "failure" % (SERVER, rc, rc)])
                self.assertLess(took, 8)                          # a job waited for takes the 10 s of load()

    def test_a_job_loaded_meanwhile_is_reported_at_once(self):
        b = Box(self)
        b.conf(taken=1)                                          # another load comes first: listed as running
        problems, took = b.load(budget=5.0)
        self.assertLess(took, 4.5)                                # no wait for a job that isn't going away
        self.assertEqual(b.calls(), ["print", "bootstrap", "print"])
        self.assertEqual(problems, ["%s: launchctl bootstrap exited 5 Bootstrap failed: 5: Input/output error"
                                    % SERVER])
        self.assertTrue(b.is_loaded())
        t0 = time.monotonic()                                     # bootstrap_job itself, a 5 that lasts
        rc, said = S.bootstrap_job(b.launchctl, SERVER, os.path.join(b.home, SERVER + ".plist"), t0 + 5.0, 0.05)
        self.assertEqual((rc, said), (5, "Bootstrap failed: 5: Input/output error"))
        self.assertLess(time.monotonic() - t0, 4.5)

    def test_a_failed_look_after_the_bootout_isnt_taken_as_gone(self):
        b = Box(self)
        b.loaded()
        b.conf(polls=3, print_fail_after_bootout=2, print_fail_rc=127)
        problems, _ = b.load()
        self.assertEqual(problems, [])
        self.assertTrue(b.is_loaded())
        self.assertFalse(b.listed_bootstraps())                   # never bootstrapped while it was listed
        self.assertEqual(b.calls(), ["print", "bootout"] + ["print"] * 6 + ["bootstrap"])

    def test_a_look_that_keeps_failing_is_a_problem_within_the_budget(self):
        b = Box(self)
        b.loaded()
        b.conf(print_fail_after_bootout=100000, print_fail_rc=1)
        problems, took = b.load(budget=0.5)
        self.assertLess(took, 5)
        self.assertEqual(len(problems), 1, problems)
        for s in (SERVER, "`launchctl print gui/%d/%s` exited 1" % (os.getuid(), SERVER), "after the bootout",
                  "`hayfind setup --load server`"):
            self.assertIn(s, problems[0])
        self.assertNotIn("bootstrap", b.calls())
        b = Box(self)                                             # --unload the same
        b.loaded()
        b.conf(print_fail_after_bootout=100000, print_fail_rc=1)
        problems = S.unload_agents(b.state, b.launchctl, b.env, None, b.said.append, budget=0.5, poll=0.05)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("`launchctl print gui/%d/%s` exited 1" % (os.getuid(), SERVER), problems[0])

    def test_a_job_that_goes_in_two_seconds_at_the_default_budget_and_poll(self):
        b = Box(self)
        b.loaded()
        b.conf(going_s=2.0)                                       # wall time, as on a Mac whose server held a model
        dom = "gui/%d/%s" % (os.getuid(), SERVER)
        problems, took = b.load(budget=None, poll=None)          # RELOAD_BUDGET_S and RELOAD_POLL_S
        self.assertEqual(problems, [])
        self.assertTrue(b.is_loaded())
        calls = b.calls()
        self.assertEqual(calls[:2], ["print", "bootout"])
        self.assertEqual(calls[-1], "bootstrap")
        self.assertEqual(calls.count("bootstrap"), 1)
        self.assertFalse(b.listed_bootstraps())
        self.assertGreaterEqual(took, 1.9)
        self.assertLess(took, 8)
        b = Box(self)                                             # the old sequence on the same stand-in
        b.loaded()
        b.conf(going_s=2.0)
        self.assertEqual(b.lc_run("bootout", dom)[0], 0)
        rc, err = b.lc_run("bootstrap", "gui/%d" % os.getuid(), os.path.join(b.home, SERVER + ".plist"))
        self.assertEqual(rc, 5)
        self.assertIn("Bootstrap failed: 5: Input/output error", err)

    def test_every_wait_for_one_job_shares_its_budget(self):
        for when in ("before", "after"):
            with self.subTest(direct_server=when):
                b = Box(self)
                b.loaded()
                b.conf(going_s=2.0)                               # the bootout's wait takes about 2 s of the 3
                if when == "before":
                    pid = b.start(["--bind", b.sock], exit_s="60")     # slow to leave
                else:
                    b.direct_during_bootstrap(60)
                problems, took = b.load(budget=3.0, poll=0.05)
                self.assertLess(took, 4.8)                        # one budget, not 2 s plus a fresh 3 s
                self.assertGreaterEqual(took, 2.9)
                self.assertTrue(b.is_loaded())
                self.assertEqual(len(problems), 1, problems)
                pid = b.started()[0]
                for s in (SERVER, "pid %d" % pid, "run/server.lock", "kill %d" % pid, "wait for this job ran out"):
                    self.assertIn(s, problems[0])
                b.kill_started()

    def test_unload_drops_a_failed_loads_record(self):
        b = Box(self)
        b.loaded()
        S.note_loads(b.state, {SERVER: "launchctl bootstrap exited 5 Bootstrap failed: 5: Input/output error",
                               labels.label("index"): "launchctl bootstrap exited 5 Bootstrap failed: 5"})
        self.assertEqual(sorted(S.load_record(b.state)), sorted([SERVER, labels.label("index")]))
        problems = S.unload_agents(b.state, b.launchctl, b.env, None, b.said.append, budget=10, poll=0.05)
        self.assertEqual(problems, [])
        self.assertEqual(S.load_record(b.state), {})              # the booted-out job's and the unlisted one's
        self.assertFalse(os.path.exists(os.path.join(b.state, *S.LOAD_RECORD)))
        problems = S.unload_agents(b.state, b.launchctl, b.env, None, b.said.append, budget=10, poll=0.05)
        self.assertEqual(problems, [])
        self.assertFalse(os.path.exists(os.path.join(b.state, *S.LOAD_RECORD)))   # nothing written for nothing

    def test_a_record_from_before_the_last_boot_is_left_out(self):
        b = Box(self)
        boot = S.boot_time()
        self.assertIsNotNone(boot)
        self.assertLess(boot, time.time())
        os.makedirs(os.path.join(b.state, "state"))
        with open(os.path.join(b.state, *S.LOAD_RECORD), "w") as f:
            json.dump({SERVER: {"problem": "launchctl bootstrap exited 5", "at": "2000-01-01T00:00:00Z"},
                       labels.label("index"): {"problem": "launchctl bootstrap exited 5",
                                               "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}}, f)
        self.assertEqual(S.load_record(b.state), {labels.label("index"): "launchctl bootstrap exited 5"})

    def test_a_lasting_failure_is_reported_as_launchctl_said_it(self):
        b = Box(self)
        b.conf(fail_first=100, fail_rc=5)
        problems, took = b.load()
        self.assertEqual(b.calls().count("bootstrap"), S.BOOTSTRAP_TRIES)
        self.assertEqual(problems, ["%s: launchctl bootstrap exited 5 Bootstrap failed: 5: stand-in failure"
                                    % SERVER])
        self.assertLess(took, 5)
        b = Box(self)
        b.conf(fail_first=100, fail_rc=122)                      # not a transient code: once
        problems, _ = b.load()
        self.assertEqual(b.calls(), ["print", "bootstrap"])
        self.assertEqual(problems, ["%s: launchctl bootstrap exited 122 Bootstrap failed: 122: stand-in failure"
                                    % SERVER])
        self.assertIn("exited 122", S.load_record(b.state)[SERVER])
        self.assertFalse(S.load_record(b.state)[SERVER].startswith(SERVER))

    def test_unload_waits_until_the_jobs_are_gone(self):
        b = Box(self)
        for kind in labels.KINDS:
            b.loaded(labels.label(kind))
        b.conf(polls=3, bootout_rc=36)                             # an error launchd carries out all the same
        la = os.path.join(b.home, "Library", "LaunchAgents")
        os.makedirs(la)
        for label in labels.all_labels():
            with open(os.path.join(la, label + ".plist"), "w") as f:
                f.write("<plist/>")
        problems = S.unload_agents(b.state, b.launchctl, b.env, None, b.said.append, budget=10, poll=0.05)
        self.assertEqual(problems, [])
        self.assertEqual(os.listdir(la), [])
        self.assertEqual(b.calls(), (["print", "bootout"] + ["print"] * 4) * 3
                         + ["print"])                      # and whether the one-shot job is still there
        for label in labels.all_labels():
            self.assertIn("  booted out %s" % label, b.said)


class TestNoAddedWait(unittest.TestCase):
    """With the look interval at 5 s, any pause would take 5 s: none is taken where nothing goes away."""

    def test_a_job_launchd_doesnt_list_is_loaded_at_once(self):
        b = Box(self)
        problems, took = b.load(kinds=labels.KINDS, poll=5.0)
        self.assertEqual(problems, [])
        self.assertLess(took, 4)
        self.assertEqual(b.calls(), ["print", "bootstrap"] * 3)
        self.assertFalse(any("waited" in s for s in b.said))
        self.assertFalse(os.path.exists(os.path.join(b.state, *S.LOAD_RECORD)))

    def test_a_job_launchd_lets_go_of_at_once_costs_one_look(self):
        b = Box(self)
        for kind in labels.KINDS:
            b.loaded(labels.label(kind))
        problems, took = b.load(kinds=labels.KINDS, poll=5.0)
        self.assertEqual(problems, [])
        self.assertLess(took, 4)
        self.assertEqual(b.calls(), ["print", "bootout", "print", "bootstrap"] * 3)
        self.assertFalse(any("waited" in s for s in b.said))

    def test_a_look_for_a_direct_server_with_none_there_or_starting_takes_no_pause(self):
        b = Box(self)
        for lock in (False, True):                               # no lock file, then a free one
            if lock:
                open(os.path.join(b.run, "server.lock"), "w").close()
            t0 = time.monotonic()
            self.assertIsNone(S.stop_direct_server(b.state, time.monotonic() + 30, 5.0, b.env, b.said.append))
            self.assertLess(time.monotonic() - t0, 4)
            self.assertEqual(S.starting_direct_servers(b.state, b.env), ([], []))
        self.assertEqual(b.said, [])

    def test_unload_of_a_job_let_go_of_at_once(self):
        b = Box(self)
        b.loaded()
        t0 = time.monotonic()
        problems = S.unload_agents(b.state, b.launchctl, b.env, None, b.said.append, budget=30, poll=5.0)
        self.assertEqual(problems, [])
        self.assertLess(time.monotonic() - t0, 4)


class TestTheDirectServer(unittest.TestCase):
    """A direct server of the state folder holds run/server.lock: launchd's server would leave at once."""

    def test_it_is_asked_to_leave_before_the_bootstrap_and_launchds_server_then_starts(self):
        b = Box(self)
        pid = b.start(["--bind", b.sock], exit_s="0.5")
        self.assertFalse(S.server_lock_free(b.state))
        self.assertEqual(S.direct_server(b.state)["pid"], pid)
        b.conf(lock=os.path.join(b.run, "server.lock"))
        problems, _ = b.load()
        self.assertEqual(problems, [])
        self.assertEqual(b.left(pid), "signal 15")
        with open(os.path.join(b.lc, "bootstrap-lock.txt")) as f:
            self.assertEqual(f.read().split("\n")[0], "lock free")   # free when the job was bootstrapped
        self.assertFalse(os.path.exists(os.path.join(b.run, "server.json")))
        self.assertTrue(any(("pid %d" % pid) in s and "leave" in s for s in b.said), b.said)
        self.assertEqual(b.start(["--launchd"], probe=True), 0)    # launchd's server takes the lock

    def test_one_a_search_starts_during_the_bootstrap_is_asked_after_it(self):
        b = Box(self)
        b.direct_during_bootstrap(0.3)
        problems, _ = b.load()
        self.assertEqual(problems, [])
        ready = b.started()
        self.assertEqual(len(ready), 1)
        self.assertEqual(b.wait_left(ready[0]), "signal 15")
        self.assertTrue(S.server_lock_free(b.state))

    def test_one_that_takes_long_to_leave_is_a_problem_naming_it(self):
        b = Box(self)
        pid = b.start(["--bind", b.sock], exit_s="3")
        b.conf(lock=os.path.join(b.run, "server.lock"))
        problems, took = b.load(budget=0.5)
        self.assertLess(took, 3)
        self.assertEqual(len(problems), 1, problems)
        for s in (SERVER, "pid %d" % pid, "run/server.lock", "kill %d" % pid):
            self.assertIn(s, problems[0])
        self.assertTrue(b.is_loaded())                              # the job itself is loaded
        with open(os.path.join(b.lc, "bootstrap-lock.txt")) as f:
            self.assertEqual(f.read().split("\n")[0], "lock held")   # what launchd's server would have met
        self.assertEqual(b.wait_left(pid), "signal 15")

    def test_another_folders_direct_server_is_left_alone(self):
        b = Box(self)
        other = os.path.join(b.root, "other", "run")
        os.makedirs(other)
        pid = b.start(["--bind", os.path.join(other, "server-direct.sock")], run=other)
        b.record(pid=pid, mode="bind", sock=b.sock)              # this folder's record naming it
        self.assertIsNone(S.direct_server(b.state))
        self.assertEqual(b.load()[0], [])
        time.sleep(0.2)
        self.assertIsNone(b.left(pid))

    def test_a_pid_another_program_has_now_is_left_alone(self):
        b = Box(self)
        pid = b.start(["--bind", b.sock], record=False, name="other-tool")   # same arguments, another program
        b.record(pid=pid, mode="bind", sock=b.sock)
        self.assertIsNone(S.direct_server(b.state))
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import time; time.sleep(30)"])
        threading.Thread(target=p.wait, daemon=True).start()
        self.addCleanup(Box._end, p)
        b.record(pid=p.pid, mode="bind", sock=b.sock)
        self.assertIsNone(S.direct_server(b.state))
        problems, _ = b.load(budget=0.5)                         # the other program holds run/server.lock: named
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("neither launchd's server nor a direct server", problems[0])
        time.sleep(0.2)
        self.assertIsNone(p.poll())
        self.assertIsNone(b.left(pid))

    def test_launchds_own_server_is_left_alone(self):
        b = Box(self)
        pid = b.start(["--launchd"])
        self.assertIsNone(S.direct_server(b.state))
        self.assertEqual(b.load()[0], [])
        b.record(pid=pid, mode="bind", sock=b.sock)              # even a record calling it a direct one
        self.assertIsNone(S.direct_server(b.state))
        problems, _ = b.load(budget=0.5)                         # the lock's holder is then no one's it names
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("run/server.lock is held by a process that is neither", problems[0])
        time.sleep(0.2)
        self.assertIsNone(b.left(pid))

    def test_a_direct_server_of_this_folder_is_told_by_its_command_line(self):
        b = Box(self)
        self.assertFalse(S.direct_server_process(os.getpid(), b.sock))        # this process never counts
        self.assertFalse(S.direct_server_process(1, b.sock))
        self.assertFalse(S.direct_server_process("1", b.sock))
        pid = b.start(["--bind", b.sock])
        self.assertTrue(S.direct_server_process(pid, b.sock))
        self.assertTrue(S.direct_server_process(pid, os.path.join(b.root, ".", "st", "run", "server-direct.sock")))
        self.assertFalse(S.direct_server_process(pid, os.path.join(b.root, "other", "server-direct.sock")))
        os.kill(pid, signal.SIGTERM)
        b.wait_left(pid)
        t_end = time.monotonic() + 10
        while S.direct_server_process(pid, b.sock) and time.monotonic() < t_end:
            time.sleep(0.05)
        self.assertFalse(S.direct_server_process(pid, b.sock))


class TestADirectServerStillStarting(unittest.TestCase):
    """A search that found the job not loaded, in the gap between the bootout's end and the bootstrap, starts a
    direct server that takes run/server.lock and writes its record only a moment later (a real one about 0.14 s
    after its start): setup waits for it, within the job's budget, and then asks it to leave; nothing the rule
    doesn't name is waited for or signalled."""

    def assert_asked_and_gone(self, b, pid, problems):
        self.assertEqual(problems, [])
        self.assertEqual(b.wait_left(pid, 5), "signal 15")
        self.assertTrue(any(("pid %d" % pid) in s and "leave" in s for s in b.said), b.said)
        self.assertTrue(S.server_lock_free(b.state))
        self.assertIsNone(S.direct_server(b.state))
        self.assertEqual(b.start(["--launchd"], probe=True), 0)    # launchd's server takes the lock

    def test_one_started_as_launchd_lets_go_is_asked_once_it_has_recorded_itself(self):
        b = Box(self)
        b.loaded()
        b.conf(polls=2)
        b.on_hook("on-unlisted", b.standin_cmd(delay_s=0.3))         # no lock and no record for 0.3 s
        problems, _ = b.load()
        pid = b.spawned()[0]
        self.assertEqual(b.calls()[-1], "bootstrap")
        self.assert_asked_and_gone(b, pid, problems)

    def test_one_started_during_the_bootstrap_holding_the_lock_before_its_record(self):
        b = Box(self)
        b.on_hook("during-bootstrap", b.standin_cmd(record_delay_s=0.4))    # the lock held, no record for 0.4 s
        problems, _ = b.load()
        self.assert_asked_and_gone(b, b.spawned()[0], problems)

    def test_one_whose_shell_hasnt_started_it_yet(self):
        b = Box(self)
        go = os.path.join(b.out, "go")
        os.mkfifo(go, 0o600)
        b.on_hook("during-bootstrap", b.standin_cmd(wrapper_fifo=go))      # /bin/sh, the server once told to
        found = S.starting_direct_servers
        told = []

        def look(state, env=None):
            # setup's look; the first that finds the shell tells it to become the server and returns once that has
            # recorded itself, so no look falls on the exec, a moment in which no look can name either of them
            servers, shells = found(state, env)
            pid = (b.spawned() or [None])[0]
            if pid in shells and not told:
                t_end = time.monotonic() + 20
                while not told and time.monotonic() < t_end:          # the shell opens the FIFO as it begins
                    try:
                        fd = os.open(go, os.O_WRONLY | os.O_NONBLOCK)
                    except OSError as e:
                        if e.errno != errno.ENXIO:                      # ENXIO: not open for reading yet
                            raise
                        time.sleep(0.01)
                        continue
                    os.write(fd, b"go\n")
                    os.close(fd)
                    told.append(pid)
                ready = os.path.join(b.out, "ready-%d" % pid)
                while not os.path.exists(ready) and time.monotonic() < t_end:
                    time.sleep(0.01)
            return servers, shells
        with mock.patch.object(S, "starting_direct_servers", look):
            problems, _ = b.load()
        pid = b.spawned()[0]
        self.assertEqual(told, [pid])                                   # a look found the shell
        self.assertTrue(any(("its shell, pid %d" % pid) in s for s in b.said), b.said)   # and setup waited for it
        self.assert_asked_and_gone(b, pid, problems)

    def test_one_that_never_records_itself_is_a_problem_within_the_budget_and_isnt_signalled(self):
        b = Box(self)
        b.on_hook("during-bootstrap", b.standin_cmd(record=False))
        problems, took = b.load(budget=1.0)
        pid = b.spawned()[0]
        self.assertLess(took, 3)
        self.assertGreaterEqual(took, 0.9)
        self.assertTrue(b.is_loaded())
        self.assertEqual(len(problems), 1, problems)
        for word in (SERVER, "pid %d" % pid, "run/server.json", "kill %d" % pid, "wait for this job ran out"):
            self.assertIn(word, problems[0])
        time.sleep(0.2)
        self.assertIsNone(b.left(pid))                              # never signalled
        self.assertTrue(b.alive(pid))
        self.assertFalse(S.server_lock_free(b.state))

    def test_a_lock_holder_nothing_names_is_a_problem_naming_the_lock_and_isnt_signalled(self):
        import fcntl
        b = Box(self)
        fd = os.open(os.path.join(b.run, "server.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)                # this process: a signal would end the test
        done = os.path.join(b.out, "bootstrapped")
        write_exec(os.path.join(b.lc, "during-bootstrap"), "#!/bin/bash\n: > %s\n" % shlex.quote(done))
        looks = []                                                  # each look at the lock: after the bootstrap?
        holder = S._lock_holder

        def look(state):
            looks.append(os.path.exists(done))
            return holder(state)
        with mock.patch.object(S, "_lock_holder", look):
            problems, took = b.load(budget=2.0)
        self.assertEqual(looks.count(False), 1, looks)              # the bootstrap isn't held back for it: one look
        self.assertGreaterEqual(took, 1.9)                          # the look after it waits, then names it
        self.assertLess(took, 5)
        self.assertTrue(b.is_loaded())
        self.assertEqual(len(problems), 1, problems)
        for word in (SERVER, "run/server.lock", "lsof", os.path.join(b.run, "server.lock"),
                     "`hayfind setup --load server`"):
            self.assertIn(word, problems[0])

    def test_a_real_direct_server_started_meanwhile_is_asked_once_recorded(self):
        b = Box(self)
        q = shlex.quote
        env = dict((k, v) for k, v in os.environ.items() if k.startswith("HAYFIND_") and k != "HAYFIND_HOME")
        env.update(PATH="/usr/bin:/bin", HOME=b.home, HAYFIND_HOME=b.state)
        # started as client.spawn_direct starts one; the hook returns once it has recorded itself, so how long a
        # runner takes to start it decides nothing (setup's wait for one still starting is the stand-ins' to show)
        recorded = "/usr/bin/grep -Eq '\"pid\": '\"$p\"'[,}]' %s 2>/dev/null" % q(os.path.join(b.run, "server.json"))
        write_exec(os.path.join(b.lc, "during-bootstrap"),
                   "#!/bin/bash\nenv -i %s %s -I -B %s server serve --bind %s </dev/null >%s 2>&1 &\necho $! > %s\n"
                   "%s\n" % (" ".join("%s=%s" % (k, q(v)) for k, v in sorted(env.items())), q(sys.executable),
                             q(str(LIBEXEC / "hayfind-run")), q(b.sock), q(os.path.join(b.out, "direct.log")),
                             q(os.path.join(b.out, "spawned-0")), b.until_each("$!", recorded)))
        self.addCleanup(b.kill_spawned)
        problems, _ = b.load()
        pid = b.spawned()[0]
        self.assertEqual(problems, [])
        self.assertTrue(any(("pid %d" % pid) in s and "leave" in s for s in b.said), b.said)
        t_end = time.monotonic() + 10
        while S.process_args(pid) and time.monotonic() < t_end:
            time.sleep(0.05)
        self.assertIsNone(S.process_args(pid))
        self.assertTrue(S.server_lock_free(b.state))
        self.assertIsNone(S.direct_server(b.state))
        self.assertEqual(b.start(["--launchd"], probe=True), 0)    # launchd's server takes the lock

    def test_launchds_own_server_starting_meanwhile_is_waited_for_until_recorded(self):
        b = Box(self)
        b.on_hook("during-bootstrap", b.standin_cmd(args=["--launchd"], record_delay_s=0.3))
        problems, took = b.load(budget=10.0)
        pid = b.spawned()[0]
        self.assertEqual(problems, [])
        self.assertLess(took, 5)
        time.sleep(0.2)
        self.assertIsNone(b.left(pid))
        self.assertTrue(b.alive(pid))

    def test_another_folders_server_starting_meanwhile_is_neither_waited_for_nor_asked(self):
        b = Box(self)
        cmds = []
        for i, kw in enumerate(({"delay_s": 0.3}, {"wrapper_s": 0.3})):     # one folder each, so both stay
            other = os.path.join(b.root, "other%d" % i, "run")
            os.makedirs(other)
            cmds.append(b.standin_cmd(args=["--bind", os.path.join(other, "server-direct.sock")], run=other, **kw))
        b.on_hook("during-bootstrap", *cmds)
        problems, took = b.load(budget=10.0, poll=5.0)               # a wait would take 5 s
        self.assertEqual(problems, [])
        self.assertLess(took, 4)
        for pid in b.spawned():
            self.assertIsNone(b.wait_left(pid, 1.5))
            self.assertTrue(b.alive(pid))

    def test_code_before_the_program_is_neither_waited_for_nor_asked(self):
        b = Box(self)
        code = BEGAN + "; import time; time.sleep(30)"
        b.on_hook("during-bootstrap", b.standin_cmd(before=["-c" + code]), b.standin_cmd(before=["-Ic" + code]),
                  b.standin_cmd(before=["-I", "-B", "-c", "-1;" + code]))
        problems, took = b.load(budget=10.0, poll=5.0)
        self.assertEqual(problems, [])
        self.assertLess(took, 4)
        for pid in b.spawned():
            self.assertTrue(b.alive(pid))
        self.assertTrue(S.server_lock_free(b.state))


PROBE = "import os, sys, time\nopen(os.environ['READY'], 'w').close()\ntime.sleep(30)\n"


class TestTheCommandLineRule(unittest.TestCase):
    """direct_server_process against command lines close to a direct server's, each refused by one rule alone:
    the interpreter, only its flags before the program, the program's name, the subcommand, nothing after the
    socket, an absolute socket path of this folder, the owner, and the record's pid as the kernel has it."""

    def setUp(self):
        self.b = Box(self)
        self.n = 0

    def spawn(self, argv, cwd=None, stdin=None):
        """A process started with exactly `argv`, once it is ready; it never outlives the test."""
        self.n += 1
        ready = os.path.join(self.b.out, "probe-%d" % self.n)
        p = subprocess.Popen(argv, env={"PATH": "/usr/bin:/bin", "READY": ready}, cwd=cwd,
                             stdin=subprocess.PIPE if stdin else subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        threading.Thread(target=p.wait, daemon=True).start()
        self.addCleanup(Box._end, p)
        if p.stdin is not None:
            self.addCleanup(p.stdin.close)
        t_end = time.monotonic() + 15
        while not os.path.exists(ready):
            if time.monotonic() > t_end or p.poll() is not None:
                raise AssertionError("didn't start: %r" % (argv,))
            time.sleep(0.02)
        return p

    def prog(self, name, text=PROBE):
        path = os.path.join(self.b.libexec, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def judge(self, argv, cwd=None, stdin=False):
        p = self.spawn(argv, cwd, stdin)
        return S.direct_server_process(p.pid, self.b.sock)

    def test_the_shape_a_search_starts_matches_with_or_without_flags(self):
        prog = self.prog("hayfind-run")
        self.assertTrue(self.judge([sys.executable, "-I", "-B", prog, "server", "serve", "--bind", self.b.sock]))
        self.assertTrue(self.judge([sys.executable, prog, "server", "serve", "--bind", self.b.sock]))

    def test_another_interpreter_running_a_script_of_that_name(self):
        prog = self.prog("hayfind-run", ': > "$READY"\nread line\n')       # waits on its stdin, starts nothing
        self.assertFalse(self.judge(["/bin/bash", prog, "server", "serve", "--bind", self.b.sock], stdin=True))

    def test_code_before_the_program(self):
        prog = self.prog("hayfind-run")
        self.assertFalse(self.judge([sys.executable, "-c", PROBE, prog, "server", "serve", "--bind", self.b.sock]))

    def test_code_or_a_module_attached_to_its_flag_before_the_program(self):
        prog = self.prog("hayfind-run")
        self.prog("probe_mod.py")
        code = "-1;" + PROBE.replace("\n", ";").rstrip(";")              # code that starts like a flag
        for before in (["-c" + PROBE], ["-Ic" + PROBE], ["-IBc" + PROBE], ["-I", "-B", "-c", code], ["-c", code],
                       ["-mprobe_mod"], ["-Bmprobe_mod"], ["-m", "probe_mod"]):
            with self.subTest(before=[a[:12] for a in before]):
                self.assertFalse(self.judge([sys.executable] + before + [prog, "server", "serve", "--bind",
                                                                         self.b.sock], cwd=self.b.libexec))

    def test_the_program_read_from_stdin(self):
        prog = self.prog("hayfind-run")
        self.n += 1
        ready = os.path.join(self.b.out, "probe-%d" % self.n)
        p = subprocess.Popen([sys.executable, "-", prog, "server", "serve", "--bind", self.b.sock],
                             env={"PATH": "/usr/bin:/bin", "READY": ready}, stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        threading.Thread(target=p.wait, daemon=True).start()
        self.addCleanup(Box._end, p)
        p.stdin.write(PROBE.encode())
        p.stdin.close()
        t_end = time.monotonic() + 15
        while not os.path.exists(ready) and time.monotonic() < t_end and p.poll() is None:
            time.sleep(0.02)
        self.assertTrue(os.path.exists(ready))
        self.assertFalse(S.direct_server_process(p.pid, self.b.sock))

    def test_flags_whose_own_argument_holds_those_letters(self):
        prog = self.prog("hayfind-run")
        for before in (["-Wignore::DeprecationWarning"], ["-I", "-Xfrozen_modules=off"], ["-IB"]):
            with self.subTest(before=before):
                self.assertTrue(self.judge([sys.executable] + before + [prog, "server", "serve", "--bind",
                                                                        self.b.sock]))

    def test_another_program_name(self):
        for name in ("hayfind-run-x", "hayfind-runner", "xhayfind-run"):
            with self.subTest(name=name):
                self.assertFalse(self.judge([sys.executable, self.prog(name), "server", "serve", "--bind",
                                             self.b.sock]))

    def test_another_subcommand(self):
        prog = self.prog("hayfind-run")
        for tail in (["server", "status", "--bind", self.b.sock], ["index", "serve", "--bind", self.b.sock],
                     ["server", "serve", "--launchd"]):
            with self.subTest(tail=tail):
                self.assertFalse(self.judge([sys.executable, prog] + tail))

    def test_an_argument_after_the_socket(self):
        prog = self.prog("hayfind-run")
        self.assertFalse(self.judge([sys.executable, prog, "server", "serve", "--bind", self.b.sock, "x"]))

    def test_a_relative_socket_path(self):
        prog = self.prog("hayfind-run")
        here = os.getcwd()
        os.chdir(self.b.state)              # so the relative path would resolve to this folder's socket here too
        self.addCleanup(os.chdir, here)
        self.assertFalse(self.judge([sys.executable, prog, "server", "serve", "--bind", "run/server-direct.sock"],
                                    cwd=self.b.state))

    def test_the_socket_of_a_folder_whose_name_starts_alike(self):
        other = os.path.join(self.b.state + "2", "run")
        os.makedirs(other)
        self.assertFalse(self.judge([sys.executable, self.prog("hayfind-run"), "server", "serve", "--bind",
                                     os.path.join(other, "server-direct.sock")]))

    def test_another_users_process(self):
        p = self.spawn([sys.executable, self.prog("hayfind-run"), "server", "serve", "--bind", self.b.sock])
        uid, argv = S.process_args(p.pid)
        self.assertEqual(uid, os.getuid())
        self.assertTrue(S.direct_server_process(p.pid, self.b.sock))
        with mock.patch.object(S, "process_args", return_value=(uid + 1, argv)):   # what another user's has
            self.assertFalse(S.direct_server_process(p.pid, self.b.sock))
        self.assertIsNone(S.process_args(1))               # launchd's own: the kernel gives nothing
        self.assertFalse(S.direct_server_process(1, self.b.sock))

    def test_odd_pids_in_the_record(self):
        p = self.spawn([sys.executable, self.prog("hayfind-run"), "server", "serve", "--bind", self.b.sock])
        for pid in (0, -1, 1, True, str(p.pid), None, 1.5, os.getpid(), 2 ** 40, 2 ** 32 + p.pid):
            with self.subTest(pid=pid):
                self.b.record(pid=pid, mode="bind", sock=self.b.sock)
                self.assertIsNone(S.direct_server(self.b.state))
        self.b.record(pid=p.pid, mode="bind", sock=self.b.sock)
        self.assertEqual(S.direct_server(self.b.state)["pid"], p.pid)

    def test_a_stale_record_naming_a_dead_pid(self):
        p = self.spawn([sys.executable, self.prog("hayfind-run"), "server", "serve", "--bind", self.b.sock])
        self.b.record(pid=p.pid, mode="bind", sock=self.b.sock)
        self.assertIsNotNone(S.direct_server(self.b.state))
        p.kill()
        t_end = time.monotonic() + 10
        while S.direct_server(self.b.state) is not None and time.monotonic() < t_end:
            time.sleep(0.05)
        self.assertIsNone(S.direct_server(self.b.state))
        self.assertIsNone(S.stop_direct_server(self.b.state, time.monotonic() + 1, 0.05, self.b.env,
                                               self.b.said.append))
        self.assertEqual(self.b.said, [])


class TestDoctorJobRows(unittest.TestCase):
    """doctor's job rows on a set-up home, launchd's answers from a stand-in that lists every job as STUB_STATE."""

    LAUNCHCTL = r'''#!/bin/bash
echo "$*" >> "$CALLS_DIR/launchctl.txt"
case "$1" in
  print) [ -n "${STUB_STATE:-}" ] || exit 113
         printf '%s = {\n\tstate = %s\n' "$2" "$STUB_STATE"; [ -n "${STUB_PID:-}" ] && printf '\tpid = %s\n' "$STUB_PID"
         printf '}\n'; exit 0 ;;
  *) exit 0 ;;
esac
'''

    def setUp(self):
        self.w = Doctor(self)
        self.prof = self.w.profile(tools())
        r = self.w.setup("--load", "all", HAYFIND_PROFILE=self.prof)     # deployed: the server's program is there
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        write_exec(self.w.launchctl, self.LAUNCHCTL)

    def doctor(self, **env):
        return self.w.doctor(HAYFIND_PROFILE=self.prof, **env)

    def test_steady_states_are_loaded(self):
        for st in ("running", "not running"):
            with self.subTest(state=st):
                rc, c, _ = self.doctor(STUB_STATE=st)
                self.assertEqual(rc, 0)
                self.assertEqual(c["job.server"]["level"], "ok")
                self.assertEqual(c["job.server"]["message"], "%s installed and loaded" % SERVER)

    def test_a_job_still_going_away_warns(self):
        rc, c, _ = self.doctor(STUB_STATE="SIGTERMed", STUB_PID=str(PID))
        self.assertEqual(rc, 0)
        row = c["job.server"]
        self.assertEqual(row["level"], "warn")
        self.assertIn("launchd lists it as SIGTERMed (pid %d)" % PID, row["message"])
        self.assertIn("`hayfind setup --load server`", row["hint"])
        self.assertIn("`hayfind setup --load all`", c["job.index"]["hint"])

    def test_a_signalled_job_is_going_away_and_another_state_is_worded_neutrally(self):
        for st in ("SIGTERMed", "SIGKILLed"):
            with self.subTest(state=st):
                rc, c, _ = self.doctor(STUB_STATE=st, STUB_PID=str(PID))
                row = c["job.server"]
                self.assertEqual(row["level"], "warn")
                self.assertIn("launchd lists it as %s (pid %d)" % (st, PID), row["message"])
                self.assertIn("going away", row["message"])
        for st in ("spawn scheduled", "spawning"):
            with self.subTest(state=st):
                rc, c, _ = self.doctor(STUB_STATE=st)
                row = c["job.server"]
                self.assertEqual(row["level"], "warn")
                self.assertIn("launchd lists it as %s," % st, row["message"])
                for word in ("bootout", "going away", "stuck", "signalled"):
                    self.assertNotIn(word, row["message"])
                self.assertIn("run `hayfind doctor` again in a few seconds", row["hint"])
                self.assertIn("`hayfind setup --load server`", row["hint"])

    def test_a_direct_server_while_the_job_is_going_away_names_that_state(self):
        b = Box(self)
        pid = b.start(["--bind", os.path.join(self.w.state, "run", "server-direct.sock")],
                      run=os.path.join(self.w.state, "run"))
        rc, c, _ = self.doctor(STUB_STATE="SIGTERMed", STUB_PID=str(PID))
        self.assertEqual(rc, 3)
        row = c["job.server"]
        self.assertEqual(row["level"], "fail")
        self.assertIn("%s is listed by launchd as SIGTERMed (pid %d), but a direct server (pid %d)" % (SERVER, PID,
                                                                                                         pid),
                      row["message"])
        self.assertNotIn("is loaded", row["message"])
        rc, c, _ = self.doctor(STUB_STATE="running")
        self.assertIn("%s is loaded, but a direct server (pid %d)" % (SERVER, pid), c["job.server"]["message"])
        self.assertIsNone(b.left(pid))

    def test_a_failed_load_from_before_the_last_boot_is_left_out(self):
        os.makedirs(os.path.join(self.w.state, "state"), exist_ok=True)
        with open(os.path.join(self.w.state, *S.LOAD_RECORD), "w") as f:
            json.dump({SERVER: {"problem": "launchctl bootstrap exited 5", "at": "2000-01-01T00:00:00Z"}}, f)
        rc, c, _ = self.doctor(STUB_STATE="running")
        self.assertEqual(c["job.server"]["level"], "ok")
        self.assertEqual(c["job.server"]["message"], "%s installed and loaded" % SERVER)

    def test_a_job_listed_after_a_failed_load_warns(self):
        S.note_loads(self.w.state, {SERVER: "%s: launchctl bootstrap exited 5 Bootstrap failed: 5: Input/output "
                                            "error\nTry re-running the command as root for richer errors." % SERVER})
        rc, c, _ = self.doctor(STUB_STATE="not running")
        row = c["job.server"]
        self.assertEqual(row["level"], "warn")
        self.assertIn("setup's last --load couldn't load it (launchctl bootstrap exited 5 Bootstrap failed: 5: "
                      "Input/output error Try re-running", row["message"])
        self.assertIn("`hayfind setup --load server`", row["hint"])
        self.assertEqual(c["job.index"]["level"], "ok")
        rc, c, _ = self.doctor()
        self.assertEqual(c["job.server"]["level"], "warn")
        self.assertIn("is installed but not loaded (setup's last --load: launchctl bootstrap exited 5",
                      c["job.server"]["message"])
        self.assertEqual(c["job.index"]["message"], "%s is installed but not loaded" % labels.label("index"))

    def test_a_direct_server_holding_the_lock_while_the_job_is_loaded_fails(self):
        b = Box(self)
        pid = b.start(["--bind", os.path.join(self.w.state, "run", "server-direct.sock")],
                      run=os.path.join(self.w.state, "run"))
        before = self.w.listing()
        rc, c, out = self.doctor(STUB_STATE="running")
        self.assertEqual(rc, 3, json.dumps(out, indent=1))
        row = c["job.server"]
        self.assertEqual(row["level"], "fail")
        for s in ("direct server (pid %d)" % pid, "run/server.lock", "searches through it fail"):
            self.assertIn(s, row["message"])
        self.assertIn("`kill %d`" % pid, row["hint"])
        self.assertIn("`hayfind setup --load server`", row["hint"])
        self.assertEqual(c["job.index"]["level"], "ok")
        rc, c, _ = self.doctor()                                  # not loaded: the direct server is the fallback
        self.assertEqual(rc, 0)
        self.assertEqual(c["job.server"]["level"], "warn")
        self.assertEqual(c["job.server"]["message"], "%s is installed but not loaded" % SERVER)
        self.assertEqual(self.w.listing(), before)                # doctor wrote nothing
        self.assertIsNone(b.left(pid))                            # and signalled nothing

    def test_the_rows_as_doctor_share_prints_them(self):
        b = Box(self)
        pid = b.start(["--bind", os.path.join(self.w.state, "run", "server-direct.sock")],
                      run=os.path.join(self.w.state, "run"))
        for env, level, word in (({"STUB_STATE": "running"}, "fail", "direct server (pid %d)" % pid),
                                 ({"STUB_STATE": "SIGTERMed", "STUB_PID": str(PID)}, "fail",
                                  "direct server (pid %d)" % pid)):
            r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "doctor", "--share", "--json"],
                               env=self.w.env(HAYFIND_PROFILE=self.prof, **env), capture_output=True, text=True,
                               timeout=300, stdin=subprocess.DEVNULL, cwd=self.w.root)
            rows = {c["id"]: c for c in json.loads(r.stdout)["checks"]}
            self.assertEqual(rows["job.server"]["level"], level)
            self.assertIn(word, rows["job.server"]["message"])
            self.assertIn("kill %d" % pid, rows["job.server"]["hint"])
            for kind in labels.KINDS:
                self.assertNotIn(self.w.root, json.dumps(rows["job." + kind]))
        os.kill(pid, signal.SIGTERM)
        b.wait_left(pid)
        r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "doctor", "--share", "--json"],
                           env=self.w.env(HAYFIND_PROFILE=self.prof, STUB_STATE="SIGTERMed", STUB_PID=str(PID)),
                           capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL, cwd=self.w.root)
        row = {c["id"]: c for c in json.loads(r.stdout)["checks"]}["job.server"]
        self.assertEqual(row["level"], "warn")
        self.assertIn("SIGTERMed (pid %d)" % PID, row["message"])


if __name__ == "__main__":
    unittest.main()
