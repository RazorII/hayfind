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

stdlib only; runs on /usr/bin/python3 3.9 and the venv. notify imports it with no profile read, so it takes the state
folder as an argument and imports nothing of hayfind's.
"""
from __future__ import annotations

import errno
import os
import stat
from pathlib import Path

MISSING = "%s doesn't exist: `hayfind setup` creates it, with its Time Machine exclusion"


class Missing(FileNotFoundError):
    """The state folder isn't there: only `hayfind setup` makes it."""


def missing_text(home):
    """What a command says when the state folder `home` isn't there."""
    return MISSING % home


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
