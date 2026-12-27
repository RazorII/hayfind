"""_made_checks.py: made.py, on whichever Python imports this file (test_s_made.py and test_v_made.py): what one guided
setup made and nothing else goes when the person says no. Each test has a home folder of its own; the hub is a stand-in
that makes files in the order huggingface_hub 1.33.0 does, and setup.HUB_CODE's own Notes writes down what it makes."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import uuid
from unittest import mock

from _harness import require_temp_home

require_temp_home("_made_checks")

from hayfind import made                                                 # noqa: E402
from hayfind import setup as S                                           # noqa: E402

REPO, OTHER = "example/small", "example/large"
REV, REV2 = "1" * 40, "2" * 40
PYTHON = "cpython-3.14.8-macos-aarch64-none"


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def tree(top):
    out = {}
    for d, dirs, names in os.walk(top):
        for n in dirs + names:
            p = os.path.join(d, n)
            out[os.path.relpath(p, top)] = ("-> " + os.readlink(p) if os.path.islink(p) else None if os.path.isdir(p)
                                            else read(p))
    return out


class Hub(object):
    """huggingface_hub's cache, as its functions make it. `store`: the big files go into the store all models share."""

    def __init__(self, cache, store=False):
        self.cache, self.store = cache, store
        fd = self.fd = types.ModuleType("huggingface_hub.file_download")
        fd.uuid = uuid

        def tag(folder):
            p = os.path.join(str(folder), "CACHEDIR.TAG")
            if not os.path.exists(p):
                write(p, "Signature")

        def to_tmp_and_move(incomplete_path, destination_path, text, stop=False):
            if os.path.exists(destination_path):
                return
            part = "%s.%s.incomplete" % (os.path.splitext(incomplete_path)[0], fd.uuid.uuid4().hex[:8])
            write(part, text)
            if stop:
                raise KeyboardInterrupt
            os.rename(part, destination_path)

        def symlink(src, dst, new_blob=False):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.symlink(os.path.relpath(src, os.path.dirname(dst)), dst)

        def refs(blob, to):
            with open(to + ".refs", "a", encoding="utf-8") as f:
                f.write(os.path.relpath(blob, cache) + "\n")
            write(to + ".lock")

        def publish(blob_path, xet_hash, cache_dir, expected_size=None, replace_existing=False):
            to = os.path.join(cache_dir, "blobs", xet_hash[:2], xet_hash)
            os.makedirs(os.path.dirname(to), exist_ok=True)
            write(os.path.join(cache_dir, "blobs", made.MARKER), "1\n")
            if os.path.exists(to):
                os.unlink(blob_path)
            else:
                os.replace(blob_path, to)
            os.symlink(os.path.relpath(to, os.path.dirname(blob_path)), blob_path)
            refs(blob_path, to)
            return True

        def from_store(blob_path, xet_hash, cache_dir, expected_size=None):
            to = os.path.join(cache_dir, "blobs", xet_hash[:2], xet_hash)
            if not os.path.exists(to):
                return False
            os.makedirs(os.path.dirname(blob_path), exist_ok=True)
            os.symlink(os.path.relpath(to, os.path.dirname(blob_path)), blob_path)
            refs(blob_path, to)
            return True

        fd._create_cachedir_tag, fd._download_to_tmp_and_move, fd._create_symlink = tag, to_tmp_and_move, symlink
        fd.publish_blob_to_shared_store, fd.try_link_from_shared_store = publish, from_store
        snap = self.snap = types.ModuleType("huggingface_hub._snapshot_download")
        snap.write_tree_cache = lambda folder, commit, entries: write(
            os.path.join(folder, "trees", commit + ".json"), json.dumps(entries))
        self.package = types.ModuleType("huggingface_hub")
        self.package.file_download, self.package._snapshot_download = fd, snap

    def noted(self, notes):
        """From here on what this hub makes is written down in `notes`."""
        space = {"__name__": "hub_program"}
        exec(compile(S.HUB_CODE, "HUB_CODE", "exec"), space)
        with mock.patch.dict(sys.modules, {"huggingface_hub": self.package, "huggingface_hub.file_download": self.fd,
                                           "huggingface_hub._snapshot_download": self.snap}):
            space["Notes"](notes)
        return self

    def get(self, repo, rev, files, stop=False):
        """Download {name: text}; `stop`: cut off in the middle of the last one."""
        top = os.path.join(self.cache, "models--" + repo.replace("/", "--"))
        self.fd._create_cachedir_tag(self.cache)
        self.snap.write_tree_cache(top, rev, sorted(files))
        for i, (name, text) in enumerate(files.items()):
            etag = text.replace(" ", "")
            blob, link = os.path.join(top, "blobs", etag), os.path.join(top, "snapshots", rev, name)
            if os.path.lexists(link):
                continue
            write(os.path.join(self.cache, ".locks", os.path.basename(top), etag + ".lock"))
            shared = dict(blob_path=blob, xet_hash="ab" + etag, cache_dir=self.cache, expected_size=len(text))
            if not os.path.lexists(blob) and not (self.store and self.fd.try_link_from_shared_store(**shared)):
                self.fd._download_to_tmp_and_move(incomplete_path=blob + ".incomplete", destination_path=blob,
                                                  text=text, stop=stop and i == len(files) - 1)
                if self.store:
                    self.fd.publish_blob_to_shared_store(**shared)
            self.fd._create_symlink(blob, link, new_blob=False)
        return top


