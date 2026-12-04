"""_kept_listing_checks.py: the kept folder listing (a folder's listing kept across lookups while the folder is
unchanged, only on the home folder's volume, and never one changed in the last few seconds) tried where a folder's
times are coarse or behind, on volumes other than the home folder's, while a folder is swapped, and under many
threads at once; test_s_kept_listing (/usr/bin/python3) and test_v_kept_listing (the venv) both run them, each on its
own interpreter.

What they hold the code to, each time on a user's folder 'Webkit' (read) renamed to a browser store's 'WebKit'
(refused) right after a read kept the listing:
  * on an exFAT volume (a disk image the test makes in its temp folder, attaches with -nobrowse at a folder of its
    own and detaches after; skipped where hdiutil can't make or attach it), which stamps a folder's times in steps of
    10 ms: a read right after the folder changed lists it again, and so does a read after the folder settled and
    then changed; the store is refused at once;
  * with a folder's times in whole seconds (a stand-in for os.stat that cuts them to the second, as an older Mac disk
    or a share stores them): the same;
  * with a folder's times exact and 5 seconds behind the Mac's clock (a stand-in for os.stat, as a share whose
    clock runs behind gives them), so a folder changed just now counts as settled: the store is refused at once,
    even when the folder changed in the same second before the read;
  * under many threads at once, more folders than are kept so the kept listings are let go while others read: every
    read answers as one thread alone does, and once a rename lands, the next read sees it;
  * with many threads reading one folder while it is renamed, on a volume slow to list it (a stand-in for os.scandir
    that hands over the names a moment after it read them), each rename landing while a thread holds a listing from
    before it: every read made once a rename has landed sees it;
  * on a share (a stand-in for os.stat that gives the folder another device than the home folder's) whose clock
    runs 5 seconds behind and which stores times in whole seconds or in 10 ms steps: a folder that changes, is read
    and changes again within one step of its times is listed again, and the store is refused at once and later;
  * on an exFAT volume, where a program puts the folder's old time back after the rename and the folder has its old
    device, inode, mtime and ctime again: the store is refused;
  * on a FAT32 volume (an image as for exFAT), where the folder is deleted and made again holding the store, with its
    old times put back, and has its old identity again: the store is refused;
  * a folder whose parent is swapped with another folder's parent right after the folder's first stat, and swapped
    back after the read: the store is refused once it is back;
  * the folder, its parent, its parent's parent, or its parent by a link to another folder, swapped right after the
    folder's first stat and swapped back right after the folder is opened, or right after its listing (a stand-in
    for os.stat, os.open and os.scandir that does each), so the path reaches the folder again, a parent's swap
    leaving its identity as it was: the store is refused at once and later (skipped where no listing is kept, as
    below);
  * the folder or its parent swapped with another folder, or replaced by a link to one, right after any one call the
    kept listing makes to os.stat, os.open or os.scandir, and swapped back right after any later one or once it
    returns: the folder's next listing is its own names, and no descriptor is left open (skipped as above);
  * a folder opened to be listed, when an error nothing there expects stops the listing right after the open (where
    the home folder's volume is told again, from the open descriptor's stat, or where the open descriptor is
    wrapped): the folder was opened, and the descriptor is closed again (the first skipped as above);
  * reads under one folder on the home folder's volume list it once for each way it is spelled (skipped where the
    account's home folder isn't on the Mac's data volume, since no listing is kept there), and on an exFAT volume
    every read lists it, also when HOME names that volume; and when the account's home folder is on a volume other
    than the Mac's data volume (a share, by a stand-in for os.stat, as for a home folder on a network share; and an
    exFAT volume), every read lists a folder on the home folder's volume, and one on the data volume too.
The stand-ins for os.stat and os.scandir take the folder a descriptor is open on by the path it names (os.fspath),
since the kept listing stats and lists a folder through one.
Every document and path here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import errno
import math
import os
import plistlib
import pwd
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock

import _folder_lookup_checks as K            # noqa: E402  (sets up the test home before hayfind is imported)

from hayfind import common as C              # noqa: E402
from hayfind import guard as G               # noqa: E402

HDIUTIL = "/usr/bin/hdiutil"
STORE = "browser storage (WebKit)"
SHARE_DEV = 0x2A000005                       # an invented device number: a share, not the home folder's volume


def named(p):
    """The path os.stat or os.scandir is given as `p`, or the path a folder's open descriptor names for itself
    (os.fspath); None for a bare descriptor."""
    if isinstance(p, (str, bytes, os.PathLike)):
        return os.fsdecode(p)
    return None


class _Account(object):
    """A password-database entry whose home folder is `pw_dir`."""

    def __init__(self, pw_dir):
        self.pw_dir = pw_dir


class _Stat(object):
    """A real stat result with its times replaced, and its device too when `dev` is given."""

    def __init__(self, real, mtime_ns, ctime_ns, dev=None):
        self._real, self.st_mtime_ns, self.st_ctime_ns = real, mtime_ns, ctime_ns
        self.st_mtime, self.st_ctime = mtime_ns / 1e9, ctime_ns / 1e9
        if dev is not None:
            self.st_dev = dev

    def __getattr__(self, name):
        return getattr(self._real, name)


def share_stat(folder, behind, step_ns, origin):
    """os.stat as it reads `folder` on a share (SHARE_DEV) whose clock runs `behind` seconds behind this one and which
    stores times in steps of `step_ns` nanoseconds counted from origin[0] (ns); any other path as it is."""
    real_stat = os.stat
    folder = os.path.realpath(folder)

    def fake(p, *a, **kw):
        st = real_stat(p, *a, **kw)
        if named(p) is None or os.path.realpath(named(p)) != folder:
            return st
        o = origin[0]
        cut = [o + (t - o) // step_ns * step_ns - behind * 10 ** 9 for t in (st.st_mtime_ns, st.st_ctime_ns)]
        return _Stat(st, cut[0], cut[1], SHARE_DEV)
    return mock.patch.object(os, "stat", fake)


def stand_in_stat(folder, behind, whole):
    """os.stat as it reads `folder` on a volume `behind` seconds behind this clock, storing whole seconds (`whole`)
    or the times as they are; any other path as it is."""
    real_stat = os.stat
    folder = os.path.realpath(folder)

    def fake(p, *a, **kw):
        st = real_stat(p, *a, **kw)
        if named(p) is None or os.path.realpath(named(p)) != folder:
            return st
        if whole:
            cut = [(math.floor(t / 1e9) - behind) * 10 ** 9 for t in (st.st_mtime_ns, st.st_ctime_ns)]
        else:
            cut = [t - behind * 10 ** 9 for t in (st.st_mtime_ns, st.st_ctime_ns)]
        return _Stat(st, cut[0], cut[1])
    return mock.patch.object(os, "stat", fake)


class _Listed(object):
    """What os.scandir gives for a folder on a slow volume: the entries it read, handed over later."""

    def __init__(self, entries):
        self._entries = entries

    def __enter__(self):
        return iter(self._entries)

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self._entries)

    def close(self):
        pass


def slow_scandir(folder, delay, listed):
    """os.scandir as it lists `folder` on a volume that hands over the names `delay` seconds after it read them,
    setting the event `listed` once it has read them; any other folder as it is."""
    real_scandir = os.scandir
    folder = os.path.realpath(folder)

    def fake(p=".", *a, **kw):
        if named(p) is None or os.path.realpath(named(p)) != folder:
            return real_scandir(p, *a, **kw)
        with real_scandir(p, *a, **kw) as it:
            entries = list(it)
        listed.set()
        time.sleep(delay)
        return _Listed(entries)
    return mock.patch.object(os, "scandir", fake)


class swapped_between_steps(object):
    """In a `with`: right after _kept_listing's first stat of `folder`, `there()` runs once (the swap lands, so the
    path reaches another folder); with `back_after` 'open', `back()` runs once right after _kept_listing opens what
    the path then reaches, before anything else, and with 'listing', right after the listing of what the path then
    reaches has been read (the swap is undone, so the path reaches `folder` again); with None, never. `fired` holds
    'there' and 'back' as each runs."""

    def __init__(self, folder, there, back, back_after):
        self.folder, self.there, self.back, self.after = os.path.normpath(folder), there, back, back_after
        self.fired = []
        self._stat, self._open, self._scandir = os.stat, os.open, os.scandir
        self._patches = [mock.patch.object(os, "stat", self.stat), mock.patch.object(os, "open", self.open),
                         mock.patch.object(os, "scandir", self.scandir)]

    def stat(self, p, *a, **kw):
        st = self._stat(p, *a, **kw)
        if (not self.fired and isinstance(p, str) and os.path.normpath(p) == self.folder
                and sys._getframe(1).f_code.co_name == "_kept_listing"):
            self.fired.append("there")
            self.there()
        return st

    def open(self, p, *a, **kw):
        fd = self._open(p, *a, **kw)
        if (self.after == "open" and self.fired == ["there"] and isinstance(p, str)
                and os.path.normpath(p) == self.folder and sys._getframe(1).f_code.co_name == "_kept_listing"):
            self.fired.append("back")
            self.back()
        return fd

    def scandir(self, p=".", *a, **kw):
        q = named(p)
        if self.after == "listing" and self.fired == ["there"] and q is not None and os.path.normpath(q) == self.folder:
            with self._scandir(p, *a, **kw) as it:
                entries = list(it)
            self.fired.append("back")
            self.back()
            return _Listed(entries)
        return self._scandir(p, *a, **kw)

    def __enter__(self):
        for x in self._patches:
            x.start()
        return self

    def __exit__(self, *exc):
        for x in reversed(self._patches):
            x.stop()
        return False


class _EveryStep(object):
    """In a `with`: stand-ins for os.stat, os.open and os.scandir that count every call made to them, running `there()`
    right after call `i` (counted from 0) and `back()` right after call `j`, once `there()` has run (j None: never).
    `calls` names each call in turn; `fired` holds 'there' and 'back' as each runs. os.scandir reads the names before
    its call is counted and hands them over after."""

    def __init__(self, there, back, i, j):
        self.there, self.back, self.i, self.j = there, back, i, j
        self.calls, self.fired = [], []
        self._stat, self._open, self._scandir = os.stat, os.open, os.scandir
        self._patches = [mock.patch.object(os, "stat", self.stat), mock.patch.object(os, "open", self.open),
                         mock.patch.object(os, "scandir", self.scandir)]

    def step(self, what):
        n = len(self.calls)
        self.calls.append(what)
        if n == self.i:
            self.fired.append("there")
            self.there()
        if n == self.j and self.fired == ["there"]:
            self.fired.append("back")
            self.back()

    def stat(self, p, *a, **kw):
        st = self._stat(p, *a, **kw)
        self.step("stat")
        return st

    def open(self, p, *a, **kw):
        fd = self._open(p, *a, **kw)
        self.step("open")
        return fd

    def scandir(self, p=".", *a, **kw):
        with self._scandir(p, *a, **kw) as it:
            entries = list(it)
        self.step("scandir")
        return _Listed(entries)

    def __enter__(self):
        for x in self._patches:
            x.start()
        return self

    def __exit__(self, *exc):
        for x in reversed(self._patches):
            x.stop()
        return False


def told_once_then(dev, error):
    """A stand-in for _home_volume that gives `dev` the first time it is called and raises `error` after."""
    told = []

    def stand_in():
        told.append(dev)
        if len(told) > 1:
            raise error()
        return dev
    return stand_in


def swap(a, b):
    """Swaps the folders `a` and `b` by name."""
    os.rename(a, a + ".x")
    os.rename(b, a)
    os.rename(a + ".x", b)


def detach_at(mnt):
    """Detaches the disk image mounted at the folder `mnt`, if one is mounted there."""
    if os.path.ismount(mnt):
        subprocess.run([HDIUTIL, "detach", mnt, "-force"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=120)


def wait_settled(folder):
    """Sleeps until `folder` last changed more than G._SETTLED seconds ago, by its own times."""
    st = os.stat(folder)
    left = G._SETTLED + 0.3 - (time.time() - max(st.st_mtime, st.st_ctime))
    if left > 0:
        time.sleep(left)


def at_a_second_s_start():
    """Sleeps until the clock's fraction of a second is under 0.2, so what follows at once shares a whole second."""
    f = time.time() % 1
    if f > 0.2:
        time.sleep(1.02 - f)


