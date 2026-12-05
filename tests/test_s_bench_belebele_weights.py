"""test_s_bench_belebele_weights.py - scripts/bench_belebele.py's weights clone on the Hugging Face cache layouts it
meets, and the record a run that fails leaves: a cache whose weight files sit in the cache-wide store huggingface_hub
2.x keeps (<hub>/blobs/<2 hex>/<hash>, each model's blobs/<etag> a relative link into it), cloned into the test
home's own hub with every link left as the cache has it and nothing leading out of it; the store's refusals (a link
that isn't the library's kind, the library's link text anywhere but a folder's own blobs, a chain through a folder
link, a store reached through a link, an entry that isn't a plain file), and a walk along the links that never looks
outside the model folder; a cache made before a model's repository was renamed, the old name's folder cloned under
the pinned name, taken only when it holds the pinned revision as a folder of its own, never a link to another; and
the failure record, written even when the failure's message names a path, with the path cut out and the refusal
check left in place.

    scripts/run-tests.sh test_s_bench_belebele_weights

Standard library only. Nothing reaches the network; every cache, hub and test home is an invented one in a temp
folder, and nothing reads the account's own cache.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from _harness import PKG             # noqa: E402  (puts the package on sys.path; work tree or deploy)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bench_belebele.py"


def load_script():
    spec = importlib.util.spec_from_file_location("bench_belebele_weights", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = load_script() if SCRIPT.is_file() else None
needs_script = unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
needs_clonefile = unittest.skipUnless(sys.platform == "darwin", "the weights are cloned with APFS's clonefile")
USERS = "/" + "Users/"                  # written apart, so this file holds no home folder path itself


def run_args(tmp, **kw):
    a = dict(data=str(tmp / "data"), test_home=str(tmp / "th"), tier="small", embedder=None, pairs="en>en",
             label="weights-check", out=str(tmp / "out"), hayfind_src=str(PKG.parent), venv_python="/usr/bin/false",
             hub=str(tmp / "hub"), fake_models=False, gpu_lock_dir=None, share_gpu_lock=False, sandbox=False,
             accept_other_data=True)
    a.update(kw)
    return SimpleNamespace(**a)


def write_data(d):
    """A data folder holding one invented English question over one passage, in Belebele's row shape."""
    d.mkdir(parents=True, exist_ok=True)
    row = {"link": "passage-0", "question_number": 1, "question": "Where does the night tram go?",
           "flores_passage": "The night tram to the observatory leaves every twelve minutes."}
    (d / ("%s.jsonl" % B.FILES["en"][0])).write_text(json.dumps(row) + "\n", encoding="utf-8")


def tree_state(folder):
    """Every entry under `folder` by its kind and, for a link its text, for a file its bytes' SHA-256 and mode."""
    out = {}
    for dp, dns, fns in os.walk(str(folder)):
        for n in dns + fns:
            p = os.path.join(dp, n)
            rel = os.path.relpath(p, str(folder))
            if os.path.islink(p):
                out[rel] = ("link", os.readlink(p))
            elif os.path.isdir(p):
                out[rel] = ("folder",)
            else:
                with open(p, "rb") as f:
                    out[rel] = ("file", hashlib.sha256(f.read()).hexdigest(), os.stat(p).st_mode)
    return out


class Looked(object):
    """Every path given to os.lstat, os.stat, os.readlink and os.listdir while it is on (os.path's islink and isdir
    go through them), so a test can say where the script looked."""

    NAMES = ("lstat", "stat", "readlink", "listdir")

    def __init__(self):
        self.paths = []

    def __enter__(self):
        self.saved = {n: getattr(os, n) for n in self.NAMES}
        for n, f in self.saved.items():
            setattr(os, n, self.wrap(f))
        return self

    def __exit__(self, *exc):
        for n, f in self.saved.items():
            setattr(os, n, f)
        return False

    def wrap(self, f):
        def looked(path=".", *a, **kw):
            if isinstance(path, (str, os.PathLike)):
                self.paths.append(os.path.normpath(os.fspath(path)))
            return f(path, *a, **kw)
        return looked

    def under(self, folder):
        """The paths looked at that are `folder` or inside it, as written."""
        folder = os.path.normpath(str(folder))
        return [p for p in self.paths if p == folder or p.startswith(folder + os.sep)]

    def outside(self, folder):
        folder = os.path.normpath(str(folder))
        return [p for p in self.paths if not (p == folder or p.startswith(folder + os.sep))]


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bbw-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)

    def run_in(self, name, **kw):
        r = B.Run(run_args(self.tmp, test_home=str(self.tmp / name), out=str(self.tmp / ("out-" + name)), **kw))
        r.make_home()
        return r

    @staticmethod
    def hub_of(r):
        return Path(r.th) / ".cache" / "huggingface" / "hub"


