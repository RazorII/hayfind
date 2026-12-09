"""_model_workdir_checks.py: every model loads in a fresh, empty working folder of its own, never in the folder the
process started in. test_s_model_workdir (/usr/bin/python3) and test_v_model_workdir (the venv) both run them.

What they hold the code to:
  * the embedder (with and without hayfind's own model class) and the reranker each ask their library to load from
    a folder made for that load in the state folder: empty, 0700, the process's own, named model-load-<pid>-...;
  * so a name a pinned configuration gives for the library to look for relative to the working folder (a
    tokenizer's or a module's folder, "org/name") finds nothing, wherever the process started, also where the
    refusal of other repositories is taken away (as for a spelling it doesn't know);
  * that refusal reads a module folder whose name starts with a dot and a configuration file named in another
    letter case too: a name or a class reference in one stops the load before the library is asked, so neither
    can load another repository from the cache at no pinned revision;
  * afterwards the process is back in the working folder it had, and the folder is gone, also when the load
    failed or the library wrote into it;
  * the library is still given the same absolute pinned folder: a model cache named by a relative path is taken
    against the folder the load starts in, as before;
  * a folder a killed load left (its process gone, or one named for a process id no process can have) is removed
    by the next load, and so is one named for this process that no load of this process is using (an earlier
    process's with the same id); a live process's, the one a load is using and any other entry stay;
  * with no state folder the load stops with an OSError before the library is asked, and nothing is made;
  * when the state folder is there but no load folder can be made in it (it can't be written to, a full disk, a
    read-only volume), the load runs in the spare folder (/var/empty) only if that is a folder that holds nothing
    and this account can't write to, and leaves it as it was; when it is writable, holds something or is missing,
    the error stands and the library isn't asked;
  * the way back is an open descriptor; when the working folder can't be opened, its path; when that can't be had
    either, the home folder.

The library and torch are stand-ins put in sys.modules for each case; the stand-in records where it was asked to
load, what that folder held and which of the names the pinned folder's configuration gives it could find there. No
model loads, and every folder and file here is invented. stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import stat
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

from _harness import SRC as _SRC, require_temp_home   # noqa: E402,F401  (puts the package on sys.path)

require_temp_home("_model_workdir_checks")

from hayfind import common as C    # noqa: E402
from hayfind import models as M    # noqa: E402
from hayfind import voyage_model   # noqa: E402

NAMED = ("invented/tok", "invented/helper")
NAME_KEYS = ("tokenizer_name_or_path", "processor_name")


def _names_in(folder):
    """The names a configuration in `folder` gives for the library to load by name, read the library's way: every
    JSON file at any depth, dot folders included, its name in any letter case."""
    out = []
    for dirpath, dirnames, filenames in os.walk(folder):
        for f in filenames:
            if not f.lower().endswith(".json"):
                continue
            try:
                with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                    doc = json.load(fh)
            except (OSError, ValueError):
                continue
            if isinstance(doc, dict):
                out += [doc[k] for k in NAME_KEYS if isinstance(doc.get(k), str)]
    return sorted(set(out))


class _OwnClass(object):
    """Stands in for voyage_model.model_class(): what from_pretrained builds passes the own-class check (a head 2048
    wide, no causal attention layer)."""

    @classmethod
    def from_pretrained(cls, name, **kw):
        m = cls()
        m.linear = types.SimpleNamespace(out_features=2048)
        m.model = types.SimpleNamespace(layers=[types.SimpleNamespace(self_attn=types.SimpleNamespace(
            is_causal=False))])
        return m


class _Loaded(object):
    max_seq_length = 8192
    tokenizer = None
    inner = None

    def __getitem__(self, i):
        return types.SimpleNamespace() if self.inner is None else types.SimpleNamespace(auto_model=self.inner)


def _stand_ins(seen, behaviour):
    """sentence_transformers (with its models.Normalize) and torch, as modules for sys.modules. Each load records
    the working folder it ran in (by device and inode, and as the load folder in the state folder that is it), what
    that folder held, its mode and owner, and whether each configured name is a folder there."""
    st = types.ModuleType("sentence_transformers")
    stm = types.ModuleType("sentence_transformers.models")

    class Normalize(object):
        def __init__(self, *args, **kw):
            pass

    def make(kind):
        def load(name, **kw):
            seen.append({"kind": kind, "name": name, "kw": kw})      # asked: recorded before anything can fail
            here = os.stat(".")
            state = str(C.HOME)
            mine = [os.path.join(state, n) for n in os.listdir(state) if n.startswith("model-load-")]
            mine = [p for p in mine if (os.stat(p).st_dev, os.stat(p).st_ino) == (here.st_dev, here.st_ino)]
            seen[-1].update({"id": (here.st_dev, here.st_ino), "folder": mine[0] if len(mine) == 1 else None,
                             "listing": sorted(os.listdir(".")), "mode": stat.S_IMODE(here.st_mode),
                             "uid": here.st_uid, "found": dict((n, os.path.isdir(n)) for n in _names_in(name))})
            if behaviour.get("sweep"):                          # a sweep while this load runs
                M._sweep_load_folders(state)
                seen[-1]["kept"] = bool(seen[-1]["folder"]) and os.path.isdir(seen[-1]["folder"])
            if behaviour.get("write"):
                with open("left-by-the-library.txt", "w") as f:
                    f.write("invented\n")
            if behaviour.get("fail"):
                raise RuntimeError("an invented failure inside the library")
            return _Loaded()
        return load

    class Transformer(object):
        pass

    def with_module_classes(name, module_classes, **kw):
        got = st.SentenceTransformer(name, **dict(kw, module_classes=module_classes))
        for cls in module_classes.values():
            got.inner = cls.__new__(cls)._load_model(name, "feature-extraction", None, "torch", False,
                                                     **dict(kw.get("model_kwargs") or {}))
        return got

    stm.Normalize, stm.Transformer = Normalize, Transformer
    st.models = stm
    st.SentenceTransformer, st.CrossEncoder = make("embedder"), make("reranker")
    st.SentenceTransformer._load_with_module_classes = with_module_classes
    torch = types.ModuleType("torch")
    torch.bfloat16, torch.float16 = "bfloat16-stand-in", "float16-stand-in"
    torch.backends = types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: False))
    return {"sentence_transformers": st, "sentence_transformers.models": stm, "torch": torch}


def _ident(path):
    s = os.stat(path)
    return (s.st_dev, s.st_ino)


class ModelWorkdirChecks(object):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-mw-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.hub = os.path.join(self.tmp, "hub")
        self.here = os.path.join(self.tmp, "here")          # the folder the process started in
        self.state = os.path.join(self.tmp, "state")        # the state folder setup made
        os.makedirs(self.hub)
        os.makedirs(self.here)
        os.mkdir(self.state, 0o700)
        self.seen, self.behaviour = [], {}
        env = mock.patch.dict(os.environ, {"HF_HUB_CACHE": self.hub})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HF_HOME", None)
        os.environ.pop("HAYFIND_FAKE_MODELS", None)    # the real loaders, on stand-in libraries only
        for p in (mock.patch.dict(sys.modules, _stand_ins(self.seen, self.behaviour)),
                  mock.patch.object(C, "FAKE_MODELS", False), mock.patch.object(C, "HOME", Path(self.state)),
                  mock.patch.object(voyage_model, "model_class", lambda: _OwnClass)):
            p.start()
            self.addCleanup(p.stop)
        voyage_model.transformer_module.cache_clear()   # built on this case's stand-in Transformer
        self.addCleanup(voyage_model.transformer_module.cache_clear)
        self.assertFalse(M.fake_models())
        self.home = os.path.realpath(os.path.expanduser("~"))   # the test's own HOME (require_temp_home)
        old = os.open(".", os.O_RDONLY)
        self.addCleanup(os.close, old)
        self.addCleanup(os.fchdir, old)
        os.chdir(self.here)

    # ---------------------------------------------------------------- helpers

    def snapshot(self, repo, rev):
        d = os.path.join(self.hub, "models--" + repo.replace("/", "--"), "snapshots", rev)
        os.makedirs(d)
        self.write(d, "modules.json", [{"idx": 0, "name": "0", "path": "", "type": "pinned"}])
        self.write(d, "config.json", {"model_type": "qwen3"})
        return d

    def write(self, snap, rel, obj):
        path = os.path.join(snap, *rel.split("/"))
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            json.dump(obj, f)
        return path

    def plant(self, where):
        """Folders named like each configured name in `where`, as a planted copy would be."""
        for n in NAMED:
            d = os.path.join(where, *n.split("/"))
            os.makedirs(d)
            self.write(d, "tokenizer_config.json", {"planted": True})

    def loaders(self):
        """(name, key, row, load) for the embedder with hayfind's own model class, one without, and the reranker."""
        rc = next(k for k, r in sorted(M.MODELS.items()) if r.get("own_class"))
        plain = "f2llm-v2-0.6b"
        rr = sorted(M.RERANKERS)[0]
        return (("own-class embedder", rc, M.MODELS[rc], M.Embedder),
                ("embedder", plain, M.MODELS[plain], M.Embedder),
                ("reranker", rr, M.RERANKERS[rr], M.Reranker))

    def fresh(self):
        shutil.rmtree(self.hub)
        os.makedirs(self.hub)
        del self.seen[:]

    def load_folders(self):
        return sorted(n for n in os.listdir(self.state) if n.startswith("model-load-"))

    # ---------------------------------------------------------------- cases

    def test_each_loader_runs_in_a_fresh_empty_private_folder_in_the_state_folder(self):
        for what, key, row, load in self.loaders():
            with self.subTest(loader=what):
                self.fresh()
                snap = self.snapshot(row["id"], row["rev"])
                load(key)
                self.assertEqual(len(self.seen), 1, self.seen)
                got = self.seen[0]
                self.assertIsNotNone(got["folder"], "the library ran outside a load folder of the state folder")
                self.assertEqual(os.path.dirname(got["folder"]), self.state)
                self.assertTrue(os.path.basename(got["folder"]).startswith("model-load-%d-" % os.getpid()), got)
                self.assertEqual(got["listing"], [])
                self.assertEqual(got["mode"], 0o700)
                self.assertEqual(got["uid"], os.getuid())
                self.assertNotEqual(got["id"], _ident(self.here))
                self.assertNotEqual(got["id"], _ident(self.home))
                self.assertEqual(got["name"], snap)                       # the same absolute pinned folder
                self.assertEqual(got["kw"].get("revision"), row["rev"])
                self.assertIs(got["kw"].get("local_files_only"), True)

    def test_the_working_folder_comes_back_and_the_load_folder_is_gone(self):
        for what, key, row, load in self.loaders():
            for write in (False, True):
                with self.subTest(loader=what, library_wrote_into_it=write):
                    self.fresh()
                    self.behaviour["write"] = write
                    self.snapshot(row["id"], row["rev"])
                    load(key)
                    self.assertEqual(_ident("."), _ident(self.here))
                    self.assertFalse(os.path.exists(self.seen[0]["folder"]))
                    self.assertEqual(self.load_folders(), [])

    def test_a_failed_load_comes_back_and_removes_its_folder_too(self):
        self.behaviour.update(fail=True, write=True)
        for what, key, row, load in self.loaders():
            with self.subTest(loader=what):
                self.fresh()
                self.snapshot(row["id"], row["rev"])
                with self.assertRaises(RuntimeError):
                    load(key)
                self.assertEqual(_ident("."), _ident(self.here))
                self.assertFalse(os.path.exists(self.seen[0]["folder"]))
                self.assertEqual(self.load_folders(), [])

    # (file in the pinned folder, its content): each gives a name the library looks for relative to the working
    # folder first, then in the cache at no pinned revision, in a module folder whose name starts with a dot or a
    # file named in another letter case (which a case-insensitive volume finds)
    UNUSUAL = (
        (".m/sentence_bert_config.json", {"tokenizer_name_or_path": NAMED[0]}),
        (".m/0_CLIPModel/sentence_bert_config.json", {"processor_name": NAMED[1]}),
        ("sentence_bert_Config.json", {"tokenizer_name_or_path": NAMED[0]}),
        ("0_Transformer/Sentence_Bert_Config.JSON", {"tokenizer_name_or_path": NAMED[1]}),
    )
    # the same places, each naming code in another repository by a class reference
    XREF = "invented/helper--helper_mod.Thing"
    UNUSUAL_XREF = (
        (".m/config.json", {"auto_map": {"AutoModel": XREF}}),
        (".hidden/1_Pooling/config.json", {"auto_map": {"AutoConfig": XREF}}),
        ("1_Pooling/Config.JSON", {"auto_map": {"AutoConfig": XREF}}),
        ("TOKENIZER_CONFIG.json", {"auto_map": {"AutoTokenizer": [XREF, None]}}),
    )

    def test_a_dot_folder_or_a_file_named_in_another_letter_case_is_read_and_refused(self):
        for what, key, row, load in self.loaders():
            for rel, obj in self.UNUSUAL + self.UNUSUAL_XREF:
                with self.subTest(loader=what, file=rel):
                    self.fresh()
                    snap = self.snapshot(row["id"], row["rev"])
                    path = self.write(snap, rel, obj)
                    with self.assertRaises(ValueError) as cm:
                        load(key)
                    self.assertIn(path, str(cm.exception))
                    self.assertIn("only the pinned repository's own code loads", str(cm.exception))
                    self.assertEqual(self.seen, [])                # refused before the library is asked
                    self.assertEqual(self.load_folders(), [])
                    self.assertEqual(_ident("."), _ident(self.here))

    def test_a_name_a_pinned_configuration_gives_finds_nothing_where_the_process_started(self):
        # the refusal taken away, as for a spelling it doesn't know: the working folder still finds nothing
        p = mock.patch.object(M, "_refuse_other_repositories", lambda snap: None)
        p.start()
        self.addCleanup(p.stop)
        self.plant(self.here)
        self.plant(self.home)
        self.addCleanup(shutil.rmtree, os.path.join(self.home, "invented"), True)
        for start in (self.here, self.home):
            for what, key, row, load in self.loaders():
                for rel, obj in self.UNUSUAL:
                    with self.subTest(started_in=start, loader=what, file=rel):
                        self.fresh()
                        os.chdir(start)
                        snap = self.snapshot(row["id"], row["rev"])
                        self.write(snap, rel, obj)
                        self.assertTrue(all(os.path.isdir(n) for n in NAMED))   # planted where it started
                        load(key)                                              # the library is asked
                        self.assertEqual(len(self.seen), 1, self.seen)
                        found = self.seen[0]["found"]
                        self.assertEqual(sorted(found), [obj[k] for k in NAME_KEYS if k in obj])
                        self.assertFalse(any(found.values()), found)
                        self.assertEqual(_ident("."), _ident(start))

    def test_a_relative_model_cache_is_taken_against_the_folder_the_load_starts_in(self):
        key = "f2llm-v2-0.6b"
        row = M.MODELS[key]
        rel = "rel-hub"
        d = os.path.join(self.here, rel, "models--" + row["id"].replace("/", "--"), "snapshots", row["rev"])
        os.makedirs(d)
        self.write(d, "modules.json", [{"idx": 0, "name": "0", "path": "", "type": "pinned"}])
        with mock.patch.dict(os.environ, {"HF_HUB_CACHE": rel}):
            M.Embedder(key)
        got = self.seen[0]
        self.assertTrue(os.path.isabs(got["name"]), got["name"])
        self.assertEqual(_ident(got["name"]), _ident(d))
        self.assertEqual(got["name"], os.path.join(self.here, rel, "models--" + row["id"].replace("/", "--"),
                                                   "snapshots", row["rev"]))

    def test_a_folder_a_killed_load_left_is_removed_by_the_next_load(self):
        gone, live, own = 4000001, 4000002, os.getpid()
        keep = ["model-load-%d-live" % live, "other-folder", "model-loader-x"]
        # gone's, and one named for this process that no load of this one is using (an earlier process's)
        for n in ["model-load-%d-gone" % gone, "model-load-%d-own" % own] + keep:
            os.mkdir(os.path.join(self.state, n), 0o700)
        with open(os.path.join(self.state, "model-load-%d-gone" % gone, "left.txt"), "w") as f:
            f.write("invented\n")
        with open(os.path.join(self.state, "model-load-%d-file" % gone), "w") as f:
            f.write("invented\n")
        keep.append("model-load-%d-file" % gone)
        key = "f2llm-v2-0.6b"
        row = M.MODELS[key]
        self.snapshot(row["id"], row["rev"])
        with mock.patch.object(M, "_pid_alive", side_effect=lambda pid: pid == live):
            M.Embedder(key)
        self.assertEqual(sorted(os.listdir(self.state)), sorted(keep))

    def test_a_folder_named_for_a_process_id_no_process_can_have_is_removed_and_the_load_goes_on(self):
        for n in ("model-load-%d-huge" % 10 ** 20, "model-load-0-zero", "model-load-%d-big" % 2 ** 63):
            os.mkdir(os.path.join(self.state, n), 0o700)
        key = "f2llm-v2-0.6b"
        row = M.MODELS[key]
        self.snapshot(row["id"], row["rev"])
        M.Embedder(key)
        self.assertEqual(len(self.seen), 1, self.seen)
        self.assertEqual(self.load_folders(), [])

    def test_a_sweep_while_a_load_runs_keeps_that_load_s_folder(self):
        self.behaviour["sweep"] = True
        for what, key, row, load in self.loaders():
            with self.subTest(loader=what):
                self.fresh()
                self.snapshot(row["id"], row["rev"])
                load(key)
                self.assertTrue(self.seen[0]["kept"], self.seen)
                self.assertEqual(self.load_folders(), [])

    def test_a_state_folder_nothing_can_be_made_in_still_loads_in_an_empty_folder(self):
        os.chmod(self.state, 0o500)                         # as a full disk would: no load folder can be made
        self.addCleanup(os.chmod, self.state, 0o700)
        for what, key, row, load in self.loaders():
            with self.subTest(loader=what):
                self.fresh()
                self.snapshot(row["id"], row["rev"])
                load(key)
                got = self.seen[0]
                self.assertEqual(got["id"], _ident("/var/empty"))
                self.assertEqual(got["listing"], [])
                self.assertEqual(_ident("."), _ident(self.here))
                self.assertEqual(os.listdir(self.state), [])

    def test_a_full_disk_or_a_read_only_volume_also_loads_in_the_empty_folder(self):
        for code in (errno.ENOSPC, errno.EROFS):
            for what, key, row, load in self.loaders():
                with self.subTest(error=errno.errorcode[code], loader=what):
                    self.fresh()
                    self.snapshot(row["id"], row["rev"])
                    with mock.patch.object(M.tempfile, "mkdtemp", side_effect=OSError(code, os.strerror(code))):
                        load(key)
                    got = self.seen[0]
                    self.assertEqual(got["id"], _ident("/var/empty"))
                    self.assertEqual(got["listing"], [])
                    self.assertEqual(_ident("."), _ident(self.here))
                    self.assertEqual(M._IN_USE, set())
                    self.assertEqual(self.load_folders(), [])

    def test_only_an_empty_folder_this_account_cant_write_to_is_used_and_it_is_left_as_it_was(self):
        os.chmod(self.state, 0o500)                         # no load folder can be made
        self.addCleanup(os.chmod, self.state, 0o700)
        writable = os.path.join(self.tmp, "spare-writable")
        os.mkdir(writable, 0o700)
        holding = os.path.join(self.tmp, "spare-holding")   # holds a folder named like a configured name
        os.makedirs(os.path.join(holding, *NAMED[0].split("/")))
        os.chmod(holding, 0o500)
        self.addCleanup(os.chmod, holding, 0o700)
        good = os.path.join(self.tmp, "spare-good")
        os.mkdir(good, 0o500)
        self.addCleanup(os.chmod, good, 0o700)
        for spare in (writable, holding, os.path.join(self.tmp, "spare-missing")):
            for what, key, row, load in self.loaders():
                with self.subTest(spare=os.path.basename(spare), loader=what):
                    self.fresh()
                    self.snapshot(row["id"], row["rev"])
                    with mock.patch.object(M, "SPARE_FOLDER", spare):
                        with self.assertRaises(PermissionError):
                            load(key)
                    self.assertEqual(self.seen, [])                # the library isn't asked
                    self.assertEqual(_ident("."), _ident(self.here))
                    self.assertEqual(os.listdir(self.state), [])
        self.behaviour["fail"] = True                        # a failed load leaves the spare folder too
        for what, key, row, load in self.loaders():
            with self.subTest(spare="spare-good", loader=what):
                self.fresh()
                self.snapshot(row["id"], row["rev"])
                with mock.patch.object(M, "SPARE_FOLDER", good):
                    with self.assertRaises(RuntimeError):
                        load(key)
                self.assertTrue(os.path.isdir(good))
                self.assertEqual(os.listdir(good), [])
                self.assertEqual(self.seen[0]["id"], _ident(good))
                self.assertEqual(self.seen[0]["listing"], [])
                self.assertEqual(_ident("."), _ident(self.here))

    def test_without_a_state_folder_the_load_stops_before_the_library_is_asked(self):
        missing = os.path.join(self.tmp, "no-state")
        key = "f2llm-v2-0.6b"
        row = M.MODELS[key]
        self.snapshot(row["id"], row["rev"])
        rr = sorted(M.RERANKERS)[0]
        self.snapshot(M.RERANKERS[rr]["id"], M.RERANKERS[rr]["rev"])
        with mock.patch.object(C, "HOME", Path(missing)):
            with self.assertRaises(OSError):
                M.Embedder(key)
            with self.assertRaises(OSError):
                M.Reranker(rr)
        self.assertEqual(self.seen, [])
        self.assertFalse(os.path.exists(missing))
        self.assertEqual(_ident("."), _ident(self.here))

    def test_the_way_back_is_the_path_or_the_home_folder_when_the_folder_cant_be_opened(self):
        key = "f2llm-v2-0.6b"
        row = M.MODELS[key]
        self.snapshot(row["id"], row["rev"])
        real_open = os.open

        def no_dot(path, *args, **kw):
            if path == ".":
                raise PermissionError(13, "invented refusal", path)
            return real_open(path, *args, **kw)

        with mock.patch.object(os, "open", side_effect=no_dot):
            M.Embedder(key)
        self.assertEqual(_ident("."), _ident(self.here))
        self.assertIsNotNone(self.seen[-1]["folder"])
        with mock.patch.object(os, "open", side_effect=no_dot), \
                mock.patch.object(os, "getcwd", side_effect=FileNotFoundError(2, "invented: gone")):
            M.Embedder(key)
        self.assertEqual(_ident("."), _ident(self.home))
        self.assertIsNotNone(self.seen[-1]["folder"])
        self.assertEqual(self.load_folders(), [])
