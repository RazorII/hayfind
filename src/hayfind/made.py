"""made.py: what one guided setup (guided.py) made on this Mac, and taking out exactly that when the person says no.

hayfind removes only what it can prove this run made; what it can't prove stays, and undo() names it. The proof for:

- **a model file**: the download noted it (setup.HUB_CODE's Notes) as it made it, and the path still holds that very file:
  same device, inode and time of birth, born after this run began, on the device the cache was on then. A file that a
  link of another revision, or of a model hayfind didn't note, leads to stays, and so does one in the cache's shared
  store that its list says another model uses. When the cache or the model's folder couldn't be looked at when this run
  began (a drive that's away, a link that leads nowhere, an error), nothing in it is ever removed.
- **a Python of uv's**: the uv that this run started said it downloaded that one, and it wasn't there before.
- **the packages' folder** (`venv` in the state folder): nothing was there when uv was asked for it, or this run had
  moved the earlier one aside itself; and it's the folder that was noted when uv had made it.
- **the state folder**, its folders, the log folder and the folders above: they weren't there before, and they're empty.
- **the GPU lock file**: it wasn't there before, it's empty, and nobody holds it.
- **this run's work folder** in the state folder's staging: it made it under its own number while it held the lock every
  guided setup takes (the staging folder itself, locked with flock).

What a run notes lies in its work folder, so the next setup can take out what one that was killed had made (sweep).

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
import stat
import time

from hayfind import config
from hayfind import setup as S

OLD_VENV = "venv-before"                      # in the state folder: the packages that were there, while this run goes on
BEGAN, NOTES, WRITING = "began.json", "notes.jsonl", "writing"         # in the work folder
MARKER = ".huggingface-shared-blobs"          # huggingface_hub's, in the store its models share
_PART = re.compile(r"(.+)\.[0-9a-f]{8}\.incomplete\Z")


def who(path):
    """[device, inode, time of birth] of what is at `path` itself, None when nothing is or it can't be looked at."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return [st.st_dev, st.st_ino, st.st_birthtime]


def names(folder):
    try:
        return os.listdir(folder)
    except OSError:
        return []


def below(top):
    """Every path below `top`, and `top` itself, without following a link in it. Empty when nothing is there."""
    out = {top} if os.path.lexists(top) else set()
    for here, dirs, files in os.walk(top):
        out.update(os.path.join(here, n) for n in dirs + files)
    return out


def sizes(paths):
    """{(device, inode): bytes} of the files among `paths`, so that one with two names counts once."""
    out = {}
    for p in paths:
        with contextlib.suppress(OSError):
            st = os.lstat(p)
            if not stat.S_ISDIR(st.st_mode):
                out[(st.st_dev, st.st_ino)] = st.st_size
    return out


def device(path):
    """The device `path` is on, or would be on once somebody makes it; None when that can't be told: a link on the way
    leads nowhere, its drive isn't connected, or it can't be looked at."""
    p = path
    while True:
        try:
            there = os.stat(p)
            if p == path and stat.S_ISDIR(there.st_mode):
                os.listdir(p)
            return there.st_dev
        except FileNotFoundError:
            up = os.path.dirname(p)
            if os.path.lexists(p) or up in ("/Volumes", p):
                return None
            p = up
        except OSError:
            return None


