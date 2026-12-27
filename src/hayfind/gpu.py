"""gpu.py: one model process at a time.

Every process that loads a real model (the server, embed, the challenger embed, replay, a smoke run, a model
check and a benchmark) holds one exclusive flock on common.GPU.lock for as long as it holds a model. The lock
sits in the profile's gpu.lock_dir (else <state>/run), so a scratch-home smoke run whose profile names the same
folder still waits for the real server; only fake-model unit tests may move it (common refuses HAYFIND_GPU_DIR
otherwise). The kernel drops a flock when its
process dies, so there is never a stale lock: gpu.owner.json is only a label, trusted while its pid lives
and the lock is really held.

A search wins: the server writes yield.request ({pid, at}) when a batch role (embed, challenger, replay)
holds the lock, and those roles check should_yield() between encode calls, commit, unload and exit 75.
The smoke and check roles never yield but finish in minutes, so the server waits for them (and gives up
after 90 s). The bench never yields and holds the lock for hours, so the server doesn't wait for it at all:
the search answers in exact mode at once (2026-11-03: a 2.4 s exact search had cost 92 s).

    gpu = GpuLock("embed", ["nemotron3-8b@1a2b3c4d"])
    if not gpu.acquire(wait_s=1200, ask_yield=False, deadline=dl): sys.exit(5)
    ...
    if gpu.should_yield(): commit(); unload(); gpu.release(); sys.exit(EXIT_YIELDED)

`embed run` passes acquire() an on_wait, so a run that waits says who holds the lock (its role and pid, from the
owner label), once and then every WAIT_SAY_S seconds.

stdlib only; runs on /usr/bin/python3 3.9.6 and on the venv. Also a tiny CLI:
    hayfind gpu owner                    print the owner as JSON (null when free)
    hayfind gpu wait-free [--timeout S]  exit 0 once the lock is free, 1 on timeout
"""
from __future__ import annotations

import argparse
import errno
import fcntl
import json
import os
import sys
import time
from datetime import datetime

from hayfind import common as C  # noqa: E402
from hayfind import statefolder as SF  # noqa: E402

EXIT_YIELDED = 75
EXIT_ON_BATTERY = 76
ROLES = ("server", "embed", "challenger", "replay", "smoke", "check", "bench")
YIELDING = ("embed", "challenger", "replay")   # step aside for a search; the others never do
LONG_HOLDERS = ("bench",)                      # never yield and run for hours: a search doesn't wait for them
POLL_S = 0.2                                   # how often a waiting acquire() retries the flock
WAIT_SAY_S = 60.0                              # how often acquire(on_wait=…) says again who still holds it


def _gpu_dir():
    """The lock's folder, made 0700 on first use, but only when its parent exists: the default parent is the
    state folder, which only `hayfind setup` creates (with its Time Machine exclusion), and `hayfind setup` makes
    the folder the profile's gpu.lock_dir names, with its parents. A gpu.lock_dir with `..` after the state folder,
    which setup takes and statefolder.make() refuses, is made here as setup makes it: mkdir, then chmod 0700."""
    d = C.GPU_DIR
    if not d.is_dir():
        if not d.parent.is_dir():
            raise FileNotFoundError("the GPU lock folder %s can't be made: %s doesn't exist; "
                                    "`hayfind setup --no-deploy` makes the folder the profile's gpu.lock_dir names "
                                    "(unset: the state folder's run/)"
                                    % (d, d.parent))
        h = C.HOME.parts
        if d.parts[:len(h)] == h and ".." in d.parts[len(h):]:
            try:
                os.mkdir(str(d), 0o700)
            except FileExistsError:
                if not d.is_dir():
                    raise
            else:
                os.chmod(str(d), 0o700)
        else:
            SF.make(d, C.HOME)                           # 0700 outright inside the state folder (its run/)
    return d


def _open_lock():
    _gpu_dir()
    return os.open(str(C.GPU.lock), os.O_RDWR | os.O_CREAT, 0o600)


