"""_kept_listing_checks.py: the kept folder listing (a folder's listing kept across lookups while the folder is
unchanged, and never one changed in the last few seconds) tried where a folder's times are coarse or behind, and under
many threads at once; test_s_kept_listing (/usr/bin/python3) and test_v_kept_listing (the venv) both run them, each
on its own interpreter.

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
    read answers as one thread alone does, and once a rename lands, the next read sees it.
Every document and path here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import math
import os
import plistlib
import shutil
import subprocess
import threading
import time
from pathlib import Path
from unittest import mock

import _folder_lookup_checks as K            # noqa: E402  (sets up the test home before hayfind is imported)

from hayfind import common as C              # noqa: E402
from hayfind import guard as G               # noqa: E402

HDIUTIL = "/usr/bin/hdiutil"
STORE = "browser storage (WebKit)"


class _Stat(object):
    """A real stat result with its times replaced."""

    def __init__(self, real, mtime_ns, ctime_ns):
        self._real, self.st_mtime_ns, self.st_ctime_ns = real, mtime_ns, ctime_ns
        self.st_mtime, self.st_ctime = mtime_ns / 1e9, ctime_ns / 1e9

    def __getattr__(self, name):
        return getattr(self._real, name)


def stand_in_stat(folder, behind, whole):
    """os.stat as it reads `folder` on a volume `behind` seconds behind this clock, storing whole seconds (`whole`)
    or the times as they are; any other path as it is."""
    real_stat = os.stat
    folder = os.path.realpath(folder)

    def fake(p, *a, **kw):
        st = real_stat(p, *a, **kw)
        if os.path.realpath(os.fsdecode(p)) != folder:
            return st
        if whole:
            cut = [(math.floor(t / 1e9) - behind) * 10 ** 9 for t in (st.st_mtime_ns, st.st_ctime_ns)]
        else:
            cut = [t - behind * 10 ** 9 for t in (st.st_mtime_ns, st.st_ctime_ns)]
        return _Stat(st, cut[0], cut[1])
    return mock.patch.object(os, "stat", fake)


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
        work = K.mkdtemp("hf-kl-exfat-")
        self.addCleanup(shutil.rmtree, work, True)
        img, mnt = os.path.join(work, "kl.dmg"), os.path.join(work, "mnt")
        os.mkdir(mnt)
        try:
            made = subprocess.run([HDIUTIL, "create", "-size", "64m", "-fs", "ExFAT", "-volname", "HFKL", img],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.skipTest("hdiutil can't make an exFAT image here: %s" % e)
        if made.returncode != 0 or not os.path.isfile(img):
            self.skipTest("hdiutil can't make an exFAT image here (exit %d)" % made.returncode)
        try:
            out = subprocess.run([HDIUTIL, "attach", "-nobrowse", "-noverify", "-noautoopen", "-mountpoint", mnt,
                                  "-plist", img], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.skipTest("hdiutil can't attach the image here: %s" % e)
        if out.returncode != 0:
            self.skipTest("hdiutil can't attach the image here (exit %d)" % out.returncode)
        devs = [e["dev-entry"] for e in plistlib.loads(out.stdout).get("system-entities", ()) if "dev-entry" in e]
        whole = sorted(devs, key=len)[0]
        self.addCleanup(subprocess.run, [HDIUTIL, "detach", whole, "-force"], stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=120)
        if not os.path.ismount(mnt):
            self.skipTest("the image isn't mounted at its folder")
        mounts = subprocess.run(["/sbin/mount"], stdout=subprocess.PIPE, universal_newlines=True).stdout
        if not any(ln.startswith(whole) and (" on %s (exfat," % mnt) in ln for ln in mounts.splitlines()):
            self.skipTest("the image's volume isn't exFAT at its folder")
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