class KeptListingChecks(object):
    def folder(self, base):
        d = os.path.join(base, "user")
        K.write(d, "Webkit/a.md")
        return d

    def renamed_store_is_refused(self, d, settle):
        """Reads d/webkit/a.md (the user's 'Webkit': read), optionally once d has settled, renames 'Webkit' to
        'WebKit' at once, and reads again: refused."""
        path = os.path.join(d, "webkit", "a.md")
        if settle:
            wait_settled(d)
        self.assertEqual(G.safe_read_bytes(path), K.TEXT.encode())
        os.rename(os.path.join(d, "Webkit"), os.path.join(d, "WebKit"))
        with self.assertRaises(G.Refused) as cm:
            G.safe_read_bytes(path)
        self.assertEqual(cm.exception.reason, STORE)
        os.rename(os.path.join(d, "WebKit"), os.path.join(d, "Webkit"))
        self.assertEqual(G.safe_read_bytes(path), K.TEXT.encode())

    def exfat(self):
        """An exFAT volume's mount folder, from a 64 MB image made, attached and detached by this test."""
        return self.image("ExFAT", "exfat", "exFAT", "an")

    def image(self, fs, kind, name, a):
        """The mount folder of a volume of file system `fs` (hdiutil's name; `kind` as mount shows it, `name` and its
        article `a` as a skip says it), from a 64 MB image made, attached and detached by this test."""
        work = K.mkdtemp("hf-kl-%s-" % kind)
        self.addCleanup(shutil.rmtree, work, True)
        img, mnt = os.path.join(work, "kl.dmg"), os.path.join(work, "mnt")
        os.mkdir(mnt)
        try:
            made = subprocess.run([HDIUTIL, "create", "-size", "64m", "-fs", fs, "-volname", "HFKL", img],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.skipTest("hdiutil can't make %s %s image here: %s" % (a, name, e))
        if made.returncode != 0 or not os.path.isfile(img):
            self.skipTest("hdiutil can't make %s %s image here (exit %d)" % (a, name, made.returncode))
        try:
            out = subprocess.run([HDIUTIL, "attach", "-nobrowse", "-noverify", "-noautoopen", "-mountpoint", mnt,
                                  "-plist", img], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.skipTest("hdiutil can't attach the image here: %s" % e)
        if out.returncode != 0:
            self.skipTest("hdiutil can't attach the image here (exit %d)" % out.returncode)
        self.addCleanup(detach_at, mnt)                        # before anything below can fail
        devs =[e["dev-entry"] for e in plistlib.loads(out.stdout).get("system-entities", ()) if "dev-entry" in e]
        whole = sorted(devs, key=len)[0]
        self.addCleanup(subprocess.run, [HDIUTIL, "detach", whole, "-force"], stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=120)
        if not os.path.ismount(mnt):
            self.skipTest("the image isn't mounted at its folder")
        mounts = subprocess.run(["/sbin/mount"], stdout=subprocess.PIPE, universal_newlines=True).stdout
        if not any(ln.startswith(whole) and (" on %s (%s," % (mnt, kind)) in ln for ln in mounts.splitlines()):
            self.skipTest("the image's volume isn't %s at its folder" % name)
        return os.path.realpath(mnt)

    def test_on_exfat_a_store_renamed_in_is_refused_at_once(self):
        mnt = self.exfat()
        for settle in (False, True):
            with self.subTest(settled_first=settle):
                d = self.folder(os.path.join(mnt, "settled" if settle else "fresh"))
                self.assertTrue(K.case_insensitive(d))
                with mock.patch.object(C, "ROOTS", {"file": [Path(mnt)]}):
                    self.renamed_store_is_refused(d, settle)

    def test_with_whole_second_times_a_store_renamed_in_is_refused_at_once(self):
        base = K.mkdtemp("hf-kl-whole-")
        self.addCleanup(shutil.rmtree, base, True)
        if not K.case_insensitive(base):
            self.skipTest("the temp volume is case-sensitive")
        for settle in (False, True):
            with self.subTest(settled_first=settle):
                d = self.folder(os.path.join(base, "settled" if settle else "fresh"))
                with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}), stand_in_stat(d, 0, True):
                    if settle:
                        wait_settled(d)
                    at_a_second_s_start()
                    self.renamed_store_is_refused(d, False)

    def test_with_exact_times_behind_the_clock_a_store_renamed_in_is_refused_at_once(self):
        # The folder changes, is read (its listing kept: it counts as settled) and changes again, all within one
        # whole second.
        base = K.mkdtemp("hf-kl-behind-")
        self.addCleanup(shutil.rmtree, base, True)
        if not K.case_insensitive(base):
            self.skipTest("the temp volume is case-sensitive")
        d = self.folder(base)
        with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}), stand_in_stat(d, 5, False):
            at_a_second_s_start()
            K.write(d, "other.md")
            st = os.stat(d)
            self.assertGreater(time.time() - max(st.st_mtime, st.st_ctime), G._SETTLED)   # counts as settled
            self.renamed_store_is_refused(d, False)

    def test_many_threads_read_as_one_does_and_see_a_rename_at_once(self):
        base = K.mkdtemp("hf-kl-threads-")
        self.addCleanup(shutil.rmtree, base, True)
        if not K.case_insensitive(base):
            self.skipTest("the temp volume is case-sensitive")
        n = G._KEPT_MAX + 16                                   # more folders than are kept
        folders = [self.folder(os.path.join(base, "%03d" % i)) for i in range(n)]
        paths = [os.path.join(d, "webkit", "a.md") for d in folders]
        moving = folders[0]
        with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}), mock.patch.object(G, "_SETTLED", 0.0):
            for p in paths:
                self.assertEqual(G.safe_read_bytes(p), K.TEXT.encode())               # one thread alone
            errors, wrong, stop = [], [], threading.Event()

            def reader(k):
                i = k
                while not stop.is_set():
                    p = paths[1 + i % (n - 1)]                 # every folder but the one that moves
                    i += 7
                    try:
                        if G.safe_read_bytes(p) != K.TEXT.encode():
                            wrong.append(p)
                    except G.Refused as e:
                        wrong.append((p, e.reason))
                    except Exception as e:                     # noqa: BLE001 (any other error is the finding)
                        errors.append(repr(e))
            threads = [threading.Thread(target=reader, args=(k,)) for k in range(16)]
            for t in threads:
                t.start()
            try:
                seen = []
                for _ in range(20):
                    os.rename(os.path.join(moving, "Webkit"), os.path.join(moving, "WebKit"))
                    try:
                        G.safe_read_bytes(paths[0])
                        seen.append("read")
                    except G.Refused as e:
                        seen.append(e.reason)
                    os.rename(os.path.join(moving, "WebKit"), os.path.join(moving, "Webkit"))
                    seen.append("read" if G.safe_read_bytes(paths[0]) == K.TEXT.encode() else "wrong")
                    time.sleep(0.01)
            finally:
                stop.set()
                for t in threads:
                    t.join(60)
        self.assertEqual(errors, [])
        self.assertEqual(wrong, [])
        self.assertEqual(seen, [STORE, "read"] * 20)

    def test_many_threads_reading_a_folder_while_it_is_renamed_see_each_rename_once_it_has_landed(self):
        # The volume is slow to list the folder, and each rename lands while a thread holds a listing from before
        # it: a listing kept from then on must not answer for the folder as the rename left it.
        base = K.mkdtemp("hf-kl-contended-")
        self.addCleanup(shutil.rmtree, base, True)
        if not K.case_insensitive(base):
            self.skipTest("the temp volume is case-sensitive")
        d = self.folder(base)
        path = os.path.join(d, "webkit", "a.md")
        lock, listed, stop = threading.Lock(), threading.Event(), threading.Event()
        state = {"renames": 0, "renaming": False}
        errors, wrong, seen = [], [], []

        def answer(renames):
            return "read" if renames % 2 == 0 else STORE

        def outcome():
            try:
                return "read" if G.safe_read_bytes(path) == K.TEXT.encode() else "wrong"
            except G.Refused as e:
                return e.reason

        def reader():
            while not stop.is_set():
                with lock:
                    before = (state["renames"], state["renaming"])
                try:
                    got = outcome()
                except Exception as e:                         # noqa: BLE001 (any other error is the finding)
                    errors.append(repr(e))
                    continue
                with lock:
                    after = (state["renames"], state["renaming"])
                if before == after and not before[1] and got != answer(before[0]):   # no rename during the read
                    wrong.append((before[0], got))
        with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}), mock.patch.object(G, "_SETTLED", 0.0), \
                slow_scandir(d, 0.01, listed):
            self.assertEqual(outcome(), "read")
            threads = [threading.Thread(target=reader) for _ in range(6)]
            for t in threads:
                t.start()
            try:
                for i in range(30):
                    listed.clear()
                    K.write(d, "other%d.md" % i)               # a change: the next reads list the folder again
                    self.assertTrue(listed.wait(10), "no thread listed the folder")
                    with lock:
                        state["renaming"] = True
                    a, b = ("Webkit", "WebKit") if i % 2 == 0 else ("WebKit", "Webkit")
                    os.rename(os.path.join(d, a), os.path.join(d, b))   # while a listing from before is in hand
                    with lock:
                        state["renames"] += 1
                        state["renaming"] = False
                    time.sleep(0.04)                            # the reads in hand when it landed are over
                    seen.append(outcome())
            finally:
                stop.set()
                for t in threads:
                    t.join(60)
        self.assertEqual(errors, [])
        self.assertEqual(wrong, [])
        self.assertEqual(seen, [STORE, "read"] * 15)

    def refused(self, path):
        with self.assertRaises(G.Refused) as cm:
            G.safe_read_bytes(path)
        self.assertEqual(cm.exception.reason, STORE)

    def test_on_a_share_with_coarse_times_behind_the_clock_a_store_renamed_in_the_same_step_is_refused(self):
        # The folder changes, is read and changes again within one step of its times, on a share whose clock runs
        # 5 seconds behind: it counts as settled at once, and the second change leaves its times as they were.
        base = K.mkdtemp("hf-kl-share-")
        self.addCleanup(shutil.rmtree, base, True)
        if not K.case_insensitive(base):
            self.skipTest("the temp volume is case-sensitive")
        for step in (10 ** 9, 10 ** 7):                        # whole seconds; 10 ms, as exFAT stores them
            with self.subTest(step_ns=step):
                same = 0
                for attempt in range(20):
                    d = self.folder(os.path.join(base, "%d-%d" % (step, attempt)))
                    path = os.path.join(d, "webkit", "a.md")
                    origin = [0]
                    with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}), share_stat(d, 5, step, origin):
                        origin[0] = time.time_ns()
                        K.write(d, "other.md")                 # a change
                        ident = G._identity(os.stat(d))
                        self.assertEqual(G.safe_read_bytes(path), K.TEXT.encode())
                        os.rename(os.path.join(d, "Webkit"), os.path.join(d, "WebKit"))   # a change in its step
                        if G._identity(os.stat(d)) != ident:
                            continue                           # it fell in a later step: try again
                        same += 1
                        for wait in (0, 1.2):
                            time.sleep(wait)
                            self.refused(path)
                    if same >= 2:
                        break
                self.assertGreater(same, 0, "no try put both changes in one step")

    def test_on_exfat_a_store_renamed_in_is_refused_after_a_program_puts_the_folder_s_old_time_back(self):
        # exFAT keeps no change time of its own (a folder's ctime is a copy of its mtime), so a program that puts
        # a folder's old time back after changing a name in it (as cp -p, rsync -t, tar, unzip or touch -r do)
        # gives the folder back the device, inode, mtime and ctime it had.
        mnt = self.exfat()
        d = self.folder(os.path.join(mnt, "put-back"))
        path = os.path.join(d, "webkit", "a.md")
        with mock.patch.object(C, "ROOTS", {"file": [Path(mnt)]}):
            wait_settled(d)
            self.assertEqual(G.safe_read_bytes(path), K.TEXT.encode())
            before = os.stat(d)
            os.rename(os.path.join(d, "Webkit"), os.path.join(d, "WebKit"))
            os.utime(d, ns=(before.st_atime_ns, before.st_mtime_ns))          # the old time put back
            if G._identity(os.stat(d)) != G._identity(before):
                self.skipTest("this volume gave the folder another identity")
            for _ in range(2):
                self.refused(path)

    def test_on_fat32_a_folder_made_again_with_its_old_times_and_a_store_in_it_is_refused(self):
        # FAT gives a folder deleted and made again the inode the old one had, and keeps no change time of its own,
        # so a folder made again with its old times put back (an archive extracted again) has its old identity.
        mnt = self.image("MS-DOS FAT32", "msdos", "FAT32", "a")
        d = self.folder(os.path.join(mnt, "again"))
        path = os.path.join(d, "webkit", "a.md")
        with mock.patch.object(C, "ROOTS", {"file": [Path(mnt)]}):
            wait_settled(d)
            self.assertEqual(G.safe_read_bytes(path), K.TEXT.encode())
            before = os.stat(d)
            for _ in range(5):                                 # macOS removes a '._' file together with its file
                shutil.rmtree(d, ignore_errors=True)
                if not os.path.lexists(d):
                    break
            K.write(d, "WebKit/a.md")
            os.utime(d, ns=(before.st_atime_ns, before.st_mtime_ns))          # the old times put back
            if G._identity(os.stat(d)) != G._identity(before):
                self.skipTest("this volume gave the folder made again another identity")
            for _ in range(2):
                self.refused(path)

    def test_a_folder_whose_parent_is_swapped_after_its_first_stat_and_swapped_back_is_listed_again(self):
        # Right after the folder's first stat, its parent is swapped with another folder's parent, and it is
        # swapped back after the read. The folder's own identity is the same throughout, so the other folder's
        # listing must not be kept under it.
        base = K.mkdtemp("hf-kl-swap-")
        self.addCleanup(shutil.rmtree, base, True)
        if not K.case_insensitive(base):
            self.skipTest("the temp volume is case-sensitive")
        a, b = os.path.join(base, "A"), os.path.join(base, "B")
        mine = os.path.join(a, "user")
        K.write(mine, "WebKit/a.md")                           # a store's folder
        K.write(os.path.join(b, "user"), "Webkit/a.md")        # a user's own folder
        path = os.path.join(mine, "webkit", "a.md")
        with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}), K.settled(), \
                swapped_between_steps(mine, lambda: swap(a, b), None, None) as hook:
            self.assertEqual(G.safe_read_bytes(path), K.TEXT.encode())        # the user's file, while it is there
            self.assertEqual(hook.fired, ["there"], "the folder wasn't looked up")
            swap(a, b)                                         # swapped back
            for _ in range(2):
                self.refused(path)

    def skip_unless_kept_on(self, folder):
        """Skips the test when no listing can be kept for a folder in `folder`: the account's home folder isn't on
        the Mac's data volume, or `folder` isn't on the home folder's volume."""
        G._home_volume.cache_clear()                           # found again, as the account's home folder is now
        dev = G._home_volume()
        if dev is None:
            self.skipTest("the account's home folder isn't on the Mac's data volume, so no listing is kept here")
        if os.stat(folder).st_dev != dev:
            self.skipTest("the temp folder isn't on the home folder's volume, so no listing is kept there")

    def test_a_folder_or_a_parent_swapped_after_its_stat_and_swapped_back_after_its_listing_keeps_no_other_listing(
            self):
        # Right after the folder's first stat, the folder or a parent of it is swapped with another, so the path
        # reaches a user's own folder; right after that folder is opened, or right after its listing is read, the
        # swap is undone, so the path reaches the store's folder again, whose own identity is what it was at the
        # first stat (a parent's swap leaves the folder's device, inode, mtime and ctime as they were). The user's
        # folder's listing must not be kept under the store folder's identity: once it is back, the store is
        # refused, at once and later. The folder's own swap changes its ctime, so a stat of the path before and
        # after the listing catches that one alone; a parent's swap changes nothing a stat of the path gives.
        base = K.mkdtemp("hf-kl-swap-back-")
        self.addCleanup(shutil.rmtree, base, True)
        if not K.case_insensitive(base):
            self.skipTest("the temp volume is case-sensitive")
        self.skip_unless_kept_on(base)

        def link_there(a, b):
            os.rename(a, a + ".x")
            os.symlink(b, a)

        def link_back(a, b):
            os.unlink(a)
            os.rename(a + ".x", a)
        cases = {                                              # where the store's folder is, and what is swapped
            "its parent": ("A/user", "A", "B", swap, swap),
            "its parent's parent": ("A/in/user", "A", "B", swap, swap),
            "its parent, by a link to the other": ("A/user", "A", "B", link_there, link_back),
            "the folder itself": ("A/user", "A/user", "A/other", swap, swap),
        }
        i = 0
        for case, (rel, x, y, there, back) in sorted(cases.items()):
            for after in ("open", "listing"):
                i += 1
                with self.subTest(swapped=case, back_after=after):
                    top = os.path.join(base, "%d" % i)
                    mine, a, b = (os.path.join(top, r) for r in (rel, x, y))
                    K.write(mine, "WebKit/a.md")               # a store's folder
                    K.write(os.path.join(top, rel.replace(x, y, 1)), "Webkit/a.md")   # a user's own folder
                    path = os.path.join(mine, "webkit", "a.md")
                    with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}), K.settled(), \
                            swapped_between_steps(mine, lambda: there(a, b), lambda: back(a, b), after) as hook:
                        try:                                   # the one read the swap lands in: not what is held here
                            G.safe_read_bytes(path)
                        except G.Refused:
                            pass
                        self.assertEqual(hook.fired, ["there", "back"], "the swap didn't land between the steps")
                        for _ in range(2):
                            self.refused(path)

    def test_a_folder_or_a_parent_swapped_and_swapped_back_around_any_step_of_its_listing_keeps_no_other_listing(
            self):
        # Right after any one call _kept_listing makes to os.stat, os.open or os.scandir, the folder or its parent is
        # swapped with another (or the parent is replaced by a link to another), and the swap is undone right after
        # any later call, or after _kept_listing returns. The folder's next listing must be its own names, and no
        # descriptor is left open.
        base = K.mkdtemp("hf-kl-every-step-")
        self.addCleanup(shutil.rmtree, base, True)
        self.skip_unless_kept_on(base)

        def link_there(a, b):
            os.rename(a, a + ".x")
            os.symlink(b, a)

        def link_back(a, b):
            os.unlink(a)
            os.rename(a + ".x", a)
        cases = (("its parent", "P", "Q", swap, swap),
                 ("its parent, by a link to the other", "P", "Q", link_there, link_back),
                 ("the folder itself", "P/f", "P/g", swap, swap),
                 ("the folder itself, by a link to the other", "P/f", "P/g", link_there, link_back))
        ran, wrong = 0, []
        with K.settled():
            for k, (case, x, y, there, back) in enumerate(cases):
                for i in range(6):
                    for j in list(range(i + 1, 7)) + [None]:
                        top = os.path.join(base, "%d-%d-%s" % (k, i, j))
                        a, b = os.path.join(top, x), os.path.join(top, y)
                        for d, names in ((os.path.join(top, "P", "f"), ("mine-1", "mine-2")),
                                         (os.path.join(top, "Q", "f"), ("other-1",)),
                                         (os.path.join(top, "P", "g"), ("other-1",))):
                            os.makedirs(d)
                            for n in names:
                                open(os.path.join(d, n), "w").close()
                        real = os.path.join(top, "P", "f")
                        if i == 0 and j == 1:                  # with no swap, a listing is kept here at all
                            G._KEPT.pop(real, None)
                            self.assertIs(G._kept_listing(real), G._kept_listing(real), "no listing was kept")
                        G._KEPT.pop(real, None)
                        steps = _EveryStep(lambda: there(a, b), lambda: back(a, b), i, j)
                        before = len(os.listdir("/dev/fd"))
                        with steps:
                            G._kept_listing(real)
                        if steps.fired == ["there"]:
                            back(a, b)                         # undone after _kept_listing returns
                        if not steps.fired:
                            continue                           # fewer calls than i: nothing was swapped
                        ran += 1
                        where = (case, i, j, steps.calls)
                        if len(os.listdir("/dev/fd")) != before:
                            wrong.append(("a descriptor left open",) + where)
                        got = G._kept_listing(real)
                        names = sorted(got.names) if isinstance(got, G._Names) else got
                        if names != ["mine-1", "mine-2"]:
                            wrong.append((names,) + where)
        self.assertGreater(ran, 0, "nothing was swapped")
        self.assertEqual(wrong, [])

    def test_a_folder_opened_to_be_listed_is_closed_again_whatever_stops_its_listing(self):
        # Right after the folder is opened to be listed, an error nothing there expects stops the listing: where the
        # home folder's volume is told again, from the open descriptor's stat (as an error other than a missing
        # account or an unreadable folder would, the first time it is told), or where the open descriptor is
        # wrapped. The folder was opened, and every descriptor opened is closed again.
        base = K.mkdtemp("hf-kl-closed-")
        self.addCleanup(shutil.rmtree, base, True)
        real = os.path.realpath(os.path.join(base, "user"))
        os.mkdir(real)
        real_open = os.open

        class Stopped(Exception):
            """The error nothing in the kept listing expects."""

        def stop(*a, **kw):
            raise Stopped()
        for case, where in (("telling the home folder's volume", "_home_volume"),
                            ("wrapping the open descriptor", "_OpenFolder")):
            with self.subTest(stopped_by=case):
                stand_in = stop
                if where == "_home_volume":
                    self.skip_unless_kept_on(base)             # else it is told only once, before the open
                    stand_in = told_once_then(G._home_volume(), Stopped)
                opened = []

                def spy(path, flags, *a, **kw):
                    fd = real_open(path, flags, *a, **kw)
                    opened.append(fd)
                    return fd
                G._KEPT.pop(real, None)                        # nothing kept: the folder is opened to be listed
                with K.settled(), mock.patch.object(os, "open", spy), mock.patch.object(G, where, stand_in):
                    with self.assertRaises(Stopped):
                        G._kept_listing(real)
                self.assertTrue(opened, "the folder wasn't opened")
                for fd in opened:
                    with self.assertRaises(OSError, msg="descriptor %d left open" % fd) as cm:
                        os.fstat(fd)
                    self.assertEqual(cm.exception.errno, errno.EBADF)

    def test_a_folder_on_the_home_folder_s_volume_keeps_its_listing_and_one_on_another_volume_is_listed_each_time(
            self):
        # Every folder counts as settled. Each document is read through two spellings of its folder's parent.
        home = K.mkdtemp("hf-kl-home-")
        self.addCleanup(shutil.rmtree, home, True)
        if not K.case_insensitive(home):
            self.skipTest("the temp volume is case-sensitive")
        self.skip_unless_kept_on(home)
        mnt = self.exfat()
        n = 4

        def listings(base):
            """How many times each spelling of base/Box is listed while every document under it is read through
            both."""
            for i in range(n):
                K.write(base, "Box/cookies/doc-%d.md" % i)    # a user's own folder named like a store
            with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}), K.settled(), K._Listings() as seen:
                for spelling in ("Box", "box"):
                    for i in range(n):
                        got = G.safe_read_bytes(os.path.join(base, spelling, "cookies", "doc-%d.md" % i))
                        self.assertEqual(got, K.TEXT.encode())
            return [seen.count[os.path.join(base, s)] for s in ("Box", "box")]
        self.assertEqual(listings(home), [1, 1])                # once for each spelling, as before
        self.assertEqual(listings(os.path.join(mnt, "one")), [n, n])           # every read lists it
        G._home_volume.cache_clear()                           # found again, with HOME naming the image
        self.addCleanup(G._home_volume.cache_clear)
        with mock.patch.dict(os.environ, {"HOME": mnt}), mock.patch.object(G, "HOME_DIR", mnt):
            self.assertEqual(listings(os.path.join(mnt, "two")), [n, n])       # the home folder is the account's
            self.assertEqual(listings(os.path.join(home, "two")), [1, 1])

    def home_elsewhere_listings(self, home, bases):
        """How many times each folder in `bases` is listed while three documents under it are read, with the password
        database naming `home` as the account's home folder. Every folder counts as settled."""
        docs = {b: [K.write(b, "cookies/doc-%d.md" % i) for i in range(3)] for b in bases}   # named like a store
        G._home_volume.cache_clear()                           # found again, with this home folder
        self.addCleanup(G._home_volume.cache_clear)
        counts = []
        with mock.patch.object(pwd, "getpwuid", lambda uid: _Account(home)), K.settled():
            for b in bases:
                with mock.patch.object(C, "ROOTS", {"file": [Path(b)]}), K._Listings() as seen:
                    for p in docs[b]:
                        self.assertEqual(G.safe_read_bytes(p), K.TEXT.encode())
                counts.append(seen.count[b])
        return counts

    def test_with_the_account_s_home_folder_on_a_share_no_listing_is_kept_there_or_on_the_data_volume(self):
        # As for a home folder on a network share: a stand-in for os.stat puts the home folder on a share (SHARE_DEV),
        # so the home folder's own volume is not the Mac's data volume. A folder on that share and one on the data
        # volume are both listed for every read.
        share = K.mkdtemp("hf-kl-home-share-")
        self.addCleanup(shutil.rmtree, share, True)
        here = K.mkdtemp("hf-kl-home-data-")
        self.addCleanup(shutil.rmtree, here, True)
        with share_stat(share, 0, 1, [0]):
            self.assertEqual(os.stat(share).st_dev, SHARE_DEV)
            self.assertEqual(self.home_elsewhere_listings(share, [share, here]), [3, 3])

    def test_with_the_account_s_home_folder_on_an_exfat_volume_a_folder_on_it_is_listed_for_every_read(self):
        # The same on a real volume, with no stand-in for os.stat: the home folder is on an exFAT volume, so the home
        # folder's own volume is not the Mac's data volume, and a folder on it is listed for every read.
        mnt = self.exfat()
        home = os.path.join(mnt, "home")
        os.mkdir(home)
        self.assertEqual(self.home_elsewhere_listings(home, [home]), [3])