class Case(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="hf-made-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.state, self.cache = os.path.join(self.home, ".hayfind"), os.path.join(self.home, "hub")
        self.uv = os.path.join(self.home, "uv")
        os.makedirs(self.uv)
        os.makedirs(self.cache)
        self.env = {"HOME": self.home, "HF_HUB_CACHE": self.cache, "HAYFIND_FAKE": "1", "_HAYFIND_UV_PYTHONS": self.uv,
                    "PATH": "/usr/bin:/bin"}

    def begin(self, repos=(REPO,)):
        """A run that has just made its work folder."""
        m = made.Made(self.state, self.env)
        if not os.path.isdir(self.state):
            os.mkdir(self.state, 0o700)
            m.made_state()
        for d in S.STATE_DIRS:
            os.makedirs(os.path.join(self.state, d), exist_ok=True)
        with mock.patch.object(S, "is_fake", lambda _env=None: True):
            m.look(repos, "uv")
        return m

    def hub(self, m, **how):
        return Hub(self.cache, **how).noted(m.notes)

    def same_after(self, before, m, left=(), **how):
        """undo() leaves the home folder as it was `before`, and names `left`."""
        self.assertEqual([os.path.relpath(p, self.home) for p in m.undo(**how)[1]], list(left))
        self.assertEqual(tree(self.home), before)


FILES = {"config.json": "the settings", "model.safetensors": "the weights"}


class TestModelFiles(Case):
    def test_a_download_goes_with_all_it_made(self):
        for store in (False, True):
            for stop in (False, True):
                with self.subTest(store=store, stop=stop):
                    before = tree(self.home)
                    m = self.begin()
                    with contextlib.suppress(KeyboardInterrupt):
                        self.hub(m, store=store).get(REPO, REV, FILES, stop=stop)
                    self.assertGreater(m.fetched(), 10)
                    self.same_after(before, m)

    def test_another_model_and_what_it_shares_stay(self):
        Hub(self.cache, store=True).get(OTHER, REV, {"a": "the weights", "b": "its own"})
        before = tree(self.home)
        m = self.begin()
        self.hub(m, store=True).get(REPO, REV, FILES)
        m.undo()
        after = tree(self.home)
        for k in [k for k in after if k.endswith((".refs", ".lock"))]:        # the store's list keeps a line that leads nowhere
            self.assertIn(k, before)
            before[k] = after[k]
        self.assertEqual(after, before)

    def test_a_shared_file_another_model_took_meanwhile_stays(self):
        m = self.begin()
        self.hub(m, store=True).get(REPO, REV, FILES)
        top = Hub(self.cache, store=True).get(OTHER, REV, {"a": "the weights"})
        left = m.undo()[1]
        self.assertEqual(read(os.path.join(top, "snapshots", REV, "a")), "the weights")
        self.assertEqual(left, [os.path.join(self.cache, "blobs", "ab", "abtheweights")])

    def test_a_shared_file_without_a_list_of_who_uses_it_stays(self):
        for lines in (None, "", "no path\n"):
            with self.subTest(lines):
                shutil.rmtree(self.cache)
                m = self.begin()
                self.hub(m, store=True).get(REPO, REV, FILES)
                p = os.path.join(self.cache, "blobs", "ab", "abtheweights")
                os.unlink(p + ".refs") if lines is None else write(p + ".refs", lines)
                self.assertEqual(m.undo()[1], [p])
                self.assertEqual(read(p), "the weights")

    def test_a_file_another_revision_uses_stays(self):
        m = self.begin()
        self.hub(m).get(REPO, REV, FILES)
        top = Hub(self.cache).get(REPO, REV2, {"model.safetensors": "the weights"})
        self.assertEqual(m.undo()[1], [top])
        self.assertEqual(read(os.path.join(top, "snapshots", REV2, "model.safetensors")), "the weights")
        self.assertFalse(os.path.exists(os.path.join(top, "snapshots", REV)))
        self.assertFalse(os.path.exists(os.path.join(top, "blobs", "thesettings")))

    @unittest.skipIf(os.getuid() == 0, "root reads every folder")
    def test_a_file_stays_while_a_revision_that_may_use_it_cant_be_read(self):
        m = self.begin()
        self.hub(m).get(REPO, REV, FILES)
        top = Hub(self.cache).get(REPO, REV2, {"model.safetensors": "the weights"})
        other = os.path.join(top, "snapshots", REV2)
        os.chmod(other, 0)
        self.addCleanup(lambda: os.path.isdir(other) and os.chmod(other, 0o700))
        self.assertEqual(m.undo()[1], [top])
        os.chmod(other, 0o700)
        self.assertEqual(read(os.path.join(other, "model.safetensors")), "the weights")

    def test_a_file_the_download_didnt_note_stays(self):
        m = self.begin()
        top = self.hub(m).get(REPO, REV, FILES)
        mine = write(os.path.join(top, "snapshots", REV, "mine.txt"), "mine")
        self.assertEqual(m.undo()[1], [top])
        self.assertEqual({k for k, v in tree(top).items() if v is not None}, {os.path.relpath(mine, top)})

    def test_a_file_that_was_replaced_since_stays(self):
        m = self.begin()
        top = self.hub(m).get(REPO, REV, {"config.json": "the settings"})
        blob = os.path.join(top, "blobs", "thesettings")
        write(blob + ".new", "newer")
        os.rename(blob + ".new", blob)
        m.undo()
        self.assertEqual(read(blob), "newer")

    def test_a_file_from_before_stays_whatever_a_note_says(self):
        top = Hub(self.cache).get(REPO, REV, FILES)
        before = tree(self.home)
        m = self.begin()
        for p in made.below(top):
            S.note(m.notes, "link" if os.path.islink(p) else "blob", p)
        self.same_after(before, m)

    def test_a_note_about_a_place_outside_the_models_folder_removes_nothing(self):
        m = self.begin()
        mine = [write(os.path.join(self.home, "Documents", "letter"), "mine"),
                write(os.path.join(self.cache, "models--example--large", "blobs", "x"), "mine")]
        os.makedirs(os.path.join(self.cache, "models--example--small"))
        for what in ("blob", "link", "tree", "store", "tag", "part"):
            for p in mine + [os.path.join(self.cache, "models--example--small", "..", "..", "Documents", "letter")]:
                S.note(m.notes, what, p)
        m.undo()
        self.assertEqual([read(p) for p in mine], ["mine", "mine"])

    def test_a_download_somebody_else_has_at_work_stays(self):
        m = self.begin()
        top = self.hub(m).get(REPO, REV, {"model.safetensors": "the weights"})
        with open(os.path.join(self.cache, ".locks", os.path.basename(top), "theweights.lock")) as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.assertEqual(m.undo()[1], [top])
        self.assertEqual(read(os.path.join(top, "blobs", "theweights")), "the weights")

    def test_nothing_goes_from_a_cache_that_couldnt_be_looked_at(self):
        """A drive that was away, a link that leads nowhere and a folder nobody may open, all back when it's undone."""
        real = os.path.join(self.home, "drive", "hub")

        def dangling():
            os.symlink(real, self.cache)
            return lambda: os.makedirs(real)

        def shut():
            os.makedirs(self.cache)
            os.chmod(self.cache, 0)
            return lambda: os.chmod(self.cache, 0o700)

        def model_away():
            os.makedirs(self.cache)
            os.symlink(real, os.path.join(self.cache, "models--example--small"))
            return lambda: os.makedirs(real)

        def not_connected():
            os.makedirs(self.cache)
            look = mock.patch.object(made, "device", lambda p: None)
            look.start()
            return look.stop
        for how in (dangling, shut, model_away, not_connected):
            with self.subTest(how.__name__):
                if how is shut and os.getuid() == 0:
                    continue
                shutil.rmtree(self.home)
                os.makedirs(self.uv)
                back = how()
                m = self.begin()
                back()
                top = self.hub(m).get(REPO, REV, FILES)
                there = tree(top)
                self.assertEqual(m.undo()[1], [top])
                self.assertEqual(tree(top), there)

    def test_a_file_on_another_device_than_the_cache_had_stays(self):
        m = self.begin()
        m.d["tops"] = {t: dev + 1 for t, dev in m.d["tops"].items()}
        top = self.hub(m).get(REPO, REV, FILES)
        there = tree(top)
        self.assertEqual(m.undo()[1], [top])
        self.assertEqual({k: v for k, v in tree(top).items() if v is not None}, {k: v for k, v in there.items() if v is not None})

    def test_where_a_drive_that_isnt_connected_would_be(self):
        self.assertIsNone(made.device("/Volumes/hayfind-test-no-such-drive/hub"))
        self.assertEqual(made.device(os.path.join(self.cache, "not", "yet")), os.stat(self.cache).st_dev)


class TestPythonsOfUv(Case):
    def words(self, m, text):
        write(os.path.join(m.work, S.UV_WORDS), text)

    def get(self, name=PYTHON):
        write(os.path.join(self.uv, name, "bin", "python3.14"), "py")

    def test_one_that_uv_says_it_downloaded_goes_and_its_short_name_is_put_back(self):
        old = "cpython-3.14.7-macos-aarch64-none"
        for was in (None, old):
            with self.subTest(was):
                short = os.path.join(self.uv, "cpython-3.14-macos-aarch64-none")
                if was:
                    self.get(old)
                    os.symlink(old, short)
                before = tree(self.home)
                m = self.begin()
                self.get()
                with contextlib.suppress(OSError):
                    os.unlink(short)
                os.symlink(PYTHON, short)
                self.words(m, "Downloading %s (download) (3.0MiB)\n Downloaded %s (download)\n" % (PYTHON, PYTHON))
                self.same_after(before, m)

    def test_without_uvs_word_it_stays_and_is_named(self):
        for text in ("", "Downloading %s (download) (3.0MiB)\n" % PYTHON, "Downloaded cpython-3.14.80-x (download)\n"):
            with self.subTest(text):
                m = self.begin()
                shutil.rmtree(os.path.join(self.uv, PYTHON), ignore_errors=True)
                self.get()
                m.d["pythons"] = {}
                self.words(m, text)
                self.assertEqual(m.undo()[1], [os.path.join(self.uv, PYTHON)])
                self.assertTrue(os.path.isdir(os.path.join(self.uv, PYTHON)))

    def test_one_that_was_there_stays_whatever_uv_says(self):
        self.get()
        before = tree(self.home)
        m = self.begin()
        self.words(m, "Downloaded %s (download)\n" % PYTHON)
        self.same_after(before, m)

    def test_another_program_s_python_and_its_name_stay(self):
        m = self.begin()
        self.get()
        self.get("cpython-3.13.9-macos-aarch64-none")
        os.symlink("cpython-3.13.9-macos-aarch64-none", os.path.join(self.uv, "cpython-3.13-macos-aarch64-none"))
        self.words(m, "Downloaded %s (download)\n" % PYTHON)
        self.assertEqual(m.undo()[1], [])
        self.assertEqual(sorted(os.listdir(self.uv)), ["cpython-3.13-macos-aarch64-none", "cpython-3.13.9-macos-aarch64-none"])

    def test_a_folder_that_couldnt_be_looked_at_keeps_all(self):
        shutil.rmtree(self.uv)
        os.symlink(os.path.join(self.home, "away"), self.uv)
        m = self.begin()
        os.mkdir(os.path.join(self.home, "away"))
        self.get()
        self.words(m, "Downloaded %s (download)\n" % PYTHON)
        self.assertEqual(m.undo()[1], [os.path.join(self.uv, PYTHON)])


class TestThePackages(Case):
    def old(self):
        write(os.path.join(self.state, "venv", "mine"), "x")

    def new(self, m):
        S.note(m.notes, "venv", m.venv)
        write(os.path.join(m.venv, "new"), "y")
        S.note(m.notes, "venv", m.venv)

    def settings(self, m, *repos):
        """Another program's settings, which use the models `repos`; None when nobody can tell which."""
        plan = (None, "broken") if repos == (None,) else ([{"repo": r} for r in repos], None)
        return mock.patch.object(S, "models_plan", lambda env=None: plan)

    def test_new_ones_go_and_the_ones_from_before_come_back(self):
        for somebody in (False, True):
            for old in (False, True):
                with self.subTest(somebody=somebody, old=old):
                    shutil.rmtree(self.state, ignore_errors=True)
                    if old:
                        self.old()
                    m = self.begin()
                    m.move_aside()
                    self.new(m)
                    with self.settings(m):
                        self.assertEqual(m.undo(somebody)[1], [])
                    self.assertEqual(os.listdir(m.venv) if old else os.path.lexists(m.venv), ["mine"] if old else False)
                    self.assertFalse(os.path.lexists(m.aside))

    def test_ones_put_aside_come_back_before_uv_made_any(self):
        self.old()
        m = self.begin()
        m.move_aside()
        self.assertEqual(m.undo()[1], [])
        self.assertEqual(os.listdir(m.venv), ["mine"])

    def test_ones_that_couldnt_be_put_aside_stay(self):
        self.old()
        m = self.begin()
        with mock.patch.object(os, "rename", side_effect=PermissionError(1, "Operation not permitted")):
            self.assertRaises(PermissionError, m.move_aside)
        self.assertEqual(m.undo()[1], [])
        self.assertEqual(os.listdir(m.venv), ["mine"])

    def test_a_folder_that_isnt_this_runs_stays_and_so_do_the_ones_put_aside(self):
        self.old()
        m = self.begin()
        m.move_aside()
        self.new(m)
        shutil.rmtree(m.venv)
        write(os.path.join(m.venv, "somebody's"), "z")
        self.assertEqual(m.undo()[1], [m.aside, m.venv])
        self.assertEqual((os.listdir(m.venv), os.listdir(m.aside)), (["somebody's"], ["mine"]))

    def test_nothing_is_put_aside_over_what_is_there(self):
        self.old()
        write(os.path.join(self.state, made.OLD_VENV, "older"), "x")
        m = self.begin()
        with self.assertRaises(S.SetupError) as e:
            m.move_aside()
        self.assertIn(m.aside, str(e.exception))
        m.undo()
        self.assertEqual((os.listdir(m.venv), os.listdir(m.aside)), (["mine"], ["older"]))

    def test_settings_another_program_wrote_keep_what_they_use(self):
        for repos in ((REPO,), (None,)):
            with self.subTest(repos):
                shutil.rmtree(self.cache, ignore_errors=True)
                shutil.rmtree(self.state, ignore_errors=True)
                m = self.begin()
                m.move_aside()
                self.new(m)
                top = self.hub(m).get(REPO, REV, FILES)
                there = tree(top)
                with self.settings(m, *repos):
                    self.assertEqual(m.undo(True)[1], [m.venv, top])
                self.assertEqual(tree(top), there)
                self.assertEqual(os.listdir(m.venv), ["new"])
                self.assertEqual(os.listdir(os.path.join(self.state, "staging")), [])

    def test_settings_another_program_wrote_dont_keep_a_model_they_dont_use(self):
        m = self.begin()
        top = self.hub(m).get(REPO, REV, FILES)
        with self.settings(m, OTHER):
            self.assertEqual(m.undo(True)[1], [])
        self.assertFalse(os.path.lexists(top))
        self.assertTrue(os.path.isdir(os.path.join(self.state, "logs")))

    def test_the_new_ones_stay_once_the_settings_are_written_and_the_old_ones_go(self):
        self.old()
        m = self.begin()
        m.move_aside()
        self.new(m)
        m.writing()
        m.done()
        self.assertEqual((os.listdir(m.venv), os.path.lexists(m.aside), os.path.lexists(m.work)), (["new"], False, False))

    def test_the_old_ones_stay_when_nothing_took_their_place(self):
        self.old()
        m = self.begin()
        m.move_aside()
        m.done()
        self.assertEqual(os.listdir(m.aside), ["mine"])


class TestTheStateFolder(Case):
    def test_what_somebody_put_into_it_keeps_it(self):
        m = self.begin()
        mine = write(os.path.join(self.state, "logs", "mine"), "x")
        self.assertEqual(m.undo()[1], [self.state])
        self.assertEqual({k for k, v in tree(self.state).items() if v is not None}, {"logs/mine"})
        self.assertEqual(read(mine), "x")

    def test_another_folder_in_its_place_stays(self):
        m = self.begin()
        os.rename(self.state, self.state + "-gone")
        os.mkdir(self.state)
        m.undo()
        self.assertTrue(os.path.isdir(self.state))

    def test_the_gpu_lock_goes_only_when_it_is_this_runs_and_free(self):
        for how, stays in (("made", False), ("before", True), ("held", True), ("full", True)):
            with self.subTest(how):
                shutil.rmtree(self.state, ignore_errors=True)
                os.makedirs(os.path.join(self.state, "run"))
                p = os.path.join(self.state, "run", "gpu.lock")
                if how == "before":
                    write(p)
                m = self.begin()
                write(p, "x" if how == "full" else "")
                with open(p) as f:
                    if how == "held":
                        fcntl.flock(f, fcntl.LOCK_EX)
                    m.undo()
                self.assertEqual(os.path.exists(p), stays)


class TestAKilledSetup(Case):
    """sweep(): what a setup that was killed left, for the next one."""

    def sweep(self, settings=None):
        path = os.path.join(self.home, "profile.json")
        if settings is not None:
            write(path, settings)
        fd = made.hold(self.state)
        self.addCleanup(os.close, fd)
        with mock.patch.object(S, "models_plan", lambda env=None: ([], None)):
            return made.sweep(self.state, self.env, path)

    def killed(self, old=True):
        if old:
            write(os.path.join(self.state, "venv", "mine"), "x")
        m = self.begin()
        m.move_aside()
        S.note(m.notes, "venv", m.venv)
        write(os.path.join(m.venv, "new"), "y")
        S.note(m.notes, "venv", m.venv)
        self.hub(m).get(REPO, REV, FILES)
        return m

    def test_its_files_go_whatever_its_number_is_now(self):
        for number in (os.getpid(), os.getppid(), 1):
            with self.subTest(number):
                shutil.rmtree(self.state, ignore_errors=True)
                m = self.killed()
                work = os.path.join(os.path.dirname(m.work), "setup-%d" % number)
                os.rename(m.work, work)
                self.assertEqual(len(self.sweep()), 1)
                self.assertFalse(os.path.lexists(work))
                self.assertEqual(os.listdir(m.venv), ["mine"])
                self.assertEqual([k for k in tree(self.cache) if k != "CACHEDIR.TAG"], [])

    def test_a_no_in_the_next_one_takes_out_the_folders_it_had_made(self):
        before = tree(self.home)
        self.killed(old=False)
        now = made.Made(self.state, self.env)
        now.go_on_from(self.sweep())
        now.look([REPO])
        self.same_after(before, now)

    def test_with_its_settings_written_what_it_made_stays(self):
        m = self.killed()
        m.writing()
        self.assertEqual(self.sweep("{}"), [])
        self.assertEqual((os.listdir(m.venv), os.path.lexists(m.aside), os.path.lexists(m.work)), (["new"], False, False))
        self.assertTrue(os.path.exists(os.path.join(self.cache, "models--example--small", "snapshots", REV, "config.json")))

    def test_with_somebody_elses_settings_the_old_packages_come_back(self):
        m = self.killed()
        self.sweep("{}")
        self.assertEqual(os.listdir(m.venv), ["mine"])

    def test_killed_while_it_wrote_and_nothing_was_written(self):
        m = self.killed()
        m.writing()
        self.sweep()
        self.assertEqual(os.listdir(m.venv), ["mine"])

    def test_packages_put_aside_without_a_note_come_back_when_nothing_is_in_their_place(self):
        for there in (False, True):
            with self.subTest(there):
                shutil.rmtree(self.state, ignore_errors=True)
                m = self.killed()
                shutil.rmtree(m.work)
                if not there:
                    shutil.rmtree(m.venv)
                self.sweep()
                self.assertEqual(os.listdir(m.venv), ["new"] if there else ["mine"])
                self.assertEqual(os.path.lexists(m.aside), there)

    def test_a_quiet_sweep_leaves_a_setup_that_is_at_it_alone(self):
        m = self.killed()
        fd = made.hold(self.state)
        try:
            made.sweep_quietly(self.state, self.env, os.path.join(self.home, "none"))
            self.assertTrue(os.path.isdir(m.work))
        finally:
            os.close(fd)
        made.sweep_quietly(self.state, self.env, os.path.join(self.home, "none"))
        self.assertFalse(os.path.lexists(m.work))
        self.assertEqual(os.listdir(m.venv), ["mine"])


class TestTheNotes(Case):
    def test_a_hub_without_these_functions_still_downloads(self):
        m = self.begin()
        hub = Hub(self.cache)
        for name in ("publish_blob_to_shared_store", "try_link_from_shared_store", "_create_cachedir_tag"):
            delattr(hub.fd, name)
        hub.noted(m.notes)
        self.assertFalse(hasattr(hub.fd, "_create_cachedir_tag"))
        hub.fd._create_cachedir_tag = lambda folder: None
        top = hub.get(REPO, REV, FILES)
        self.assertEqual(read(os.path.join(top, "snapshots", REV, "config.json")), "the settings")

    def test_what_was_there_isnt_noted(self):
        Hub(self.cache, store=True).get(REPO, REV, FILES)
        m = self.begin()
        self.hub(m, store=True).get(REPO, REV, FILES)
        self.assertEqual([x[0] for x in m._noted() if x[0] != "venv"], [])


