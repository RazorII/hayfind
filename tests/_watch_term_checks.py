"""_watch_term_checks.py: a heavy step's watcher (scheduler.watch) and the TERM the job ends it with, checked by
test_s_watch_term on /usr/bin/python3 (the job's interpreter for the scheduler) and test_v_watch_term on the venv's.

The job kills the watcher the moment the heavy step exits (job_steps.sh run_heavy: `wait "$pid"`, then `kill
"$wpid"`), and the scheduler's TERM handler raises SystemExit. A TERM that landed while the watcher was writing or
taking back its yield.request used to cut that short and leave the request behind. These checks send the TERM at
exactly those moments, in this process, with the scheduler's own handler installed: the request is gone afterwards,
the TERM still ends the watcher (SystemExit with the scheduler's exit code), and no signal stays blocked.
"""
from __future__ import annotations

import os
import shutil
import signal
import tempfile
import types
from pathlib import Path

from hayfind import scheduler as SC

STEP_PID = 424242          # the watched step's pid: never signalled, only compared with the GPU owner's


class WatchTermChecks(object):
    """Mixed into a unittest.TestCase by the two test files."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-wterm-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.gdir = self.tmp / "gpu"
        self.gdir.mkdir(mode=0o700)
        self.req = self.gdir / "yield.request"
        self.mark = self.tmp / "user-returned"
        previous = signal.signal(signal.SIGTERM, SC._on_term)     # the handler `scheduler.py watch` installs
        self.addCleanup(signal.signal, signal.SIGTERM, previous)
        self.addCleanup(signal.pthread_sigmask, signal.SIG_SETMASK, signal.pthread_sigmask(signal.SIG_BLOCK, []))
        for name in ("gpu_owner", "_read_json", "os"):
            self.addCleanup(setattr, SC, name, getattr(SC, name))
        # The step holds the GPU from the start: the watcher may ask it to yield as soon as the user is back.
        SC.gpu_owner = lambda gdir: {"pid": STEP_PID, "started_epoch": 0.0} if gdir == str(self.gdir) else None
        self.probes = types.SimpleNamespace(idle_s=lambda: 0.0)   # the user is back

    def term_self(self):
        os.kill(os.getpid(), signal.SIGTERM)

    def watch(self, alive, sleep=lambda s: None):
        return SC.watch(STEP_PID, str(self.mark), self.probes, str(self.gdir), 300, poll_s=0.0, sleep=sleep,
                        alive=alive)

    def assert_ended_clean(self, cm):
        self.assertEqual(cm.exception.code, SC.EXIT_OK)              # the TERM still ended the watcher
        self.assertTrue(self.mark.exists())                          # the user's return was noted
        self.assertEqual(sorted(p.name for p in self.gdir.iterdir()), [])   # no request, no half-written one
        self.assertNotIn(signal.SIGTERM, signal.pthread_sigmask(signal.SIG_BLOCK, []))   # nothing left blocked

    def test_a_term_as_the_watcher_takes_its_request_back(self):
        """The step has exited and the watcher has seen it; the job's TERM arrives as it reads its request back."""
        looks = iter([True])                                          # one look while the step runs, then gone
        ended = []

        def alive(pid):
            if next(looks, False):
                return True
            ended.append(pid)
            return False
        real_read = SC._read_json

        def read(path):
            if ended and path == str(self.req):
                self.term_self()
            return real_read(path)
        SC._read_json = read
        with self.assertRaises(SystemExit) as cm:
            self.watch(alive)
        self.assertEqual(ended, [STEP_PID])
        self.assert_ended_clean(cm)

    def test_a_term_while_the_watcher_writes_its_request(self):
        """The TERM lands between the request's temp file and its rename into place."""
        real_os = os
        sent = []

        def replace(src, dst):
            if dst == str(self.req) and not sent:
                sent.append(dst)
                self.term_self()
            return real_os.replace(src, dst)
        SC.os = types.SimpleNamespace(**{k: getattr(real_os, k) for k in dir(real_os) if not k.startswith("__")})
        SC.os.replace = replace
        looks = iter(range(50))
        with self.assertRaises(SystemExit) as cm:
            self.watch(lambda pid: next(looks, None) is not None)
        self.assertEqual(sent, [str(self.req)])
        self.assert_ended_clean(cm)

    def test_a_term_between_looks_ends_the_watcher_at_once(self):
        """A TERM during the sleep between looks ends the watcher there, with the step still running."""
        looks = []

        def alive(pid):
            looks.append(pid)
            return len(looks) < 50

        def sleep(s):
            self.term_self()
        with self.assertRaises(SystemExit) as cm:
            self.watch(alive, sleep=sleep)
        self.assertEqual(looks, [STEP_PID])                           # one look, then the TERM in its sleep
        self.assert_ended_clean(cm)
