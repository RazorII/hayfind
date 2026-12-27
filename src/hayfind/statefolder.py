"""statefolder.py: the folders hayfind makes inside the state folder, made as `hayfind setup` leaves its own.

Only `hayfind setup` makes the state folder: 0700, excluded from Time Machine before anything lands in it, and each
folder in it 0700. The commands off the search path and the job programs make most of their folders inside it with
make(), which

- never makes the state folder itself: without it, it raises Missing (a FileNotFoundError) whose text is the one a
  command prints for a missing state folder (missing_text), and makes nothing;
- makes each missing folder between the state folder and the one asked for, one level at a time, and sets each to
  0700 outright: mkdir's mode is cut by the umask, and a parents=True mkdir gives the folders above the last the
  umask's mode, which can let other accounts in;
- sets a folder it finds on the way that lets other accounts in to 0700, and leaves the state folder itself and a
  link as they are (chmod would follow the link);
- with exclusive, makes the folder asked for itself, as a plain mkdir does: a run's own folder is new, never one
  (or a link) already in its place.

A folder outside the state folder (a test's own, a plug-in's) is made as before, with its parents. The job's shell
programs (run_job.sh, job_steps.sh, deploy.sh) do the same through their state_dir function, a link included.
Other folders inside it are made where they are used (the search path's own, a deploy's copy, the secret scan's and
the files reader's work folders, a model load's working folder); each is inside the 0700 state folder.

What a missing state folder means depends on the profile: with one, `hayfind setup --no-deploy` makes the folder again,
with its Time Machine exclusion, and does nothing else; with none, hayfind isn't set up yet.

stdlib only; runs on /usr/bin/python3 3.9 and the venv. notify imports it with no profile read, so it takes the state
folder as an argument and imports nothing of hayfind's.
"""
from __future__ import annotations

import errno
import os
import sqlite3
import stat
from pathlib import Path

MISSING = "%s doesn't exist: `hayfind setup --no-deploy` creates it, with its Time Machine exclusion"
NOT_SET_UP = "hayfind isn't set up yet: run `hayfind setup` in Terminal"


class Missing(FileNotFoundError):
    """The state folder isn't there: only `hayfind setup` makes it."""


def has_profile(env=None):
    """Is there a profile? Whether it can be used isn't asked: config's own errors say that. The place is the one
    config.py reads (ENV_PROFILE, DEFAULT_PATH)."""
    env = os.environ if env is None else env
    p = env.get("HAYFIND_PROFILE") or "~/.config/hayfind/profile.json"
    home = env.get("HOME")
    return os.path.lexists(home + p[1:] if home and p.startswith("~/") else os.path.expanduser(p))


def setup_command(env=None):
    """The setup that makes a missing state folder again, or its Time Machine exclusion, and leaves the settings, the
    models and the jobs alone; where nothing is set up yet, the one that asks."""
    return "hayfind setup --no-deploy" if has_profile(env) else "hayfind setup"


def missing_text(home, env=None):
    """What a command says when the state folder `home` isn't there."""
    return MISSING % home if has_profile(env) else NOT_SET_UP


def require(home):
    """Raises Missing unless the state folder `home` is a folder."""
    if not os.path.isdir(str(home)):
        raise Missing(missing_text(home))


def _below(path, home):
    """The parts of `path` below the state folder `home` (empty for the state folder itself), compared as written;
    None when `path` doesn't start with `home` or climbs out of it with `..`."""
    p, h = Path(path).parts, Path(home).parts
    if p[:len(h)] != h or ".." in p[len(h):]:
        return None
    return p[len(h):]


def make(path, home, exclusive=False):
    """`path` as a folder: inside the state folder `home`, each missing folder from `home` down to it made 0700 and
    set to 0700 outright, and each one found there that lets other accounts in set to 0700, a link left as it is;
    never `home` itself (Missing without it). Outside `home`, made with its parents (mkdir 0700). With `exclusive`,
    `path` itself must not be there yet (FileExistsError when anything is, a folder or a link included, the state
    folder too). Returns `path` as a Path. Raises Missing, or OSError (FileExistsError when something there isn't a
    folder), or ValueError for a path that climbs out of the state folder with `..` after it, before anything is
    made."""
    path = Path(path)
    h = Path(home).parts
    if path.parts[:len(h)] == h and ".." in path.parts[len(h):]:
        raise ValueError("%s climbs out of the state folder %s with .." % (path, home))
    parts = _below(path, home)
    if parts is None:
        path.mkdir(mode=0o700, parents=True, exist_ok=not exclusive)
        return path
    require(home)
    if exclusive and not parts:
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(home))
    cur = str(Path(home))
    for i, part in enumerate(parts):
        cur = os.path.join(cur, part)
        try:
            os.mkdir(cur, 0o700)
        except FileExistsError:
            if exclusive and i == len(parts) - 1:
                raise
            st = os.lstat(cur)
            if stat.S_ISDIR(st.st_mode) and stat.S_IMODE(st.st_mode) & 0o077:
                os.chmod(cur, 0o700)
            continue
        os.chmod(cur, 0o700)
    if not os.path.isdir(cur):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), cur)
    return path


# ------------------------------------------------------------------ reading the index without writing

WAL_HEADER = 32               # bytes: a -wal no longer than its header holds no row


class Unopened(object):
    """An index that can't be opened, handed to doctor's checks in its place: every query raises, as an unreadable
    index's would, so collect's rule says "unknown" for it only where the rule reads the index."""

    def execute(self, *args):
        raise sqlite3.OperationalError("the index can't be opened")

    def close(self):
        pass


def read_index(path):
    """(a connection that reads the index at `path`, whether rows still in its write-ahead log may be missing from
    what it reads), or (None, False) when there is no index. It writes none of the index's files and takes no lock
    the index job waits on. Rows a writer has committed but not yet checkpointed are in the -wal, and a reader sees
    them through the -shm the writer keeps: so when the -wal and the -shm are both there it opens the index
    read-only with the -shm read-only too (mode=ro&readonly_shm=1), which reads them as any reader does, holding a
    reader's shared lock for its query alone (a writer goes on writing; a checkpoint at that instant waits that
    query out) and writing nothing. Any other way would write: a plain or mode=ro open writes the -shm (and makes
    one that is missing), and readonly_shm without a -wal makes one. Otherwise it opens the index immutable, which
    reads the main file alone: that is the whole index when no -wal holds a row, and with a -wal that holds rows but
    no -shm beside it (a writer stopped and its -shm lost), or one the read-only open couldn't read, the second
    answer is True. An index that can't be opened at all is Unopened. One window is left: should a writer's last
    close take the -wal and the -shm away between the check and the open, the venv's SQLite (not Apple's) makes an
    empty -wal as its open fails, which every reader and writer takes for no log."""
    if not os.path.isfile(path):
        return None, False
    uri = Path(os.path.abspath(path)).as_uri()
    try:
        wal = os.stat(path + "-wal").st_size
    except OSError:
        wal = None
    if wal is not None and os.path.exists(path + "-shm"):
        db = None
        try:
            db = sqlite3.connect(uri + "?mode=ro&readonly_shm=1", uri=True, timeout=2)
            db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            return db, False
        except sqlite3.Error:
            if db is not None:
                db.close()
    try:
        db = sqlite3.connect(uri + "?immutable=1", uri=True)
    except sqlite3.Error:                               # e.g. a mode-000 index raises here
        return Unopened(), False
    return db, bool(wal and wal > WAL_HEADER)