def _write_json(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


@contextlib.contextmanager
def _nobody_holds(path):
    """True while nobody else has `path` locked, which this then has; True as well when nothing is there."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        yield True
        return
    except OSError:
        yield False
        return
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)


class Made(object):
    """What was there before this run, and what it made since. Everything the proofs need is in `d`, as JSON holds it."""

    def __init__(self, state, env, d=None, work=None):
        self.state, self.env, self.work = state, env, work
        self.venv, self.aside = os.path.join(state, "venv"), os.path.join(state, OLD_VENV)
        self.left = []                                           # what a setup before this one made and couldn't take out
        if d is not None:
            self.d = d
            return
        parents, p = [], os.path.dirname(state)
        while p and not os.path.lexists(p):
            parents.append(p)
            p = os.path.dirname(p)
        self.d = {"at": time.time(), "state": None, "parents": parents, "logs": not os.path.lexists(config.log_dir(env)),
                  "dirs": [x for x in S.STATE_DIRS if not os.path.lexists(os.path.join(state, x))],
                  "venv": None, "lock": False, "cache": None, "tops": {}, "shared": False, "uv": None, "pythons": None}

    @property
    def lock_file(self):
        return os.path.join(self.state, "run", "gpu.lock")

    @property
    def notes(self):
        return os.path.join(self.work, NOTES)

    def made_state(self):
        """The state folder, made by this run just now."""
        self.d["state"] = who(self.state)

    def go_on_from(self, killed):
        """A setup that was killed had begun to make the folders: what it had made counts as this run's."""
        for m in killed:
            self.d["state"] = self.d["state"] or m.d["state"]
            self.d["logs"] = self.d["logs"] or m.d["logs"]
            for k in ("parents", "dirs"):
                self.d[k] += [x for x in m.d[k] if x not in self.d[k]]
            self.left += m.left

    def look(self, repos=(), uv=None):
        """Note what is there now, once what a killed setup left is out of the way, and make this run's work folder."""
        d = self.d
        d["venv"] = who(self.venv)
        d["lock"] = not os.path.lexists(self.lock_file)
        d["cache"] = cache = S.hub_cache(self.env)
        if repos and device(cache) is not None:
            tops = [os.path.join(cache, "models--" + r.replace("/", "--")) for r in repos]
            d["tops"] = {t: device(t) for t in tops}
            d["shared"] = not os.path.lexists(os.path.join(cache, "blobs"))
        elif repos:
            d["tops"] = {os.path.join(cache, "models--" + r.replace("/", "--")): None for r in repos}
        d["uv"] = self._uv_folder(uv)
        if d["uv"] and device(d["uv"]) is not None:
            d["pythons"] = self._pythons()
        work = os.path.join(self.state, "staging", "setup-%d" % os.getpid())
        os.mkdir(work, 0o700)
        self.work = work
        _write_json(os.path.join(work, BEGAN), d)

    def _uv_folder(self, uv):
        if uv is None or S.is_fake(self.env) and not self.env.get("_HAYFIND_UV_PYTHONS"):
            return None
        if S.is_fake(self.env):
            return self.env["_HAYFIND_UV_PYTHONS"]
        rc, out, _err = S._run([uv, "python", "dir"], timeout=60)
        out = out.strip()
        return out if rc == 0 and os.path.isabs(out) else None

    def _pythons(self):
        """{name: where it leads, None for a folder} of the Pythons uv has."""
        out = {}
        for n in names(self.d["uv"]):
            p = os.path.join(self.d["uv"], n)
            out[n] = os.readlink(p) if os.path.islink(p) else None
        return out

    def move_aside(self):
        """The packages that were there, out of the way: installed into, they couldn't be given back."""
        if self.d["venv"] is not None:
            if os.path.lexists(self.aside):
                raise S.SetupError("%s is in the way: it holds Python packages that an earlier setup put aside. Move it "
                                   "somewhere else, then run setup again" % self.aside, S.EXIT_REFUSED)
            os.rename(self.venv, self.aside)

    # -------------------------------------------------------------- the proofs

    def _noted(self):
        """[(what, path, who)] the programs this run started noted."""
        out = []
        with contextlib.suppress(OSError, TypeError):
            with open(self.notes, encoding="utf-8", errors="replace") as f:
                for line in f:
                    with contextlib.suppress(ValueError, KeyError, TypeError):
                        x = json.loads(line)
                        out.append((str(x["what"]), str(x["path"]), x["id"]))
        return out

    def _born(self, path, noted=None):
        """Was what is at `path` born since this run began? With `noted`, it must be that very thing as well."""
        now = who(path)
        return now is not None and now[2] >= self.d["at"] and (noted is None or now == list(noted))

    def _own_venv(self):
        """Is the folder of packages that is there now the one this run's uv made?"""
        noted = [x for what, p, x in self._noted() if what == "venv" and p == self.venv]
        return bool(noted) and self._born(self.venv, noted[-1]) and (
            self.d["venv"] is None or who(self.aside) == self.d["venv"])

    def _own_pythons(self):
        """The names of the Pythons this run's uv downloaded."""
        before = self.d["pythons"]
        if before is None:
            return []
        said = ""
        with contextlib.suppress(OSError, TypeError):
            with open(os.path.join(self.work, S.UV_WORDS), encoding="utf-8", errors="replace") as f:
                said = f.read()
        got = re.findall(r"(?m)^\s*Downloaded (cpython-%s-[\w.+-]+)(?=\s|$)" % re.escape(S.VENV_PYTHON_VERSION), said)
        return [n for n in dict.fromkeys(got) if n not in before and self._born(os.path.join(self.d["uv"], n))
                and not os.path.islink(os.path.join(self.d["uv"], n))]

    def _new_pythons(self):
        """The names of the packages' Python that weren't there before, whoever added them."""
        if not self.d["uv"]:
            return []
        return [n for n in names(self.d["uv"]) if n.startswith("cpython-%s-" % S.VENV_PYTHON_VERSION)
                and n not in (self.d["pythons"] or {}) and not os.path.islink(os.path.join(self.d["uv"], n))]

    def _top_of(self, path):
        return next((t for t in self.d["tops"] if S._within(path, t)), None)

    def _own_files(self):
        """{path: what} of what the download noted in the cache and is still that very thing. Nothing of a model whose
        folder couldn't be looked at when this run began."""
        out, cache = {}, self.d["cache"]
        if not cache:
            return out
        seen = [t for t, dev in self.d["tops"].items() if dev is not None]
        store, real = os.path.join(cache, "blobs"), os.path.realpath(os.path.join(cache, "blobs"))
        for what, p, noted in self._noted():
            if what == "store" and seen and S._within(p, real) and p != real:
                p, dev = os.path.join(store, os.path.relpath(p, real)), device(cache)
            elif what == "tag" and seen and p == os.path.join(cache, "CACHEDIR.TAG"):
                dev = device(cache)
            elif what in ("blob", "link", "tree", "part") and self._top_of(p) in seen and p == os.path.normpath(p):
                dev = self.d["tops"][self._top_of(p)]
            else:
                continue
            if noted is None and not (what == "part" and _PART.match(p)):
                continue                                         # only an unfinished file is known by its name alone
            now = who(p)
            if now is not None and now[0] == dev and self._born(p, noted):
                out[p] = what
        return out

    def fetched(self):
        """The bytes of the model files this run has downloaded so far."""
        return sum(sizes(p for p, what in self._own_files().items() if what in ("blob", "part", "store")).values())

    # -------------------------------------------------------------- taking it out

    def undo(self, somebody=False, home=True):
        """Take out what this run made. `somebody`: another program has written a profile since, so the state folder is
        in use and stays; so do the packages (unless the ones from before come back) and models those settings use.
        `home` False: the state folder and its folders stay for the setup that is running now. Gives (the bytes that
        went, the paths of what stays although it came since this run began)."""
        used = self._used() if somebody else set()
        files = self._own_files()
        pythons = [os.path.join(self.d["uv"], n) for n in self._own_pythons()]
        own_venv = self._own_venv()
        there = sizes(set(files).union(below(self.work) if self.work else (), below(self.venv) if own_venv else (),
                                       *[below(p) for p in pythons]))
        self._undo_venv(own_venv, used)
        self._undo_files({p: w for p, w in files.items() if used is not None and self._top_of(p) not in used}, used)
        keeps_venv = own_venv and self.d["venv"] is None and os.path.lexists(self.venv)
        if not keeps_venv:
            self._undo_pythons(pythons)
        left = self._left()
        if self.work:
            shutil.rmtree(self.work, ignore_errors=True)
        if self.d["lock"] and not somebody:
            self._empty_file(self.lock_file)
        if home and not somebody:
            left += self._undo_home()
        if self.d["logs"]:
            self._rmdir(config.log_dir(self.env))
        gone = 0
        after = sizes(set(files).union(below(self.work) if self.work else (), below(self.venv), below(self.aside),
                                       *[below(p) for p in pythons]))
        for k, n in there.items():
            gone += 0 if k in after else n
        return gone, [p for p in dict.fromkeys(self.left + left) if os.path.lexists(p)]

    def _used(self):
        """The folders of the models the settings use that are there now; None when that can't be told, so any may be."""
        plan, why = S.models_plan(self.env)
        if why:
            return None
        return {os.path.join(self.d["cache"] or "", "models--" + m["repo"].replace("/", "--")) for m in plan}

    def _undo_venv(self, own, used):
        before = self.d["venv"]
        moved = before is not None and who(self.aside) == before
        if own and (moved or before is None and used == set()):
            # Out of the way in one step and gone with the work folder, so the ones from before are back at once.
            with contextlib.suppress(OSError):
                os.rename(self.venv, os.path.join(self.work, "venv"))
        if moved and not os.path.lexists(self.venv):
            with contextlib.suppress(OSError):
                os.rename(self.aside, self.venv)

    def _undo_files(self, files, used):
        """The noted files, each unless something that stays leads to it."""
        cache, gone = self.d["cache"], set()

        def drop(p):
            with contextlib.suppress(OSError):
                os.unlink(p)
                gone.add(p)
        for p, what in files.items():
            if what in ("link", "tree"):
                drop(p)
        needed, unread = set(), []

        def failed(e):
            if not isinstance(e, FileNotFoundError):
                unread.append(e)

        def place(p):
            return os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p))
        for top in {self._top_of(p) for p in files} - {None}:
            for here, dirs, links in os.walk(os.path.join(top, "snapshots"), onerror=failed):
                for n in dirs + links:
                    p = os.path.join(here, n)
                    if os.path.islink(p):
                        needed.add(place(os.path.join(here, os.readlink(p))))
        for p, what in files.items():
            if what == "part" or what == "blob" and not unread and place(p) not in needed:
                part = _PART.match(os.path.basename(p))
                lock = os.path.join(cache, ".locks", os.path.basename(self._top_of(p)),
                                    (part.group(1) if part else os.path.basename(p)) + ".lock")
                with _nobody_holds(lock) as free:
                    if free:
                        drop(p)
                        if self._born(lock) and os.path.getsize(lock) == 0:
                            drop(lock)
        for p, what in files.items():
            if what == "store":
                with _nobody_holds(p + ".lock") as free:
                    if free and self._nobody_uses(p):
                        for x in (p, p + ".refs", p + ".lock"):
                            if self._born(x):
                                drop(x)
        for p in list(gone):
            up = os.path.dirname(p)
            while S._within(up, cache) and up != cache and self._rmdir(up):
                up = os.path.dirname(up)
        for top in {t for t, dev in self.d["tops"].items() if dev is not None and used is not None and t not in used}:
            for t in (top, os.path.join(cache, ".locks", os.path.basename(top))):
                for d in sorted((x for x in below(t) if os.path.isdir(x) and not os.path.islink(x)), key=len, reverse=True):
                    self._rmdir(d)
            self._rmdir(os.path.join(cache, ".locks"))
        store = os.path.join(cache or "", "blobs")
        if self.d["shared"] and self._born(store) and names(store) == [MARKER] and self._born(os.path.join(store, MARKER)):
            drop(os.path.join(store, MARKER))
            self._rmdir(store)
        tag = next((p for p, what in files.items() if what == "tag"), None)
        if tag and names(cache) == [os.path.basename(tag)]:
            drop(tag)

    def _nobody_uses(self, blob):
        """Does no model use this file of the shared store any more? Its list says who does, one path of the cache a
        line; without a list that can be read somebody may."""
        try:
            with open(blob + ".refs", encoding="utf-8") as f:
                lines = [x for x in f.read().splitlines() if x]
        except (OSError, ValueError):
            return False
        return bool(lines) and all(re.match(r"[a-z]+--[^/]+/blobs/[^/]+\Z", x) and
                                   not os.path.lexists(os.path.join(self.d["cache"], x)) for x in lines)

    def _undo_pythons(self, pythons):
        gone = set()
        for p in pythons:
            shutil.rmtree(p, ignore_errors=True)
            if not os.path.lexists(p):
                gone.add(os.path.basename(p))
        for n, to in (self._pythons() if gone else {}).items():  # uv's short names lead to the newest Python
            if to is None or os.path.basename(to.rstrip("/")) not in gone:
                continue
            p, was = os.path.join(self.d["uv"], n), self.d["pythons"].get(n)
            with contextlib.suppress(OSError):
                os.unlink(p)
                if was is not None:
                    os.symlink(was, p)

    def _undo_home(self):
        made = self.d["state"] is not None and who(self.state) == self.d["state"]
        for x in sorted(self.d["dirs"], key=len, reverse=True):
            with contextlib.suppress(OSError):
                os.rmdir(os.path.join(self.state, x))
        if not made:
            return []
        try:
            os.rmdir(self.state)
        except OSError:
            return [self.state]
        for p in self.d["parents"]:
            with contextlib.suppress(OSError):
                os.rmdir(p)
        return []

    def _rmdir(self, folder):
        """Remove a folder born since this run began, when nothing is in it. True when it went."""
        try:
            if self._born(folder) and not os.path.islink(folder):
                os.rmdir(folder)
                return True
        except OSError:
            pass
        return False

    def _empty_file(self, path):
        with _nobody_holds(path) as free, contextlib.suppress(OSError):
            if free and self._born(path) and os.path.getsize(path) == 0 and not os.path.islink(path):
                os.unlink(path)

    def _left(self):
        """What came since this run began and is still there."""
        out = [self.aside] if self.d["venv"] is not None and who(self.aside) == self.d["venv"] else []
        if self.work and os.path.lexists(self.venv) and who(self.venv) != self.d["venv"]:
            out.append(self.venv)
        out += [os.path.join(self.d["uv"], n) for n in self._new_pythons()]
        began = os.path.lexists(self.notes) if self.work else False
        for top, dev in self.d["tops"].items():
            if began and any(self._born(p) for p in below(top) if os.path.islink(p) or not os.path.isdir(p)):
                out.append(top)
        return out + [p for p, what in self._own_files().items() if what == "store"]

    # -------------------------------------------------------------- the settings are written

    def writing(self):
        """The settings come next. From here on a setup after a killed one keeps what this run fetched."""
        _write_json(os.path.join(self.work, WRITING), {})

    def not_written(self):
        os.unlink(os.path.join(self.work, WRITING))

    def done(self):
        """The settings are written, so what this run made stays; its work folder goes, and so do the packages from
        before, whose place the new ones took."""
        if self.d["venv"] is not None and who(self.aside) == self.d["venv"] and os.path.lexists(self.venv):
            shutil.rmtree(self.aside, ignore_errors=True)
        shutil.rmtree(self.work, ignore_errors=True)


