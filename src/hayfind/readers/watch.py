"""watch.py: ends one step of a reader's work that takes too long, and lets the reader go on without it.

runner.py ends a whole child that goes over its time or memory, and then nothing of the file is read. A mail with one
header that Python's email package takes hours over still has its other headers and its body: so its reader gives each
step a time of its own.

    with Watch() as w:
        got, whole = w.within(seconds, call, argument, ...)

`got` is None and `whole` False when the call was stopped. Steps can stand inside steps. The time is this process's own,
so a busy Mac stops nothing. `most` is how many bytes the process may grow by meanwhile. A signal looks every TICK
seconds, and Python lets it in between two steps of its own and inside a long search for a pattern. Once it has
stopped a call, it looks no more until that call is over.

Only for a reader's own process: the signal is the whole process's, and only the main thread can have it.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import resource
import signal
import time

TICK = 0.01


class Late(BaseException):
    """A step's time is up. No Exception, so that code which goes on after any error doesn't go on after this one."""


class _Step(object):
    def __init__(self, seconds, most):
        self.ends = time.process_time() + seconds
        self.size = None if most is None else size() + most

    def over(self):
        return time.process_time() > self.ends or self.size is not None and size() > self.size


def size():
    """The most memory, in bytes, this process has had so far."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


class Watch(object):
    def __init__(self):
        self.steps = []

    def __enter__(self):
        self.was = signal.signal(signal.SIGPROF, self._look)
        signal.setitimer(signal.ITIMER_PROF, TICK, TICK)
        return self

    def __exit__(self, *_a):
        signal.setitimer(signal.ITIMER_PROF, 0)
        signal.signal(signal.SIGPROF, self.was)

    def _look(self, *_a):
        for step in self.steps:                          # the outermost first: it ends those inside it too
            if step.over():
                del self.steps[:]                        # a second one, while this one is on its way, would end the child
                raise Late(step)

    def within(self, seconds, call, *args, most=None):
        step, outer = _Step(seconds, most), self.steps[:]
        try:
            try:
                self.steps.append(step)
                got = call(*args)
            finally:
                self.steps[:] = outer
        except Late as e:
            self.steps[:] = outer
            if e.args[0] is not step:
                raise
            return None, False
        return got, True