class InventedHub(Temp):
    """An invented hub cache in huggingface_hub 2.x's layout: a model folder whose weights file is a link into the
    cache-wide store, its config a plain file of the folder's own blobs, as the library lays them out."""

    WEIGHTS = "invented weights\n"
    CONFIG = '{"invented": true}\n'

    def setUp(self):
        super().setUp()
        emb, _rr, repos = B.tier_models(str(PKG.parent), "small")
        self.key, self.rev = emb, repos[emb]["revision"]
        self.hub = self.tmp / "hub"
        self.model = self.hub / ("models--" + repos[emb]["repo"].replace("/", "--"))
        self.digest = hashlib.sha256(self.WEIGHTS.encode("utf-8")).hexdigest()
        self.entry = Path("blobs") / self.digest[:2] / self.digest
        self.store_file(self.entry, self.WEIGHTS)
        (self.hub / "blobs" / ".huggingface-shared-blobs").write_text("1\n", encoding="utf-8")
        self.snap = self.model / "snapshots" / self.rev
        self.add_store_link("e1", self.entry, "model.safetensors")
        (self.model / "blobs" / "c1").write_text(self.CONFIG, encoding="utf-8")
        os.symlink("../../blobs/c1", str(self.snap / "config.json"))
        (self.snap / "1_Pooling").mkdir()
        os.symlink("../../../blobs/c1", str(self.snap / "1_Pooling" / "config.json"))

    def store_file(self, entry, text):
        p = self.hub / entry
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def add_store_link(self, etag, entry, name=None, text=None):
        """A blobs/<etag> link of the model folder into the store, as the library makes one, and a snapshot file
        linked to it when `name` is given."""
        (self.model / "blobs").mkdir(parents=True, exist_ok=True)
        os.symlink(text or os.path.join("..", "..", str(entry)), str(self.model / "blobs" / etag))
        if name:
            self.snap.mkdir(parents=True, exist_ok=True)
            os.symlink("../../blobs/" + etag, str(self.snap / name))


