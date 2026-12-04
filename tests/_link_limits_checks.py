"""_link_limits_checks.py: a symlinked file's target held to the folder rules the walk applies on its way down,
which test_s_link_limits (/usr/bin/python3) and test_v_link_limits (the venv) both run, each on its own interpreter.

What they hold the code to:
  * a link is read exactly when the walk would read its target where it is: a target in a folder deeper than the
    walk's max_depth lets it go, counted from the root (not from the link), is skipped like the target, with no
    event, whatever the link's own depth;
  * a target inside an evicted (dataless) folder, or one whose lookup says EDEADLK, isn't read: the link's path is
    kept as evicted (ctx.evicted_dirs, as an entry whose stat says EDEADLK), and the walk's count of evicted folders
    stays the walk's own;
  * a target that is itself evicted is yielded with its flag, as the walk yields an evicted file;
  * a target in a folder on another volume than the root isn't read: the link's path goes into ctx.unlisted with an
    "other-volume" event, as the walk records a folder it doesn't cross;
  * the first folder on the way that stops the walk decides, in the walk's order for one folder (a lookup that
    says EDEADLK, then depth, then evicted, then volume): a folder both too deep and evicted, or too deep and on
    another volume, is too deep; one both evicted and on another volume is evicted; one whose own lookup says
    EDEADLK is evicted, however deep;
  * the files reader's rederive never makes again a link the walk doesn't read for these reasons: None for one on
    another volume, derived.Unavailable for one in an evicted folder.
An evicted folder and another volume are stood in for as the foundation tests do: os.lstat and os.scandir give the
folder the dataless flag or another device, and a lookup under an evicted folder says EDEADLK. Every file and
folder here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import collections
import errno
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

from _harness import SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-ll-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("_link_limits_checks")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

from hayfind import common as C            # noqa: E402
from hayfind import derived as D           # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind.readers import files as F     # noqa: E402


def mkdtemp(prefix):
    return os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))


def write(root, rel):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        fh.write("invented text of %s\n" % rel)


def link(root, rel, target):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    os.symlink(target, p)


class FakeStat(object):
    """A stat result with some fields given: st_flags (the dataless flag) or st_dev (another volume)."""

    def __init__(self, st, **given):
        self._st, self._given = st, given

    def __getattr__(self, a):
        if a in self._given:
            return self._given[a]
        return getattr(self._st, a)


class Entry(object):
    def __init__(self, e, disk):
        self._e, self._disk = e, disk
        self.name, self.path = e.name, e.path

    def is_symlink(self):
        return self._e.is_symlink()

    def is_dir(self, follow_symlinks=True):
        return self._e.is_dir(follow_symlinks=follow_symlinks)

    def stat(self, follow_symlinks=True):
        self._disk.check(self.path)
        return self._disk.fake(self.path, self._e.stat(follow_symlinks=follow_symlinks))


class Listing(object):
    def __init__(self, entries):
        self.entries = entries

    def __enter__(self):
        return iter(self.entries)

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self.entries)


class Disk(object):
    """Stand-ins for the disk's states the tests can't make: `dataless` folders and files carry the dataless flag;
    below a folder in `deadlock` every lookup says EDEADLK (a process that never downloads, as collect runs), and the
    folder itself is dataless and can't be listed; a `locked` entry's own lookup says EDEADLK; `other` folders are on
    another device than their root."""

    def __init__(self, dataless=(), deadlock=(), other=(), locked=()):
        self.dataless, self.deadlock, self.other = set(dataless), set(deadlock), set(other)
        self.locked = set(locked)
        self.real_lstat, self.real_scandir = os.lstat, os.scandir

    def below_deadlock(self, p):
        return any(p.startswith(d + "/") for d in self.deadlock)

    def check(self, p):
        p = os.fsdecode(p)
        if p in self.locked or self.below_deadlock(p):
            raise OSError(errno.EDEADLK, "Resource deadlock avoided", p)

    def fake(self, p, st):
        p = os.fsdecode(p)
        given = {}
        if p in self.dataless or p in self.deadlock:
            given["st_flags"] = st.st_flags | C.SF_DATALESS
        if p in self.other:
            given["st_dev"] = st.st_dev + 1                       # a folder may be both: evicted and elsewhere
        return FakeStat(st, **given) if given else st

    def lstat(self, p, *a, **k):
        self.check(p)
        return self.fake(p, self.real_lstat(p, *a, **k))

    def scandir(self, p="."):
        q = os.fsdecode(p)
        if q in self.deadlock or self.below_deadlock(q):
            raise OSError(errno.EDEADLK, "Resource deadlock avoided", p)
        with self.real_scandir(p) as it:
            return Listing([Entry(e, self) for e in it])

    def __enter__(self):
        self._patches = [mock.patch.object(os, "lstat", self.lstat), mock.patch.object(os, "scandir", self.scandir)]
        for x in self._patches:
            x.start()
        return self

    def __exit__(self, *a):
        for x in reversed(self._patches):
            x.stop()
        return False


class Walked(object):
    def __init__(self, root, ctx, found, events):
        self.root, self.ctx, self.events = root, ctx, events
        self.found = {os.path.relpath(p, root): st for p, st in found}
        self.paths = sorted(self.found)


def walk(root, disk=None, **kw):
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(root))
    events = []
    with mock.patch.object(C, "log_event", lambda kind, **f: events.append((kind, f.get("path")))):
        if disk is None:
            found = list(G.walk(root, ctx, **kw))
        else:
            with disk:
                found = list(G.walk(root, ctx, **kw))
    return Walked(root, ctx, found, events)


# ====================================================================== depth

class LinkDepthChecks(object):
    """Files at each depth, and links at the root and one folder down to each of them."""

    TARGETS = ("top.md", "a/one.md", "a/b/two.md", "a/b/c/three.md")

    def setUp(self):
        self.root = mkdtemp("hf-ll-depth-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.links = {}
        for t in self.TARGETS:
            write(self.root, t)
            name = os.path.basename(t)
            self.links["l_" + name] = t                           # at the root
            link(self.root, "l_" + name, t)
            self.links["a/m_" + name] = t                         # one folder down
            link(self.root, "a/m_" + name, os.path.relpath(t, "a"))

    def test_a_link_is_read_exactly_when_the_walk_reads_its_target(self):
        for max_depth in (1, 2, 3, 4, None):
            with self.subTest(max_depth=max_depth):
                w = walk(self.root, max_depth=max_depth)
                for lk, t in sorted(self.links.items()):
                    if os.path.dirname(lk) and max_depth == 1:
                        self.assertNotIn(lk, w.paths)             # the walk never lists the link's own folder
                        continue
                    self.assertEqual(lk in w.paths, t in w.paths, "%s -> %s" % (lk, t))
                self.assertEqual((w.ctx.evicted_dirs, w.ctx.unlisted, w.events), (set(), set(), []))

    def test_depth_counts_from_the_root_not_from_the_link(self):
        w = walk(self.root, max_depth=2)
        self.assertEqual(w.paths, ["a/m_one.md", "a/m_top.md", "a/one.md", "l_one.md", "l_top.md", "top.md"])

    def test_a_link_too_deep_is_skipped_quietly_as_the_folder_is(self):
        w = walk(self.root, max_depth=1)
        self.assertEqual(w.paths, ["l_top.md", "top.md"])
        self.assertEqual(w.ctx.stats["refused"], 0)
        self.assertEqual((w.ctx.evicted_dirs, w.ctx.unlisted, w.events), (set(), set(), []))

    def test_without_max_depth_every_link_on_the_volume_is_read(self):
        w = walk(self.root)
        for lk in self.links:
            self.assertIn(lk, w.paths)


# ====================================================================== evicted folders and files

class LinkEvictedChecks(object):
    def setUp(self):
        self.root = mkdtemp("hf-ll-evicted-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for rel in ("cloud/f.md", "cloud2/sub/g.md", "ok/evicted.md", "ok/plain.md"):
            write(self.root, rel)
        for name, target in (("to_cloud.md", "../cloud/f.md"), ("to_cloud2.md", "../cloud2/sub/g.md"),
                             ("to_evicted_file.md", "../ok/evicted.md"), ("to_plain.md", "../ok/plain.md")):
            link(self.root, "docs/" + name, target)
        r = self.root
        self.disk = Disk(dataless={r + "/cloud", r + "/ok/evicted.md"}, deadlock={r + "/cloud2"})

    def test_a_link_into_an_evicted_folder_is_kept_as_evicted(self):
        w = walk(self.root, self.disk)
        self.assertEqual(w.paths, ["docs/to_evicted_file.md", "docs/to_plain.md", "ok/evicted.md", "ok/plain.md"])
        self.assertEqual(w.ctx.evicted_dirs, {"cloud", "cloud2", "docs/to_cloud.md", "docs/to_cloud2.md"})
        self.assertEqual(w.ctx.unlisted, set())

    def test_the_walks_count_of_evicted_folders_is_its_own(self):
        w = walk(self.root, self.disk)
        self.assertEqual(w.ctx.stats["evicted_dirs"], 2)          # cloud and cloud2, met by the walk itself

    def test_a_link_to_a_file_whose_lookup_says_edeadlk_is_kept_as_evicted(self):
        write(self.root, "ok/locked.md")
        link(self.root, "docs/to_locked.md", "../ok/locked.md")
        disk = Disk(locked={self.root + "/ok/locked.md"})
        w = walk(self.root, disk)
        self.assertNotIn("docs/to_locked.md", w.paths)
        self.assertEqual(w.ctx.evicted_dirs, {"ok/locked.md", "docs/to_locked.md"})  # as the walk keeps the file
        self.assertEqual(w.ctx.stats["evicted_dirs"], 0)

    def test_a_link_through_a_folder_whose_own_lookup_says_edeadlk_is_kept_as_evicted(self):
        # The folder's own lookup fails while every folder above it reads: the walk keeps the folder as evicted (its
        # entry's stat says EDEADLK, before the walk knows it is a folder, so at any depth), and the link with it.
        write(self.root, "x/f.md")
        write(self.root, "y/locked/f.md")
        link(self.root, "docs/to_x.md", "../x/f.md")
        link(self.root, "docs/to_y.md", "../y/locked/f.md")
        disk = Disk(locked={self.root + "/x", self.root + "/y/locked"})
        for max_depth in (None, 2):
            with self.subTest(max_depth=max_depth):
                w = walk(self.root, disk, max_depth=max_depth)
                self.assertNotIn("docs/to_x.md", w.paths)
                self.assertNotIn("docs/to_y.md", w.paths)
                self.assertEqual(w.ctx.evicted_dirs, {"x", "y/locked", "docs/to_x.md", "docs/to_y.md"})
                self.assertEqual(w.ctx.unlisted, set())
                self.assertEqual(w.ctx.stats["evicted_dirs"], 0)  # an entry's EDEADLK isn't counted, nor its link

    def test_a_link_to_an_evicted_file_is_yielded_with_its_flag(self):
        w = walk(self.root, self.disk)
        self.assertTrue(C.is_dataless(w.found["docs/to_evicted_file.md"]))
        self.assertTrue(C.is_dataless(w.found["ok/evicted.md"]))
        self.assertFalse(C.is_dataless(w.found["docs/to_plain.md"]))

    def test_without_the_stand_ins_every_link_is_read(self):
        w = walk(self.root)
        for name in ("to_cloud.md", "to_cloud2.md", "to_evicted_file.md", "to_plain.md"):
            self.assertIn("docs/" + name, w.paths)
        self.assertEqual(w.ctx.evicted_dirs, set())


# ====================================================================== another volume

class LinkVolumeChecks(object):
    def setUp(self):
        self.root = mkdtemp("hf-ll-volume-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for rel in ("mnt/f.md", "ok/sub/mnt2/g.md", "ok/plain.md"):
            write(self.root, rel)
        for name, target in (("to_mnt.md", "../mnt/f.md"), ("to_mnt2.md", "../ok/sub/mnt2/g.md"),
                             ("to_plain.md", "../ok/plain.md")):
            link(self.root, "docs/" + name, target)
        r = self.root
        self.disk = Disk(other={r + "/mnt", r + "/ok/sub/mnt2"})

    def test_a_link_to_another_volume_is_not_crossed(self):
        w = walk(self.root, self.disk)
        self.assertEqual(w.paths, ["docs/to_plain.md", "ok/plain.md"])
        self.assertEqual(w.ctx.unlisted, {"mnt", "ok/sub/mnt2", "docs/to_mnt.md", "docs/to_mnt2.md"})
        self.assertEqual(w.ctx.evicted_dirs, set())

    def test_it_logs_the_walks_other_volume_event(self):
        w = walk(self.root, self.disk)
        self.assertEqual(sorted(p for k, p in w.events if k == "other-volume"),
                         ["docs/to_mnt.md", "docs/to_mnt2.md", "mnt", "ok/sub/mnt2"])
        self.assertEqual(w.ctx.stats["unlisted_dirs"], 0)
        self.assertEqual(w.ctx.stats["refused"], 0)

    def test_the_same_volume_is_read(self):
        w = walk(self.root)
        self.assertEqual(w.paths, ["docs/to_mnt.md", "docs/to_mnt2.md", "docs/to_plain.md", "mnt/f.md",
                                   "ok/plain.md", "ok/sub/mnt2/g.md"])


# ====================================================================== which folder decides

class LinkOrderChecks(object):
    def setUp(self):
        self.root = mkdtemp("hf-ll-order-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for rel in ("x/cloud3/f.md", "cloud/a/f2.md", "y/mnt/f3.md", "mnt4/cloud4/f4.md"):
            write(self.root, rel)
        for name, target in (("deep_evicted.md", "x/cloud3/f.md"), ("evicted_above_deep.md", "cloud/a/f2.md"),
                             ("deep_volume.md", "y/mnt/f3.md"), ("volume_above_evicted.md", "mnt4/cloud4/f4.md")):
            link(self.root, name, target)
        r = self.root
        self.disk = Disk(dataless={r + "/x/cloud3", r + "/cloud", r + "/mnt4/cloud4"},
                         other={r + "/y/mnt", r + "/mnt4"})

    def test_the_first_folder_that_stops_the_walk_decides(self):
        w = walk(self.root, self.disk, max_depth=2)
        self.assertEqual(w.paths, [])
        self.assertEqual(w.ctx.evicted_dirs, {"cloud", "evicted_above_deep.md"})
        self.assertEqual(w.ctx.unlisted, {"mnt4", "volume_above_evicted.md"})

    def test_a_folder_both_evicted_and_on_another_volume_is_evicted(self):
        # One folder that stops the walk two ways: the walk judges the dataless flag before the device, so the link
        # is kept as evicted, not recorded as another volume.
        write(self.root, "both/f5.md")
        link(self.root, "to_both.md", "both/f5.md")
        disk = Disk(dataless={self.root + "/both"}, other={self.root + "/both"})
        w = walk(self.root, disk)
        self.assertNotIn("to_both.md", w.paths)
        self.assertEqual(w.ctx.evicted_dirs, {"both", "to_both.md"})
        self.assertEqual(w.ctx.stats["evicted_dirs"], 1)          # the folder, met by the walk itself
        self.assertEqual(w.ctx.unlisted, set())
        self.assertEqual([e for e in w.events if e[0] == "other-volume"], [])

    def test_a_too_deep_folder_is_never_judged_further(self):
        w = walk(self.root, self.disk, max_depth=2)
        for name in ("deep_evicted.md", "deep_volume.md"):
            self.assertNotIn(name, w.ctx.evicted_dirs)
            self.assertNotIn(name, w.ctx.unlisted)
            self.assertNotIn(("other-volume", name), w.events)


# ====================================================================== rederive

class RederiveLimitsChecks(object):
    def setUp(self):
        self.root = mkdtemp("hf-ll-rederive-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for rel in ("cloud/f.md", "cloud2/sub/g.md", "mnt/h.md", "ok/plain.md"):
            write(self.root, rel)
        for name, target in (("to_cloud.md", "../cloud/f.md"), ("to_cloud2.md", "../cloud2/sub/g.md"),
                             ("to_mnt.md", "../mnt/h.md"), ("to_plain.md", "../ok/plain.md")):
            link(self.root, "docs/" + name, target)
        r = self.root
        self.disk = Disk(dataless={r + "/cloud"}, deadlock={r + "/cloud2"}, other={r + "/mnt"})
        self.staging = mkdtemp("hf-ll-staging-")
        self.addCleanup(shutil.rmtree, self.staging, True)

    def rederive(self, name):
        with mock.patch.object(C, "FIRST_ROOT", Path(self.root)), \
                mock.patch.object(C, "ROOT_PATHS", (Path(self.root),)), \
                mock.patch.object(C, "ROOTS", dict(C.ROOTS, file=[Path(self.root)])), \
                mock.patch.object(C, "log_event", lambda kind, **f: None), self.disk:
            return F.rederive("file:docs/" + name, self.staging)

    def test_a_link_to_another_volume_is_not_made_again(self):
        self.assertIsNone(self.rederive("to_mnt.md"))

    def test_a_link_into_an_evicted_folder_is_unavailable(self):
        for name in ("to_cloud.md", "to_cloud2.md"):
            with self.subTest(link=name):
                with self.assertRaises(D.Unavailable):
                    self.rederive(name)

    def test_a_link_through_a_folder_whose_own_lookup_says_edeadlk_is_unavailable(self):
        write(self.root, "x/f.md")
        link(self.root, "docs/to_x.md", "../x/f.md")
        self.disk = Disk(locked={self.root + "/x"})
        with self.assertRaises(D.Unavailable):
            self.rederive("to_x.md")
        self.assertIn("docs/to_x.md", walk(self.root, self.disk, skip_dirs=F.SKIP_DIRS, want=F._want).ctx.evicted_dirs)

    def test_a_link_the_walk_reads_is_made_again(self):
        doc = self.rederive("to_plain.md")
        with open(os.path.join(self.root, "ok", "plain.md"), "rb") as fh:
            self.assertEqual((doc.path, doc.content_hash), ("docs/to_plain.md", C.sha256_bytes(fh.read())))

    def test_rederive_agrees_with_the_walk(self):
        w = walk(self.root, self.disk, skip_dirs=F.SKIP_DIRS, want=F._want)
        for name in ("to_cloud.md", "to_cloud2.md", "to_mnt.md", "to_plain.md"):
            with self.subTest(link=name):
                try:
                    made = self.rederive(name) is not None
                except D.Unavailable:
                    made = False
                self.assertEqual(made, "docs/" + name in w.paths)
