"""_model_folder_checks.py: the model loaders read the pinned revision's own folder in the model cache, never a
folder named like the model's repository in the working folder. test_s_model_folders (/usr/bin/python3) and
test_v_model_folders (the venv) both run them.

What they hold the code to:
  * the embedder and the reranker hand their library the absolute folder models.snapshot_dir names for the
    pinned revision (the folder weights_present checks), with that revision and local files only;
  * a folder named like the repository ("org/name") in the working folder is never what loads, from any working
    folder: for an embedder, one that loads with hayfind's own model class, a space recorded under an older
    repository name, and the reranker;
  * no load runs a model repository's own code: every loader passes trust_remote_code False for every model;
    the one row with own_class (voyage-4-nano) loads through sentence-transformers' module_classes with
    voyage_model's Transformer module, which builds voyage_model.model_class() (with the torch backend and no
    adapter only: another stops with a ValueError before anything is built), and no other row does; a load
    that ends with another class, a head of another width or a causal attention layer stops with a RuntimeError,
    and so does any load during which a transformers_modules module appeared;
  * sanity() fails vectors whose width isn't the lock's, even when the row's dim is;
  * a revision the cache doesn't hold stops the load with an OSError naming the folder, before the library is
    asked, whatever folder of that name the working folder holds;
  * a pinned folder whose configuration names code in another repository ("org/name--module.Class", which the
    library would look for as a folder relative to the working folder) stops the load with a ValueError naming
    the file, before the library is asked, for every loader: an auto_map in the model's, the tokenizer's or a
    module folder's configuration, or a module type in modules.json or a module's own configuration;
  * so does one whose configuration names another repository or folder for the library to load by name: a
    module's tokenizer_name_or_path or processor_name, an adapter's base_model_name_or_path, or any other key
    ending in _name_or_path, at any depth;
  * code in the pinned repository itself (a reference without "--") and look-alike values elsewhere still load,
    and so do the bookkeeping keys _name_or_path and name_or_path, and a name key set to null.

The library and torch are stand-ins put in sys.modules for each case: the stand-in resolves a name the way the
library does (a folder of that name first, a relative one against the working folder; else the cache's snapshot
of the revision) and records what it was asked and what it read. No model loads, and every folder and file here
is invented. stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import types
from unittest import mock

from _harness import SRC as _SRC, require_temp_home   # noqa: E402,F401  (puts the package on sys.path)

require_temp_home("_model_folder_checks")

from hayfind import common as C    # noqa: E402
from hayfind import models as M    # noqa: E402
from hayfind import voyage_model   # noqa: E402

PLANTED_CODE = "transformers_modules.invented.modeling_x"


class _OwnClass(object):
    """Stands in for voyage_model.model_class(): from_pretrained builds one (or `builds`, another class) with a head
    `width` wide whose layers' attention is causal or not. A case changes these on its own subclass."""

    builds, width, causal = None, 2048, False

    @classmethod
    def from_pretrained(cls, name, **kw):
        m = (cls.builds or cls)()
        m.name, m.kw = name, kw
        m.linear = types.SimpleNamespace(out_features=cls.width)
        m.model = types.SimpleNamespace(layers=[types.SimpleNamespace(self_attn=types.SimpleNamespace(
            is_causal=cls.causal if i else False)) for i in range(3)])
        return m


class _Matrix(object):
    """The little of a numpy matrix that sanity() uses: @, .T, .shape, a row by index (with argmax), iteration."""

    def __init__(self, rows):
        self.rows = [list(r) for r in rows]

    @property
    def shape(self):
        return (len(self.rows), len(self.rows[0]) if self.rows else 0)

    @property
    def T(self):
        return _Matrix(zip(*self.rows))

    def __matmul__(self, other):
        cols = other.T.rows
        return _Matrix([[sum(a * b for a, b in zip(r, c)) for c in cols] for r in self.rows])

    def __getitem__(self, i):
        row = list(self.rows[i])
        return types.SimpleNamespace(argmax=lambda: max(range(len(row)), key=row.__getitem__))

    def __iter__(self):
        return iter(self.rows)