@needs_script
@needs_clonefile
class TestTheSharedStore(InventedHub):
    def test_the_store_file_is_cloned_into_the_test_homes_hub(self):
        before = tree_state(self.hub)
        r = self.run_in("th")
        r.clone_weights()
        hub = self.hub_of(r)
        snap = hub / self.model.name / "snapshots" / self.rev
        self.assertEqual((snap / "model.safetensors").read_text(encoding="utf-8"), self.WEIGHTS)
        self.assertEqual((snap / "config.json").read_text(encoding="utf-8"), self.CONFIG)
        self.assertEqual((snap / "1_Pooling" / "config.json").read_text(encoding="utf-8"), self.CONFIG)
        cloned = hub / self.entry
        self.assertTrue(cloned.is_file() and not cloned.is_symlink())
        self.assertEqual(os.readlink(str(hub / self.model.name / "blobs" / "e1")), "../../" + str(self.entry))
        self.assertEqual(os.readlink(str(snap / "model.safetensors")), "../../blobs/e1")
        self.assertEqual(B.links_leaving(str(hub)), [])
        self.assertEqual(os.path.realpath(str(snap / "model.safetensors")), os.path.realpath(str(cloned)))
        cloned.write_text("changed in the clone\n", encoding="utf-8")         # a clone, never the same file
        self.assertEqual(tree_state(self.hub), before)                       # nothing written to the cache

    def test_two_links_to_one_store_file_and_a_missing_one(self):
        self.add_store_link("e2", self.entry, "model-copy.safetensors")
        gone = hashlib.sha256(b"swept from the store").hexdigest()
        self.add_store_link("e3", Path("blobs") / gone[:2] / gone)           # the library swept its file away
        r = self.run_in("th")
        r.clone_weights()
        hub = self.hub_of(r)
        snap = hub / self.model.name / "snapshots" / self.rev
        self.assertEqual((snap / "model-copy.safetensors").read_text(encoding="utf-8"), self.WEIGHTS)
        self.assertFalse(os.path.lexists(str(hub / "blobs" / gone[:2])))     # nothing made up for it
        self.assertEqual(os.readlink(str(hub / self.model.name / "blobs" / "e3")),
                         "../../blobs/%s/%s" % (gone[:2], gone))
        self.assertEqual(B.links_leaving(str(hub)), [])

    def test_refuses_a_link_out_of_the_folder_that_isnt_the_librarys_kind(self):
        outside = self.tmp / "outside"
        (outside / self.digest[:2]).mkdir(parents=True)
        (outside / self.digest[:2] / self.digest).write_text("not the model's\n", encoding="utf-8")
        cases = {"absolute": str(self.hub / self.entry),
                 "out-of-hub": "../../../outside/%s/%s" % (self.digest[:2], self.digest),
                 "not-a-hash": "../../blobs/%s/x%s" % (self.digest[:2], self.digest[1:]),
                 "prefix-not-its-own": "../../blobs/00/%s" % self.digest,
                 "upper-case": "../../blobs/%s/%s" % (self.digest[:2].upper(), self.digest.upper()),
                 "a-detour": "../../blobs/../blobs/%s/%s" % (self.digest[:2], self.digest)}
        for name, text in sorted(cases.items()):
            with self.subTest(name):
                link = self.model / "blobs" / ("x-" + name)
                os.symlink(text, str(link))
                r = self.run_in("th-" + name)
                with self.assertRaises(B.Refused) as cm:
                    r.clone_weights()
                self.assertEqual(str(cm.exception), "1 links in the clone of %s lead out of it" % self.key)
                self.assertFalse(os.path.lexists(str(self.hub_of(r) / "blobs")))     # nothing cloned
                link.unlink()

    def test_refuses_a_store_link_outside_the_folders_own_blobs(self):
        os.symlink("../../../blobs/%s/%s" % (self.digest[:2], self.digest), str(self.snap / "direct.safetensors"))
        r = self.run_in("th")
        with self.assertRaises(B.Refused) as cm:
            r.clone_weights()
        self.assertIn("lead out of it", str(cm.exception))

    def test_refuses_a_store_reached_through_a_link_or_not_a_plain_file(self):
        outside = self.tmp / "outside" / self.digest[:2]
        outside.mkdir(parents=True)
        (outside / self.digest).write_text("not the model's\n", encoding="utf-8")
        prefix = self.hub / "blobs" / self.digest[:2]
        shutil.rmtree(str(prefix))
        os.symlink(str(outside), str(prefix))                                 # the store's folder a link out
        r = self.run_in("th-folder")
        with self.assertRaises(B.Refused) as cm:
            r.clone_weights()
        # both links whose chain ends there: the folder's blobs/e1 and the snapshot's weights file linked to it
        self.assertEqual(str(cm.exception), "2 links in the clone of %s lead out of it" % self.key)
        self.assertFalse(os.path.lexists(str(self.hub_of(r) / self.entry)))
        prefix.unlink()
        prefix.mkdir()
        os.symlink(str(outside / self.digest), str(self.hub / self.entry))   # the store's entry a link out
        r = self.run_in("th-entry")
        with self.assertRaises(B.Refused):
            r.clone_weights()
        self.assertFalse(os.path.lexists(str(self.hub_of(r) / self.entry)))
        (self.hub / self.entry).unlink()
        (self.hub / self.entry).mkdir()                                       # a folder where a file should be
        r = self.run_in("th-dir")
        with self.assertRaises(B.Refused):
            r.clone_weights()

    def test_refuses_the_store_form_anywhere_but_the_folders_own_blobs(self):
        text = "../../blobs/%s/%s" % (self.digest[:2], self.digest)      # the library's text, in another place
        for place in ("refs", "snapshots"):
            with self.subTest(place):
                (self.model / place).mkdir(exist_ok=True)
                link = self.model / place / "x"
                os.symlink(text, str(link))
                r = self.run_in("th-" + place)
                with self.assertRaises(B.Refused) as cm:
                    r.clone_weights()
                self.assertEqual(str(cm.exception), "1 links in the clone of %s lead out of it" % self.key)
                self.assertFalse(os.path.lexists(str(self.hub_of(r) / "blobs")))     # nothing cloned
                link.unlink()

    def test_refuses_a_chain_through_a_folder_link(self):
        (self.model / "q").mkdir()
        os.symlink("../blobs/e1", str(self.model / "q" / "e1"))              # q/e1, then blobs/e1, then the store
        os.symlink("q", str(self.model / "x"))                               # a folder link inside the model folder
        os.symlink("../../x/e1", str(self.snap / "through.safetensors"))     # reaches q/e1 through it
        r = self.run_in("th")
        with self.assertRaises(B.Refused) as cm:
            r.clone_weights()
        self.assertEqual(str(cm.exception), "1 links in the clone of %s lead out of it" % self.key)
        self.assertFalse(os.path.lexists(str(self.hub_of(r) / "blobs")))

    def test_the_walk_never_looks_outside_the_model_folder(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        os.symlink("../../blobs/%s/%s" % (self.digest[:2], self.digest), str(outside / "l"))
        cases = {"absolute": str(outside / "l"),
                 "climbing-out": os.path.relpath(str(outside / "l"), str(self.snap))}
        for name, text in sorted(cases.items()):
            with self.subTest(name):
                link = self.snap / ("x-" + name)
                os.symlink(text, str(link))
                with Looked() as looked:
                    got = B.store_entry_of(str(self.model), os.path.relpath(str(link), str(self.model)))
                self.assertIsNone(got)
                self.assertNotEqual(looked.paths, [])
                self.assertEqual(looked.outside(self.model), [])
                link.unlink()

    def test_refuses_a_model_folder_that_is_a_link_out_of_the_hub(self):
        elsewhere = self.tmp / "elsewhere"
        self.model.rename(elsewhere)
        os.symlink(str(elsewhere), str(self.model))
        r = self.run_in("th")
        with self.assertRaises(B.Refused) as cm:
            r.clone_weights()
        self.assertIn("lead out of it", str(cm.exception))


@needs_script
@needs_clonefile
class TestAMovedRepository(Temp):
    """A cache made before the model's repository was renamed holds the pinned revision only under the old name."""

    def setUp(self):
        super().setUp()
        from hayfind import models as M
        self.key = next(k for k, row in sorted(M.MODELS.items()) if row.get("moved_from"))
        _emb, _rr, repos = B.tier_models(str(PKG.parent), "small", self.key)
        self.repo, self.rev = repos[self.key]["repo"], repos[self.key]["revision"]
        self.old = M.MODELS[self.key]["moved_from"]
        self.hub = self.tmp / "hub"
        self.new_folder = self.hub / ("models--" + self.repo.replace("/", "--"))
        self.old_folder = self.hub / ("models--" + self.old.replace("/", "--"))

    def snapshot(self, folder, rev, text):
        (folder / "blobs").mkdir(parents=True, exist_ok=True)
        (folder / "blobs" / "c1").write_text(text, encoding="utf-8")
        (folder / "snapshots" / rev).mkdir(parents=True)
        os.symlink("../../blobs/c1", str(folder / "snapshots" / rev / "config.json"))

    def run_moved(self, name="th"):
        return self.run_in(name, embedder=self.key)

    def test_the_old_name_is_read_from_the_package(self):
        from hayfind import models as M
        for key, row in sorted(M.MODELS.items()):
            self.assertEqual(B.moved_from_of(str(PKG.parent), key, row["id"]), row.get("moved_from"), key)
        self.assertIsNone(B.moved_from_of(str(PKG.parent), self.key, "someone/another-model"))
        self.assertIsNone(B.moved_from_of(str(self.tmp / "no-package"), self.key, self.repo))

    def test_the_old_names_folder_is_cloned_under_the_pinned_name(self):
        self.snapshot(self.old_folder, self.rev, "cached under the old name\n")
        (self.new_folder / "snapshots").mkdir(parents=True)                  # the new name's, without the revision
        r = self.run_moved()
        r.clone_weights()
        hub = self.hub_of(r)
        c = hub / self.new_folder.name / "snapshots" / self.rev / "config.json"
        self.assertEqual(c.read_text(encoding="utf-8"), "cached under the old name\n")
        self.assertEqual(sorted(p.name for p in hub.iterdir()), [self.new_folder.name])
        self.assertEqual(B.links_leaving(str(hub)), [])

    def test_the_old_names_folder_in_the_shared_store_layout(self):
        digest = hashlib.sha256(b"old name, shared store").hexdigest()
        entry = "blobs/%s/%s" % (digest[:2], digest)
        (self.hub / entry).parent.mkdir(parents=True)
        (self.hub / entry).write_text("old name, shared store\n", encoding="utf-8")
        snap = self.old_folder / "snapshots" / self.rev
        snap.mkdir(parents=True)
        (self.old_folder / "blobs").mkdir()
        os.symlink("../../" + entry, str(self.old_folder / "blobs" / "e1"))
        os.symlink("../../blobs/e1", str(snap / "model.safetensors"))
        r = self.run_moved()
        r.clone_weights()
        hub = self.hub_of(r)
        w = hub / self.new_folder.name / "snapshots" / self.rev / "model.safetensors"
        self.assertEqual(w.read_text(encoding="utf-8"), "old name, shared store\n")
        self.assertEqual(B.links_leaving(str(hub)), [])

    def test_the_pinned_name_comes_first(self):
        self.snapshot(self.old_folder, self.rev, "cached under the old name\n")
        self.snapshot(self.new_folder, self.rev, "cached under the pinned name\n")
        r = self.run_moved()
        r.clone_weights()
        c = self.hub_of(r) / self.new_folder.name / "snapshots" / self.rev / "config.json"
        self.assertEqual(c.read_text(encoding="utf-8"), "cached under the pinned name\n")

    def test_only_the_pinned_revision_under_the_old_name(self):
        other = ("0" if self.rev[0] != "0" else "1") + self.rev[1:]
        for name, rev in (("other", other), ("upper", self.rev.upper()), ("short", self.rev[:12])):
            with self.subTest(name):
                shutil.rmtree(str(self.hub), True)
                self.snapshot(self.old_folder, rev, "another revision\n")
                r = self.run_moved("th-" + name)
                with self.assertRaises(B.CheckFailed) as cm:
                    r.clone_weights()
                self.assertEqual(str(cm.exception), "%s's pinned weights aren't in %s: `hayfind setup --models` "
                                                    "downloads them" % (self.key, self.hub))
                self.assertFalse(os.path.lexists(str(self.hub_of(r))))

    def test_a_snapshot_that_is_a_link_to_another_revision_isnt_the_revision(self):
        other = ("0" if self.rev[0] != "0" else "1") + self.rev[1:]
        for name, folder in (("old-name", self.old_folder), ("pinned-name", self.new_folder)):
            with self.subTest(name):
                shutil.rmtree(str(self.hub), True)
                self.snapshot(folder, other, "another revision\n")
                os.symlink(other, str(folder / "snapshots" / self.rev))      # the pinned name, another's folder
                r = self.run_moved("th-" + name)
                with self.assertRaises(B.CheckFailed) as cm:
                    r.clone_weights()
                self.assertEqual(str(cm.exception), "%s's pinned weights aren't in %s: `hayfind setup --models` "
                                                    "downloads them" % (self.key, self.hub))
                self.assertFalse(os.path.lexists(str(self.hub_of(r))))
                self.assertFalse(B.has_revision(str(folder), self.rev))

    def test_neither_name_holds_it(self):
        self.hub.mkdir()
        r = self.run_moved()
        with self.assertRaises(B.CheckFailed) as cm:
            r.clone_weights()
        self.assertIn("pinned weights aren't in %s" % self.hub, str(cm.exception))

    def test_a_model_without_an_old_name_never_looks_elsewhere(self):
        emb, _rr, repos = B.tier_models(str(PKG.parent), "small")
        self.assertIsNone(B.moved_from_of(str(PKG.parent), emb, repos[emb]["repo"]))
        self.snapshot(self.old_folder, repos[emb]["revision"], "another model's\n")
        r = self.run_in("th")
        with Looked() as looked:
            with self.assertRaises(B.CheckFailed):
                r.clone_weights()
        self.assertNotEqual(looked.under(self.hub), [])
        self.assertEqual(looked.under(self.old_folder), [])                  # the other name's folder never read


@needs_script
class TestTheFailureRecord(Temp):
    """A run that fails leaves OUT/result-failed.json, whatever its message names."""

    def run_failing(self, hub, **kw):
        write_data(self.tmp / "data")
        r = B.Run(run_args(self.tmp, hub=hub, **kw))
        with self.assertRaises(B.CheckFailed) as cm:
            r.run()
        failed = self.tmp / "out" / "result-failed.json"
        self.assertTrue(failed.is_file(), "no failure record")
        return r, str(cm.exception), json.loads(failed.read_text(encoding="utf-8")), failed.read_text("utf-8")

    def test_a_message_naming_a_home_folder_path(self):
        hub = USERS + "example/.cache/huggingface/hub"
        r, said, rec, text = self.run_failing(hub)
        self.assertEqual(said, "%s's pinned weights aren't in %s: `hayfind setup --models` downloads them"
                         % (r.embedder, hub))                                 # what it says is as before
        self.assertEqual(rec["failed"], "CheckFailed: %s's pinned weights aren't in hub: `hayfind setup --models` "
                                        "downloads them" % r.embedder)
        self.assertNotIn(USERS, text)
        self.assertEqual((rec["run"], rec["models"]["tier"], rec["script_sha256"]),
                         ("weights-check", "small", B.SCRIPT_SHA256))

    def test_a_message_naming_the_test_home(self):
        th = self.tmp / "th"
        r, said, rec, text = self.run_failing(str(th / "no-hub-here"))
        self.assertIn(str(th), said)
        self.assertEqual(rec["failed"], "CheckFailed: %s's pinned weights aren't in no-hub-here: `hayfind setup "
                                        "--models` downloads them" % r.embedder)
        for s in (str(th), os.path.realpath(str(th)), r.home):
            self.assertNotIn(s, text)

    def test_a_label_naming_a_path_still_leaves_a_record(self):
        r, said, rec, text = self.run_failing(str(self.tmp / "th" / "no-hub-here"),
                                              label=USERS + "example/runs/first")
        self.assertEqual(rec["run"], "first")
        self.assertNotIn(USERS, text)

    def test_the_refusal_check_stays(self):
        r = B.Run(run_args(self.tmp))
        result = {"run": "x", "failed": "CheckFailed: aren't in %sexample/hub" % USERS}
        with self.assertRaises(B.CheckFailed):
            r.finish(dict(result), "result-failed.json")                      # finish itself still refuses
        self.assertFalse((self.tmp / "out" / "result-failed.json").exists())

    def test_path_free(self):
        home = B.account_home()
        th = str(self.tmp / "a test home")
        places = [home, th, os.path.realpath(th)]
        cases = [
            ("[Errno 2] No such file or directory: '%s/work/ranks.json'" % th,
             "[Errno 2] No such file or directory: 'ranks.json'"),
            ("can't clone %s/.cache/huggingface/hub/models--a--b (Operation not supported): a test home must be "
             "on the same APFS volume" % home,
             "can't clone models--a--b (Operation not supported): a test home must be on the same APFS volume"),
            ("aren't in %s: run it" % home, "aren't in ~: run it"),
            ("aren't in %s/: run it" % home, "aren't in ~: run it"),
            ("at %sexample/x/y.txt and %sexample/" % (USERS, USERS), "at y.txt and example"),
            ("a/Users/example/z", "az"),
            ("in /opt/somewhere/hub, (/var/x/y)", "in hub, (y)"),
            ("the model process exited 1 (logs/model-process.log says why)",
             "the model process exited 1 (logs/model-process.log says why)"),
            ("en>es and es>en, 3/4 of them, ~/x, /", "en>es and es>en, 3/4 of them, ~/x, /"),
        ]
        for text, want in cases:
            with self.subTest(text=text[:40]):
                got = B.path_free(text, places)
                self.assertEqual(got, want)
                self.assertEqual(B.private_strings(json.dumps({"failed": got}), places), [])

    def test_path_free_cuts_a_place_its_own_cut_makes(self):
        th = str(self.tmp / "th-ab")
        text = "x%s/th-%sn/ab" % (self.tmp, USERS)       # the home folder path's cut leaves "ab" right after "th-"
        self.assertNotIn(th, text)
        got = B.path_free(text, [th])
        self.assertEqual(got, "xth-ab")
        self.assertEqual(B.private_strings(json.dumps({"failed": got}), [th]), [])


if __name__ == "__main__":
    unittest.main()