def hold(state):
    """The lock every guided setup has from its first download to its end, as a file to close; None when another has it."""
    fd = os.open(os.path.join(state, "staging"), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        os.close(fd)
        return None


def sweep(state, env, path):
    """Take out what setups that were killed had made, for the one that holds the lock: whoever made a work folder that is
    still there has lost it, so it's gone, whatever its number is now. With settings at `path` that such a setup was
    writing, what it made is in use and stays. Gives the killed setups (Made)."""
    out, staging = [], os.path.join(state, "staging")
    for n in sorted(names(staging)):
        work = os.path.join(staging, n)
        if not re.match(r"setup-[0-9]{1,9}\Z", n) or os.path.islink(work):
            continue
        try:
            with open(os.path.join(work, BEGAN), encoding="utf-8") as f:
                d = json.load(f)
            m = Made(state, env, dict(Made(state, env).d, **d), work)
        except (OSError, ValueError, TypeError):
            shutil.rmtree(work, ignore_errors=True)              # killed before it had begun: only its own notes
            continue
        settings = os.path.lexists(path)
        if settings and os.path.lexists(os.path.join(work, WRITING)):
            m.done()
            continue
        m.left = m.undo(settings, home=False)[1]
        out.append(m)
    venv, aside = os.path.join(state, "venv"), os.path.join(state, OLD_VENV)
    if not os.path.lexists(venv) and os.path.isdir(aside):       # whoever put it aside left no note any more
        with contextlib.suppress(OSError):
            os.rename(aside, venv)
    return out


def sweep_quietly(state, env, path):
    """sweep(), when no guided setup is at it. For the setups that ask nothing."""
    fd = hold(state)
    if fd is not None:
        try:
            sweep(state, env, path)
        finally:
            os.close(fd)