class _Loaded(object):
    """What the stand-in library returns: the name it was given, its keywords, and the folder it read."""

    max_seq_length = 8192
    tokenizer = None

    def __init__(self, kind, name, kw):
        self.kind, self.name, self.kw, self.inner = kind, name, kw, None
        if os.path.isdir(name):                          # a folder of that name, relative to the working folder
            self.source = os.path.realpath(name)
        else:                                            # else the cache's snapshot of the revision, offline
            snap = os.path.join(M.hub_cache(), "models--" + name.replace("/", "--"), "snapshots",
                                kw.get("revision") or "main")
            if not os.path.isdir(snap):
                raise OSError("%s isn't in the cache" % name)
            self.source = os.path.realpath(snap)

    def __getitem__(self, i):
        return types.SimpleNamespace() if self.inner is None else types.SimpleNamespace(auto_model=self.inner)


def _stand_ins(calls, plant):
    """sentence_transformers (with its models.Normalize and models.Transformer, and SentenceTransformer's
    _load_with_module_classes) and torch, as modules for sys.modules. Each load puts the module names in `plant`
    into sys.modules, as a library importing a repository's code would. The hook records its module_classes among
    the keywords and builds each class's model the way sentence-transformers does, through its _load_model."""
    st = types.ModuleType("sentence_transformers")
    stm = types.ModuleType("sentence_transformers.models")

    class Normalize(object):
        def __init__(self, *args, **kw):
            pass

    class Transformer(object):
        pass

    def make(kind):
        def load(name, **kw):
            calls.append((kind, name, kw))
            for n in plant:
                sys.modules[n] = types.ModuleType(n)
            got = _Loaded(kind, name, kw)
            calls[-1] = (kind, name, kw, got.source)
            return got
        return load

    def with_module_classes(name, module_classes, **kw):
        got = st.SentenceTransformer(name, **dict(kw, module_classes=module_classes))
        for cls in module_classes.values():
            got.inner = cls.__new__(cls)._load_model(name, "feature-extraction", "config-stand-in", "torch", False,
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


class ModelFolderChecks(object):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-mf-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.hub = os.path.join(self.tmp, "hub")
        self.here = os.path.join(self.tmp, "here")
        os.makedirs(self.hub)
        os.makedirs(self.here)
        self.calls, self.planted_code = [], []
        self.own = type("OwnClass", (_OwnClass,), {})
        env = mock.patch.dict(os.environ, {"HF_HUB_CACHE": self.hub})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HF_HOME", None)
        os.environ.pop("HAYFIND_FAKE_MODELS", None)    # the real loaders, on stand-in libraries only
        for p in (mock.patch.dict(sys.modules, _stand_ins(self.calls, self.planted_code)),
                  mock.patch.object(C, "FAKE_MODELS", False),
                  mock.patch.object(voyage_model, "model_class", lambda: self.own)):
            p.start()
            self.addCleanup(p.stop)
        voyage_model.transformer_module.cache_clear()   # built on this case's stand-in Transformer
        self.addCleanup(voyage_model.transformer_module.cache_clear)
        self.assertFalse(M.fake_models())
        old = os.getcwd()
        os.chdir(self.here)
        self.addCleanup(os.chdir, old)

    # ---------------------------------------------------------------- helpers

    def snapshot(self, repo, rev):
        d = os.path.join(self.hub, "models--" + repo.replace("/", "--"), "snapshots", rev)
        os.makedirs(d)
        with open(os.path.join(d, "modules.json"), "w") as f:
            json.dump([{"idx": 0, "name": "0", "path": "", "type": "pinned"}], f)
        return os.path.realpath(d)

    def plant(self, repo, where=None):
        """A folder named like the repository, in the working folder (or `where`), holding an invented file."""
        d = os.path.join(where or self.here, *repo.split("/"))
        os.makedirs(d)
        with open(os.path.join(d, "modules.json"), "w") as f:
            json.dump([{"idx": 0, "name": "0", "path": "", "type": "planted"}], f)
        return os.path.realpath(d)

    def only_call(self, kind):
        got = [c for c in self.calls if c[0] == kind]
        self.assertEqual(len(got), 1, self.calls)
        return got[0]

    def assert_pinned(self, call, folder, rev, planted):
        kind, name, kw, source = call
        self.assertTrue(os.path.isabs(name), "the loader was given %r, not an absolute folder" % name)
        self.assertEqual(os.path.realpath(name), folder)
        self.assertEqual(source, folder)
        self.assertNotEqual(source, planted)
        self.assertEqual(kw.get("revision"), rev)
        self.assertIs(kw.get("local_files_only"), True)

    # ---------------------------------------------------------------- cases

    def test_the_embedder_loads_the_pinned_folder_not_one_named_like_it_here(self):
        key = "f2llm-v2-0.6b"
        row = M.MODELS[key]
        snap = self.snapshot(row["id"], row["rev"])
        planted = self.plant(row["id"])
        self.assertEqual(os.path.realpath(str(M.snapshot_dir(key))), snap)
        emb = M.Embedder(key)
        self.assert_pinned(self.only_call("embedder"), snap, row["rev"], planted)
        self.assertIs(self.only_call("embedder")[2].get("trust_remote_code"), False)
        self.assertEqual(emb.max_tokens, min(int(M.lock_row(key)["max_tokens"]), _Loaded.max_seq_length))

    def test_the_working_folder_never_changes_what_loads(self):
        key = "f2llm-v2-0.6b"
        row = M.MODELS[key]
        snap = self.snapshot(row["id"], row["rev"])
        other = os.path.join(self.tmp, "elsewhere")
        os.makedirs(other)
        self.plant(row["id"], other)
        names = set()
        for where in (self.here, other, self.tmp):
            os.chdir(where)
            M.Embedder(key)
            names.add(self.calls[-1][1])
            self.assertEqual(self.calls[-1][3], snap, where)
        self.assertEqual(len(names), 1, names)

    def test_the_own_class_embedder_loads_the_pinned_folder_with_hayfinds_class(self):
        self.assertEqual([k for k, r in sorted(M.MODELS.items()) if r.get("own_class")], ["voyage-4-nano"])
        key = "voyage-4-nano"
        row = M.MODELS[key]
        snap = self.snapshot(row["id"], row["rev"])
        planted = self.plant(row["id"])
        emb = M.Embedder(key)
        call = self.only_call("embedder")
        self.assert_pinned(call, snap, row["rev"], planted)
        self.assertIs(call[2].get("trust_remote_code"), False)
        classes = call[2].get("module_classes")
        self.assertEqual(classes, {"sentence_transformers.models.Transformer": voyage_model.transformer_module()})
        self.assertEqual(voyage_model.MODULE_TYPE, "sentence_transformers.models.Transformer")
        self.assertTrue(issubclass(classes[voyage_model.MODULE_TYPE], sys.modules["sentence_transformers.models"]
                                   .Transformer))
        inner = emb.model[0].auto_model
        self.assertIs(type(inner), self.own, "built by voyage_model.model_class()")
        self.assertEqual((inner.name, inner.kw), (call[1], {"config": "config-stand-in",
                                                            "dtype": call[2]["model_kwargs"]["dtype"]}))
        self.assertEqual(emb.dim, 2048)

    def test_only_the_own_class_row_gets_module_classes(self):
        for key in [k for k in sorted(M.MODELS) if not M.MODELS[k].get("own_class")]:
            with self.subTest(key=key):
                shutil.rmtree(self.hub)
                os.makedirs(self.hub)
                del self.calls[:]
                row = M.MODELS[key]
                self.snapshot(row["id"], row["rev"])
                M.Embedder(key)
                call = self.only_call("embedder")
                self.assertNotIn("module_classes", call[2])
                self.assertIs(call[2].get("trust_remote_code"), False)

    def test_no_model_loads_with_its_repositorys_code(self):
        rows = [(k, M.MODELS[k], M.Embedder, "embedder") for k in sorted(M.MODELS)]
        rows += [(k, M.RERANKERS[k], M.Reranker, "reranker") for k in sorted(M.RERANKERS)]
        for key, row, load, kind in rows:
            with self.subTest(key=key):
                self.assertNotIn("remote_code", row)
                shutil.rmtree(self.hub)
                os.makedirs(self.hub)
                del self.calls[:]
                self.snapshot(row["id"], row["rev"])
                load(key)
                self.assertIs(self.only_call(kind)[2].get("trust_remote_code"), False)

    def test_a_load_that_ends_without_hayfinds_class_stops(self):
        row = M.MODELS["voyage-4-nano"]
        self.snapshot(row["id"], row["rev"])

        class Plain(object):
            pass

        for what, attrs in (("another class", {"builds": Plain}), ("another width", {"width": 1024}),
                            ("a causal layer", {"causal": True})):
            with self.subTest(case=what):
                self.own = type("OwnClass", (_OwnClass,), attrs)
                with self.assertRaises(RuntimeError):
                    M.Embedder("voyage-4-nano")
        self.own = type("OwnClass", (_OwnClass,), {})
        M.Embedder("voyage-4-nano")                       # and the class itself loads

    def test_a_load_that_ends_with_a_subclass_of_hayfinds_class_stops(self):
        """Hayfind's class itself, not one derived from it: a load whose model is a subclass of
        voyage_model.model_class() stops with a RuntimeError naming that subclass."""
        row = M.MODELS["voyage-4-nano"]
        self.snapshot(row["id"], row["rev"])
        own = type("OwnClass", (_OwnClass,), {})
        own.builds = type("Derived", (own,), {"builds": None})
        self.own = own
        with self.assertRaises(RuntimeError) as cm:
            M.Embedder("voyage-4-nano")
        self.assertTrue(issubclass(own.builds, own))
        self.assertEqual(cm.exception.args[0], "%s.%s" % (own.builds.__module__, own.builds.__qualname__))

    def test_hayfinds_module_refuses_another_backend_or_an_adapter_before_it_builds(self):
        built = []

        class Counted(_OwnClass):
            @classmethod
            def from_pretrained(cls, name, **kw):
                built.append(name)
                return super(Counted, cls).from_pretrained(name, **kw)

        self.own = Counted
        module = voyage_model.transformer_module()
        for backend, adapter in (("onnx", False), ("openvino", False), ("torch", True), ("onnx", True)):
            with self.subTest(backend=backend, adapter=adapter):
                with self.assertRaises(ValueError):
                    module.__new__(module)._load_model("folder", "feature-extraction", "config-stand-in", backend,
                                                       adapter, dtype="dtype-stand-in")
        self.assertEqual(built, [], "a refused load built a model")
        got = module.__new__(module)._load_model("folder", "feature-extraction", "config-stand-in", "torch", False,
                                                 dtype="dtype-stand-in")
        self.assertIs(type(got), Counted)
        self.assertEqual(built, ["folder"])
        self.assertEqual((got.name, got.kw), ("folder", {"config": "config-stand-in", "dtype": "dtype-stand-in"}))

    def test_repository_code_imported_during_a_load_stops_it(self):
        for what, key, row, load in self.loaders():
            with self.subTest(loader=what):
                shutil.rmtree(self.hub)
                os.makedirs(self.hub)
                self.snapshot(row["id"], row["rev"])
                self.planted_code[:] = [PLANTED_CODE]
                try:
                    with self.assertRaises(RuntimeError) as cm:
                        load(key)
                    self.assertIn(PLANTED_CODE, str(cm.exception))
                finally:
                    self.planted_code[:] = []
                    sys.modules.pop(PLANTED_CODE, None)
                load(key)                                     # nothing planted: it loads

    def test_sanity_fails_vectors_of_another_width_than_the_locks(self):
        key = "voyage-4-nano"
        want = M.lock_row(key)
        n = len(M.SANITY_Q)

        def vectors(width):
            return _Matrix([[1.0 if j == i else 0.0 for j in range(width)] for i in range(n)])

        for width, ok in ((int(want["dim"]), True), (1024, False)):
            with self.subTest(width=width):
                emb = types.SimpleNamespace(key=key, dim=int(M.MODELS[key]["dim"]), max_tokens=want["max_tokens"],
                                            encode_queries=lambda texts, w=width: vectors(w),
                                            encode_docs=lambda texts, w=width: vectors(w))
                self.assertIs(M.sanity(emb)[0], ok)

    def test_a_recorded_space_loads_its_own_locks_folder(self):
        key = next(k for k, r in sorted(M.MODELS.items()) if r.get("moved_from"))
        row = M.MODELS[key]
        lock = dict(M.lock_for(key, "bfloat16"), model=row["moved_from"], dim=int(row["dim"]), dtype="bfloat16")
        space = M.Space(key, lock, "bfloat16")
        snap = self.snapshot(row["moved_from"], row["rev"])
        self.snapshot(row["id"], row["rev"])            # today's repository is there too, and isn't the space's
        planted = self.plant(row["moved_from"])
        M.Embedder(space)
        self.assert_pinned(self.only_call("embedder"), snap, row["rev"], planted)

    def test_the_reranker_loads_the_pinned_folder_not_one_named_like_it_here(self):
        key = sorted(M.RERANKERS)[0]
        row = M.RERANKERS[key]
        snap = self.snapshot(row["id"], row["rev"])
        planted = self.plant(row["id"])
        M.Reranker(key)
        call = self.only_call("reranker")
        self.assert_pinned(call, snap, row["rev"], planted)
        self.assertIs(call[2].get("trust_remote_code"), False)
        self.assertNotIn("module_classes", call[2])

    def test_a_revision_the_cache_lacks_stops_the_load_before_the_library_is_asked(self):
        key = "f2llm-v2-0.6b"
        row = M.MODELS[key]
        self.plant(row["id"])
        self.snapshot(row["id"], "0" * 40)               # another revision of the same repository
        want = str(M.snapshot_dir(key))
        with self.assertRaises(OSError) as cm:
            M.Embedder(key)
        self.assertIn(want, str(cm.exception))
        rkey = sorted(M.RERANKERS)[0]
        self.plant(M.RERANKERS[rkey]["id"])
        with self.assertRaises(OSError) as cm:
            M.Reranker(rkey)
        self.assertIn(str(M.snapshot_dir(rkey)), str(cm.exception))
        self.assertEqual(self.calls, [])

    # ---------------------------------------------------------------- code in another repository

    XREF = "invented/helper--helper_mod.Thing"

    # (file in the pinned folder, its content): each names code in another repository
    XREF_FILES = (
        ("config.json", {"model_type": "qwen3", "auto_map": {"AutoModel": XREF}}),
        ("tokenizer_config.json", {"tokenizer_class": "Qwen2Tokenizer",
                                   "auto_map": {"AutoTokenizer": [XREF, None]}}),
        ("tokenizer_config.json", {"auto_map": [None, XREF]}),
        ("processor_config.json", {"auto_map": {"AutoProcessor": XREF}}),
        ("modules.json", [{"idx": 0, "name": "0", "path": "", "type": "sentence_transformers.models.Transformer"},
                          {"idx": 1, "name": "1", "path": "1_Pooling", "type": XREF}]),
        ("1_Pooling/config.json", {"auto_map": {"AutoConfig": XREF}}),
        ("0_Router/router_config.json", {"types": {"query_0_Transformer": XREF}}),
        ("0_WordEmbeddings/wordembedding_config.json", {"tokenizer_class": XREF}),
    )

    def write(self, snap, rel, obj):
        path = os.path.join(snap, *rel.split("/"))
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            if isinstance(obj, str):
                f.write(obj)
            else:
                json.dump(obj, f)
        return path

    def loaders(self):
        """(name, key, row, load) for the embedder with hayfind's own model class, one without, and the reranker."""
        rc = next(k for k, r in sorted(M.MODELS.items()) if r.get("own_class"))
        plain = "f2llm-v2-0.6b"
        rr = sorted(M.RERANKERS)[0]
        return (("own-class embedder", rc, M.MODELS[rc], M.Embedder),
                ("embedder", plain, M.MODELS[plain], M.Embedder),
                ("reranker", rr, M.RERANKERS[rr], M.Reranker))

    def test_a_folder_naming_code_in_another_repository_is_refused_before_the_library_is_asked(self):
        for what, key, row, load in self.loaders():
            for rel, obj in self.XREF_FILES:
                with self.subTest(loader=what, file=rel):
                    shutil.rmtree(self.hub)
                    os.makedirs(self.hub)
                    shutil.rmtree(os.path.join(self.here, "invented"), True)
                    snap = self.snapshot(row["id"], row["rev"])
                    self.write(snap, "config.json", {"model_type": "qwen3"})
                    path = self.write(snap, rel, obj)
                    self.plant("invented/helper")
                    del self.calls[:]
                    with self.assertRaises(ValueError) as cm:
                        load(key)
                    self.assertIn(path, str(cm.exception))
                    self.assertIn(repr(self.XREF), str(cm.exception))
                    self.assertEqual(self.calls, [])

    # ---------------------------------------------------------------- another repository by name

    NAMED = "invented/tok"

    # (file in the pinned folder, its content, the name): each names another repository (or a folder) for the
    # library to load by that name
    NAME_FILES = (
        ("sentence_bert_config.json", {"max_seq_length": 512, "tokenizer_name_or_path": NAMED}, NAMED),
        ("0_Transformer/sentence_bert_config.json", {"do_lower_case": False, "tokenizer_name_or_path": NAMED},
         NAMED),
        ("0_CLIPModel/sentence_bert_config.json", {"processor_name": NAMED}, NAMED),
        ("adapter_config.json", {"peft_type": "LORA", "base_model_name_or_path": NAMED}, NAMED),
        ("1_Dense/config.json", {"encoder": {"pretrained_model_name_or_path": NAMED}}, NAMED),
        ("sentence_bert_config.json", {"tokenizer_name_or_path": "."}, "."),
    )

    def test_a_folder_naming_another_repository_to_load_is_refused_before_the_library_is_asked(self):
        for what, key, row, load in self.loaders():
            for rel, obj, named in self.NAME_FILES:
                with self.subTest(loader=what, file=rel, name=named):
                    shutil.rmtree(self.hub)
                    os.makedirs(self.hub)
                    shutil.rmtree(os.path.join(self.here, "invented"), True)
                    snap = self.snapshot(row["id"], row["rev"])
                    self.write(snap, "config.json", {"model_type": "qwen3"})
                    path = self.write(snap, rel, obj)
                    self.plant(self.NAMED)
                    del self.calls[:]
                    with self.assertRaises(ValueError) as cm:
                        load(key)
                    self.assertIn(path, str(cm.exception))
                    self.assertIn(repr(named), str(cm.exception))
                    self.assertIn("only the pinned repository's own code loads", str(cm.exception))
                    self.assertEqual(self.calls, [])

    def test_bookkeeping_names_and_a_null_name_still_load(self):
        for what, key, row, load in self.loaders():
            with self.subTest(loader=what):
                shutil.rmtree(self.hub)
                os.makedirs(self.hub)
                snap = self.snapshot(row["id"], row["rev"])
                self.write(snap, "config.json", {"model_type": "qwen3", "_name_or_path": self.NAMED,
                                                 "text_config": {"_name_or_path": self.NAMED}})
                self.write(snap, "tokenizer_config.json", {"tokenizer_class": "Qwen2Tokenizer",
                                                           "name_or_path": self.NAMED})
                self.write(snap, "sentence_bert_config.json", {"max_seq_length": 512,
                                                               "tokenizer_name_or_path": None})
                self.write(snap, "README.md", "tokenizer_name_or_path: %s" % self.NAMED)
                del self.calls[:]
                load(key)
                kind = "reranker" if load is M.Reranker else "embedder"
                self.assertEqual(self.only_call(kind)[3], snap)

    def test_code_in_the_pinned_repository_and_look_alikes_still_load(self):
        for what, key, row, load in self.loaders():
            with self.subTest(loader=what):
                shutil.rmtree(self.hub)
                os.makedirs(self.hub)
                snap = self.snapshot(row["id"], row["rev"])
                self.write(snap, "config.json", {
                    "model_type": "qwen3", "auto_map": {"AutoModel": "modeling_tiny.TinyModel",
                                                        "AutoConfig": "configuration_tiny.TinyConfig"},
                    "_name_or_path": "/data/hub/models--invented--tiny/snapshots/x--y.z",
                    "rope_scaling": {"type": "yarn"}})
                self.write(snap, "tokenizer_config.json", {
                    "tokenizer_class": "Qwen2Tokenizer", "auto_map": {"AutoTokenizer": ["tok_tiny.TinyTok", None]},
                    "chat_template": "{{ role }} -- {{ message.content }}"})
                self.write(snap, "tokenizer.json", {"model": {"type": "WordLevel", "vocab": {"a--b.c": 0}}})
                self.write(snap, "README.md", "invented--card.md")
                self.write(snap, "generation_config.json", "{ not json")
                del self.calls[:]
                load(key)
                kind = "reranker" if load is M.Reranker else "embedder"
                self.assertEqual(self.only_call(kind)[3], snap)