def _read_json(path):
    try:
        with open(str(path)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_json(path, data):
    """Atomic: a reader never sees half a file. The temporary file "<path>.<pid>.tmp" is always made new (O_EXCL)
    and never opened through a symlink (O_NOFOLLOW), so a name planted there (a symlink, a hard link, another
    account's file) is never written through. One left at that name by an earlier process of this pid (it died
    between its write and its rename) is removed first, but only when it is a regular file this account owns;
    anything else there stops the write (FileExistsError), and nothing it points at is touched. The rename
    replaces `path` itself, never a file a symlink at `path` points to."""
    import stat
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        st = os.lstat(tmp)
    except FileNotFoundError:
        st = None
    if st is not None and stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid():
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        buf = memoryview(json.dumps(data, sort_keys=True).encode())
        while buf:
            n = os.write(fd, buf)
            if n <= 0:
                raise OSError(errno.EIO, "nothing written", tmp)
            buf = buf[n:]
    except BaseException:
        os.close(fd)
        try:
            os.unlink(tmp)                       # ours: O_EXCL made it
        except OSError:
            pass
        raise
    os.close(fd)
    os.replace(tmp, str(path))


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (TypeError, ValueError, OverflowError):
        return False
    return True


def _held():
    """True if some process holds the lock right now. A shared, non-blocking probe released at once: it
    never waits, and a waiting acquire() just retries on its next poll."""
    try:
        fd = os.open(str(C.GPU.lock), os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError as e:
            if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
                return True
            raise
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def owner():
    """gpu.owner.json ({pid, role, models, started}) while its pid is alive and the lock is held, else None."""
    o = _read_json(C.GPU.owner)
    if not isinstance(o, dict) or not _pid_alive(o.get("pid")):
        return None
    return o if _held() else None


def wait_free(timeout_s=None):
    """Block until no process holds the lock; False if timeout_s passed first (None = no limit)."""
    t0 = time.monotonic()
    while True:
        if not C.GPU.lock.exists() or not _held():
            return True
        if timeout_s is not None and time.monotonic() - t0 >= timeout_s:
            return False
        time.sleep(POLL_S)


class GpuLock:
    def __init__(self, role, models=None):
        if role not in ROLES:
            raise ValueError("unknown GPU role %r (one of %s)" % (role, ", ".join(ROLES)))
        self.role = role
        self.models = list(models or [])
        self.fd = None
        self.started = None              # time.time() when we got the lock: yield requests older than it are spent

    @property
    def held(self):
        return self.fd is not None

    def acquire(self, wait_s, ask_yield=False, deadline=None, on_wait=None):
        """Take the lock. wait_s: seconds to keep trying (0 = one try, None = no limit); a deadline
        (common.deadline_left) also ends the wait. ask_yield (the server only): while a yielding role
        holds the lock, write yield.request for it, once per holder. on_wait (embed run): called as
        on_wait(holder, waited_s) while this waits, holder being owner()'s record (None when no live label names
        one): once when the wait starts, at once when another labelled holder takes over, and every WAIT_SAY_S
        seconds while the same one holds it; never on a one-try or a wait that has ended. True once held."""
        if self.fd is not None:
            return True
        fd = _open_lock()
        t0 = time.monotonic()
        asked = set()
        said = None                                  # (role and pid, when, record) of what on_wait last heard
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as e:
                    if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                        raise
                if ask_yield:
                    o = owner()
                    if o and o.get("role") in LONG_HOLDERS:     # waiting can't end before the wait does
                        os.close(fd)
                        return False
                    if o and o.get("role") in YIELDING and o.get("pid") not in asked:
                        # `at` must be newer than the holder's start, which it is: the holder already holds
                        _write_json(C.GPU.yield_req, {"pid": os.getpid(), "role": self.role, "at": time.time(),
                                                      "for_pid": o.get("pid"), "ts": C.now_iso()})
                        asked.add(o.get("pid"))
                if wait_s is not None and time.monotonic() - t0 >= wait_s:
                    os.close(fd)
                    return False
                if C.deadline_passed(deadline):
                    os.close(fd)
                    return False
                if on_wait is not None:
                    o = owner()
                    if o is None and said is not None:   # a label between holders: the last one heard stands
                        o = said[2]
                    who = (o.get("role"), o.get("pid")) if o else None
                    now = time.monotonic()
                    if said is None or who != said[0] or now - said[1] >= WAIT_SAY_S:
                        said = (who, now, o)
                        on_wait(o, now - t0)
                time.sleep(POLL_S)
        except BaseException:
            if self.fd is None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise
        self.fd = fd
        self.started = time.time()
        try:
            _write_json(C.GPU.owner, {"pid": os.getpid(), "role": self.role, "models": self.models,
                                      "started": C.now_iso(), "started_epoch": self.started})
        except BaseException:
            # a label that can't be written (a name planted at its temporary file, a full disk) leaves no lock
            # held: the caller gets the error, not the lock, so nobody would release it
            self.fd = self.started = None
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        if asked:                                    # our own request is answered: don't leave it lying around
            req = _read_json(C.GPU.yield_req)
            if isinstance(req, dict) and req.get("pid") == os.getpid():
                try:
                    os.unlink(str(C.GPU.yield_req))
                except OSError:
                    pass
        return True

    def set_models(self, models):
        """Relabel what this holder has loaded (the server adds the reranker after the embedder)."""
        self.models = list(models)
        if self.fd is not None:
            _write_json(C.GPU.owner, {"pid": os.getpid(), "role": self.role, "models": self.models,
                                      "started": datetime.fromtimestamp(self.started, C.ZONE).isoformat(
                                          timespec="seconds"),
                                      "started_epoch": self.started})

    def release(self):
        if self.fd is None:
            return
        o = _read_json(C.GPU.owner)
        if isinstance(o, dict) and o.get("pid") == os.getpid():
            try:
                os.unlink(str(C.GPU.owner))
            except OSError:
                pass
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            os.close(self.fd)
            self.fd = None

    def should_yield(self):
        """True once yield.request names a request newer than our start. Only the yielding roles act on it."""
        if self.fd is None or self.started is None:
            return False
        req = _read_json(C.GPU.yield_req)
        if not isinstance(req, dict):
            return False
        try:
            return float(req.get("at", 0)) > self.started
        except (TypeError, ValueError):
            return False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hayfind gpu", description="hayfind's GPU lock")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("owner")
    p = sub.add_parser("wait-free")
    p.add_argument("--timeout", type=float, default=None, help="seconds (default: no limit)")
    a = ap.parse_args(argv)
    if a.cmd == "owner":
        print(json.dumps(owner(), ensure_ascii=False))
        return 0
    return 0 if wait_free(a.timeout) else 1


if __name__ == "__main__":
    sys.exit(main())
