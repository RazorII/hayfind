"""test_s_install_edges.py: what a new user meets at install, on the system Python (3.9).

    scripts/run-tests.sh test_s_install_edges

- The models step downloads, of each pinned revision, only the files the model's loader reads (setup.HUB_CODE's
  loader_files): the root's configs, tokenizer files (a licence or notice file named *.txt with them), chat
  templates, model card and weights in one format, and every file of each module folder modules.json names; never
  the root's code (*.py), an onnx/ export, images or other licence files. On the
  pinned rows' own listings it leaves out only those, and the sizes tiers.json records for each row (its
  repository and revision, the same as models.py's) are the sum of what it takes. The download asks the hub for
  them by name, each name escaped so it matches only itself; a revision with no config.json or no weights file, a
  modules.json that isn't a list of modules or names a folder outside the repository, is refused. The hub's notice
  asking for an HF_TOKEN is dropped and nothing else it logs is. models.weights_present accepts a snapshot of only
  those files, and a full one, and still refuses one that lacks a shard.
- Setup finds uv on PATH, else in UV_PLACES as files (so a bare PATH, as ssh, cron and launchd give, finds
  Homebrew's), else names what is missing and how to fix it; --venv stops on that before anything is made, and
  make_venv never asks a uv that isn't a program anything.
- --venv compiles the venv's bytecode: uv what it installs (--compile-bytecode), a kept venv's own Python the rest
  (compileall), and says so; a file compileall can't compile is said, never a problem.
- --plan names the models the models step would get, with their repository, revision and download size: a new
  profile's tier's, an existing profile's, none on tier 0; and the step's download line says the size.
- Setup's steps are numbered 1 to 8, each once, in order.
- selftest from an install without tests (a wheel's layout) says it compiled the modules and that there are no
  tests, never PASSED.
- doctor's telemetry check warns only when the venv holds onnxruntime and its telemetry folder changed after the
  venv was made; a folder another app made is an info line saying why it isn't hayfind's.

uv, tmutil, launchctl and the hub are stand-ins; nothing is installed or downloaded, and the hub's download program
runs in this process against a stand-in huggingface_hub module that writes a few bytes per file. stdlib only; runs on
/usr/bin/python3 3.9 and the venv (test_v_install_edges).
"""
from __future__ import annotations

import contextlib
import fnmatch
import io
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

from _harness import PKG, require_temp_home   # noqa: E402

require_temp_home("test_s_install_edges")

from test_s_doctor import Doctor                               # noqa: E402
from test_s_setup import World, write_exec                     # noqa: E402
from test_s_setup_models import HubWorld                        # noqa: E402
from test_s_setup_venv_pins import VenvWorld                    # noqa: E402
from hayfind import models as M                                 # noqa: E402
from hayfind import setup as S                                  # noqa: E402
from hayfind import tiers                                       # noqa: E402

# The pinned rows' repositories at their pinned revisions, as the hub lists them (path -> bytes), and the module
# folders their modules.json names: read from the hub's own listings of those revisions (voyage-4-nano's one code
# file's name shortened here, and its docs/ folder, which no loader reads, left out). Public model metadata.
LISTINGS = {
    "f2llm-v2-0.6b": {
        "modules": ["", "1_Pooling", "2_Normalize"],
        "files": {
            ".gitattributes": 1680, "1_Pooling/config.json": 313, "README.md": 8793, "added_tokens.json": 707,
            "config.json": 1384, "config_sentence_transformers.json": 224, "img/mrl.png": 216593,
            "img/performance.png": 1257883, "merges.txt": 1671853, "model.safetensors": 1192133208,
            "modules.json": 385, "onnx/model.onnx": 1265183, "onnx/model.onnx_data": 2384199936,
            "special_tokens_map.json": 613, "tokenizer.json": 8399930, "tokenizer_config.json": 9762,
            "vocab.json": 2776833,
        },
    },
    "voyage-4-nano": {
        "modules": ["", "1_Pooling", "2_Normalize"],
        "files": {
            ".gitattributes": 1519, "1_Pooling/config.json": 313, "LICENSE.txt": 11343, "NOTICE.txt": 797,
            "README.md": 9889, "config.json": 1041,
            "config_sentence_transformers.json": 378, "merges.txt": 1671839, "model.safetensors": 692919112,
            "modeling_bidirectional.py": 3491, "modules.json": 349, "sentence_bert_config.json": 59,
            "tokenizer.json": 7031645, "tokenizer_config.json": 7228, "vocab.json": 2776833,
        },
    },
    "f2llm-v2-4b": {
        "modules": ["", "1_Pooling", "2_Normalize"],
        "files": {
            ".gitattributes": 1623, "1_Pooling/config.json": 313, "README.md": 8785, "added_tokens.json": 707,
            "config.json": 722, "config_sentence_transformers.json": 224, "img/mrl.png": 216593,
            "img/performance.png": 1257883, "merges.txt": 1671853, "model-00001-of-00002.safetensors": 4990817368,
            "model-00002-of-00002.safetensors": 3054162240, "model.safetensors.index.json": 30463,
            "modules.json": 385, "special_tokens_map.json": 613, "tokenizer.json": 8399930,
            "tokenizer_config.json": 9762, "vocab.json": 2776833,
        },
    },
    "nemotron3-8b": {
        "modules": ["", "1_Pooling", "2_Normalize"],
        "files": {
            ".gitattributes": 1570, "1_Pooling/config.json": 298, "CONTRIBUTING.md": 2511, "LICENSE": 2796,
            "NOTICE": 1381, "README.md": 36098, "THIRD_PARTY_NOTICES.md": 24773, "config.json": 1120,
            "config_sentence_transformers.json": 261, "model-00001-of-00004.safetensors": 4966645872,
            "model-00002-of-00004.safetensors": 4932506104, "model-00003-of-00004.safetensors": 4932506112,
            "model-00004-of-00004.safetensors": 1073741960, "model.safetensors.index.json": 23530,
            "modules.json": 350, "sentence_bert_config.json": 56, "tokenizer.json": 17077678,
            "tokenizer_config.json": 21139,
        },
    },
    "nemotron35-rerank-8b": {
        "modules": ["", "1_Pooling", "2_Dense"],
        "files": {
            ".gitattributes": 1570, "1_Pooling/config.json": 86, "2_Dense/config.json": 204,
            "2_Dense/model.safetensors": 16472, "LICENSE": 2796, "NOTICE": 1387, "README.md": 31206,
            "THIRD_PARTY_NOTICES.md": 35145, "chat_template.jinja": 4608, "config.json": 3074,
            "config_sentence_transformers.json": 186, "model-00001-of-00004.safetensors": 4884101488,
            "model-00002-of-00004.safetensors": 4932506976, "model-00003-of-00004.safetensors": 4932507000,
            "model-00004-of-00004.safetensors": 2013275416, "model.py": 1641, "model.safetensors.index.json": 53969,
            "modules.json": 402, "processor_config.json": 697, "sentence_bert_config.json": 492,
            "tokenizer.json": 17077723, "tokenizer_config.json": 21263,
        },
    },
}
# What each leaves on the hub: the files no loader reads.
LEFT = {
    "f2llm-v2-0.6b": {".gitattributes", "img/mrl.png", "img/performance.png", "onnx/model.onnx",
                      "onnx/model.onnx_data"},
    "voyage-4-nano": {".gitattributes", "modeling_bidirectional.py"},
    "f2llm-v2-4b": {".gitattributes", "img/mrl.png", "img/performance.png"},
    "nemotron3-8b": {".gitattributes", "CONTRIBUTING.md", "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"},
    "nemotron35-rerank-8b": {".gitattributes", "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "model.py"},
}
HTTP_LOGGER = "huggingface_hub.utils._http"
TOKEN_NOTICE = ("Warning: You are sending unauthenticated requests to the HF Hub. Please set a HF_TOKEN to enable "
                "higher rate limits and faster downloads.")
OTHER_NOTICE = "This repository's default branch moved."
RETRY = "Retrying in 1s [Retry 1/5]."


def hub_program():
    """setup.HUB_CODE's functions, defined in a namespace of their own (its __name__ isn't __main__, so it runs
    nothing)."""
    ns = {"__name__": "hub_code_under_test"}
    exec(compile(S.HUB_CODE, "HUB_CODE", "exec"), ns)
    return ns


def modules_json(key):
    return [{"idx": i, "name": str(i), "path": p, "type": "x"} for i, p in enumerate(LISTINGS[key]["modules"])]


def row(key):
    return M.MODELS.get(key) or M.RERANKERS[key]


def _warn_on_warning_headers(message):
    # Named as the hub's own function is: the notices the server sends in its X-HF-Warning header.
    logging.getLogger(HTTP_LOGGER).warning(message)


def _http_backoff(message):
    logging.getLogger(HTTP_LOGGER).warning(message)


class StandInHub(object):
    """A stand-in huggingface_hub module: one repository at one revision, listed from `files` (path -> bytes); every
    call logged in `calls`; a file it downloads is written into `cache`'s snapshot folder as a few bytes (modules.json
    as `modules`). snapshot_download picks files as the hub does: fnmatchcase against each allow pattern."""

    def __init__(self, cache, repo, rev, files, modules=None):
        self.cache, self.repo, self.rev, self.files, self.modules = cache, repo, rev, dict(files), modules
        self.calls = []

    def snapshot(self):
        return os.path.join(self.cache, "models--" + self.repo.replace("/", "--"), "snapshots", self.rev)

    def _write(self, path):
        p = os.path.join(self.snapshot(), path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if path == "modules.json":
            text = json.dumps(self.modules)
        elif path == "model.safetensors.index.json":      # naming the root's shards, as a real index does
            text = json.dumps({"weight_map": {s: s for s in self.files if "/" not in s and "-of-" in s
                                              and s.endswith(".safetensors")}})
        else:
            text = "x"
        with open(p, "w") as f:
            f.write(text)
        return p

    def module(self):
        hub = self

        class _File(object):
            def __init__(self, path, size):
                self.path, self.size = path, size

        class _Folder(object):
            def __init__(self, path):
                self.path = path

        class HfApi(object):
            def list_repo_tree(self, repo_id, path_in_repo=None, recursive=False, revision=None):
                hub.calls.append(("list", repo_id, revision, recursive))
                _warn_on_warning_headers(TOKEN_NOTICE)
                folders = sorted({p.rsplit("/", 1)[0] for p in hub.files if "/" in p})
                return [_Folder(d) for d in folders] + [_File(p, n) for p, n in sorted(hub.files.items())]

        def hf_hub_download(repo_id, filename, revision=None):
            hub.calls.append(("file", repo_id, filename, revision))
            return hub._write(filename)

        def snapshot_download(repo_id, revision=None, allow_patterns=None):
            _warn_on_warning_headers(OTHER_NOTICE)
            _http_backoff(RETRY)
            pats = [allow_patterns] if isinstance(allow_patterns, str) else allow_patterns
            hub.calls.append(("snapshot", repo_id, revision, None if pats is None else list(pats)))
            for p in sorted(hub.files):
                if pats is None or any(fnmatch.fnmatchcase(p, x) for x in pats):
                    hub._write(p)
            return hub.snapshot()

        m = types.ModuleType("huggingface_hub")
        m.HfApi, m.hf_hub_download, m.snapshot_download = HfApi, hf_hub_download, snapshot_download
        return m


class HubCase(unittest.TestCase):
    """A temp hub cache, the hub's loggers caught, and HUB_CODE's download run against a stand-in hub."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-ie-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.cache = os.path.join(self.root, "hub")
        self.ns = hub_program()
        http = logging.getLogger(HTTP_LOGGER)
        self.addCleanup(setattr, http, "filters", list(http.filters))
        self.logged = []
        catch = logging.Handler()
        catch.emit = lambda record: self.logged.append(record.getMessage())
        top = logging.getLogger("huggingface_hub")
        top.addHandler(catch)
        self.addCleanup(top.removeHandler, catch)

    def download(self, hub):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub.module()}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.ns["download"](hub.repo, hub.rev)
        return out.getvalue(), err.getvalue()

    def snapshot_files(self, hub):
        out = set()
        for dp, dns, fns in os.walk(hub.snapshot()):
            out.update(os.path.relpath(os.path.join(dp, n), hub.snapshot()) for n in fns)
        return out


class TestTheLoaderFiles(HubCase):
    def test_each_pinned_row_takes_what_its_loader_reads_and_tiers_records_its_size(self):
        keys = list(M.MODELS) + list(M.RERANKERS)
        self.assertEqual(sorted(keys), sorted(LISTINGS), "a listing for every pinned row")
        for key in keys:
            with self.subTest(key=key):
                files = self.ns["loader_files"](LISTINGS[key]["files"], modules_json(key))
                self.assertEqual(set(LISTINGS[key]["files"]) - set(files), LEFT[key])
                fact = tiers.model_info(key)["download"]
                self.assertEqual((fact["repo"], fact["revision"]), (row(key)["id"], row(key)["rev"]),
                                 "the recorded size is for the row's own repository and revision")
                self.assertEqual(fact["files"], len(files))
                self.assertEqual(fact["bytes"], sum(LISTINGS[key]["files"][p] for p in files))
                self.assertEqual(S.download_fact(key, row(key)["id"], row(key)["rev"]), fact)
                self.assertIsNone(S.download_fact(key, row(key)["id"], "0" * 40), "another revision: no size")

    def test_no_root_code_is_taken_and_the_two_rows_that_had_some_shrink(self):
        lf = self.ns["loader_files"]
        for key in LISTINGS:
            with self.subTest(key=key):
                files = lf(LISTINGS[key]["files"], modules_json(key))
                self.assertFalse([p for p in files if "/" not in p and p.endswith(".py")])
        for key, want in (("voyage-4-nano", (13, 704430826)), ("nemotron35-rerank-8b", (17, 16779601262))):
            with self.subTest(key=key):
                files = lf(LISTINGS[key]["files"], modules_json(key))
                self.assertEqual((len(files), sum(LISTINGS[key]["files"][p] for p in files)), want)
                self.assertEqual((tiers.model_info(key)["download"]["files"],
                                  tiers.model_info(key)["download"]["bytes"]), want)
        files = lf(LISTINGS["voyage-4-nano"]["files"], modules_json("voyage-4-nano"))
        self.assertTrue({"LICENSE.txt", "NOTICE.txt"} <= set(files), "*.txt in the root comes, as a vocabulary would")

    def test_tier_1s_model_is_a_third_of_its_repository(self):
        files = self.ns["loader_files"](LISTINGS["f2llm-v2-0.6b"]["files"], modules_json("f2llm-v2-0.6b"))
        got = sum(LISTINGS["f2llm-v2-0.6b"]["files"][p] for p in files)
        self.assertEqual(got, 1205004005)
        self.assertEqual(sum(LISTINGS["f2llm-v2-0.6b"]["files"].values()), 3591945280, "the whole repository")
        self.assertFalse([p for p in files if p.startswith("onnx/")])

    def test_the_weights_come_in_one_format(self):
        lf = self.ns["loader_files"]
        both = {"config.json": 1, "model.safetensors": 9, "pytorch_model.bin": 9, "pytorch_model.bin.index.json": 1,
                "tf_model.h5": 9, "flax_model.msgpack": 9, "rust_model.ot": 9, "model.gguf": 9, "training_args.bin": 1}
        self.assertEqual(lf(both), ["config.json", "model.safetensors"])
        bins = {"config.json": 1, "pytorch_model-00001-of-00002.bin": 9, "pytorch_model-00002-of-00002.bin": 9,
                "pytorch_model.bin.index.json": 1, "training_args.bin": 1}
        self.assertEqual(lf(bins), ["config.json", "pytorch_model-00001-of-00002.bin",
                                    "pytorch_model-00002-of-00002.bin", "pytorch_model.bin.index.json"])

    def test_module_folders_are_read_whole_and_nothing_else_below_the_root(self):
        lf = self.ns["loader_files"]
        listing = {"config.json": 1, "model.safetensors": 9, "spiece.model": 1, "vocab.txt": 1, "x.tiktoken": 1,
                   "chat_template.jinja": 1, "modeling_x.py": 1, "README.md": 1, "LICENSE": 1, "notes.md": 1,
                   "logo.png": 1, "additional_chat_templates/tool.jinja": 1, "additional_chat_templates/a/b.jinja": 1,
                   "2_Dense/config.json": 1, "2_Dense/model.safetensors": 1, "2_Dense/pytorch_model.bin": 1,
                   "2_Dense/deeper/extra.json": 1, "onnx/model.onnx": 9, "onnx/config.json": 1,
                   "openvino/openvino_model.bin": 9, "3_Other/config.json": 1, "2_Dense/layer.py": 1}
        mods = [{"path": ""}, {"path": "1_Pooling"}, {"path": "./2_Dense/"}]
        self.assertEqual(lf(listing, mods), sorted([
            "config.json", "model.safetensors", "spiece.model", "vocab.txt", "x.tiktoken", "chat_template.jinja",
            "README.md", "additional_chat_templates/tool.jinja", "2_Dense/config.json",
            "2_Dense/model.safetensors", "2_Dense/pytorch_model.bin", "2_Dense/deeper/extra.json",
            "2_Dense/layer.py"]))
        self.assertEqual(lf({"config.json": 1, "model.safetensors": 9, "1_Pooling/config.json": 1}),
                         ["config.json", "model.safetensors"], "no modules.json: the root alone")

    def test_a_modules_json_it_cant_trust_is_refused(self):
        lf, refused = self.ns["loader_files"], self.ns["Refused"]
        for mods in ({"path": "x"}, ["x"], [{"path": 3}], [{"path": "../up"}], [{"path": "/abs"}],
                     [{"path": "a/../../up"}], [{"path": "a\\b"}]):
            with self.subTest(mods=mods):
                with self.assertRaises(refused):
                    lf({"config.json": 1, "model.safetensors": 1}, mods)


class TestTheDownload(HubCase):
    def stand_in(self, key, files=None, modules=None):
        r = row(key)
        return StandInHub(self.cache, r["id"], r["rev"], files or LISTINGS[key]["files"],
                          modules if modules is not None else modules_json(key))

    def test_it_asks_for_the_loader_files_by_name_and_says_how_many(self):
        hub = self.stand_in("f2llm-v2-0.6b")
        out, err = self.download(hub)
        want = self.ns["loader_files"](LISTINGS["f2llm-v2-0.6b"]["files"], modules_json("f2llm-v2-0.6b"))
        self.assertEqual(out.strip(), hub.snapshot())
        self.assertEqual(self.snapshot_files(hub), set(want))
        snaps = [c for c in hub.calls if c[0] == "snapshot"]
        self.assertEqual(len(snaps), 1)
        self.assertEqual(len(snaps[0][3]), len(want))
        self.assertEqual(hub.calls[0], ("list", hub.repo, hub.rev, True))
        self.assertEqual(hub.calls[1], ("file", hub.repo, "modules.json", hub.rev))
        self.assertIn("%s@%s: 12 of the revision's 17 files, 1.2 GB: the ones its loader reads"
                      % (hub.repo, hub.rev[:8]), err)

    def test_a_module_folder_comes_whole(self):
        hub = self.stand_in("nemotron35-rerank-8b")
        self.download(hub)
        got = self.snapshot_files(hub)
        self.assertTrue({"2_Dense/config.json", "2_Dense/model.safetensors", "1_Pooling/config.json",
                         "chat_template.jinja", "processor_config.json"} <= got)
        self.assertNotIn("model.py", got)
        self.assertFalse(got & LEFT["nemotron35-rerank-8b"])

    def test_each_name_matches_only_itself(self):
        files = {"config.json": 1, "model.safetensors": 9, "tokenizer[1].json": 1, "tokenizer1.json": 1,
                 "a*b.txt": 1, "axxb.txt": 1, "q?.json": 1, "qq.json": 1}
        hub = StandInHub(self.cache, "org/model", "a" * 40, files, None)
        self.download(hub)
        pats = [c for c in hub.calls if c[0] == "snapshot"][0][3]
        for pat in pats:
            self.assertEqual(len([p for p in files if fnmatch.fnmatchcase(p, pat)]), 1, pat)
        self.assertEqual(self.snapshot_files(hub), set(files))

    def test_what_it_refuses(self):
        refused = self.ns["Refused"]
        cases = (({"model.safetensors": 9}, None, "holds no config.json"),
                 ({"config.json": 1, "onnx/model.onnx": 9, "README.md": 1}, None, "no weights file"),
                 (dict(LISTINGS["f2llm-v2-0.6b"]["files"]), {"path": "1_Pooling"}, "isn't a list of modules"),
                 (dict(LISTINGS["f2llm-v2-0.6b"]["files"]), [{"path": "../../x"}], "outside the repository"))
        for files, mods, why in cases:
            with self.subTest(why=why):
                hub = StandInHub(self.cache, "org/model", "b" * 40, files, mods)
                with self.assertRaises(refused) as cm:
                    self.download(hub)
                self.assertIn(why, str(cm.exception))
                self.assertFalse([c for c in hub.calls if c[0] == "snapshot"], "nothing downloaded")

    def test_a_modules_json_that_doesnt_parse_is_refused(self):
        class Broken(StandInHub):
            def _write(self, path):
                p = StandInHub._write(self, path)
                with open(p, "w") as f:
                    f.write("[{")
                return p
        hub = Broken(self.cache, "org/model", "c" * 40, {"config.json": 1, "model.safetensors": 9,
                                                         "modules.json": 1}, None)
        with self.assertRaises(self.ns["Refused"]) as cm:
            self.download(hub)
        self.assertIn("modules.json doesn't parse", str(cm.exception))
        self.assertFalse([c for c in hub.calls if c[0] == "snapshot"], "nothing downloaded")

    def test_only_the_notice_asking_for_a_token_is_dropped(self):
        self.download(self.stand_in("f2llm-v2-0.6b"))
        self.assertNotIn(TOKEN_NOTICE, self.logged)
        self.assertIn(OTHER_NOTICE, self.logged)
        self.assertIn(RETRY, self.logged)
        f = self.ns["NoTokenNotice"]()
        rec = logging.LogRecord(HTTP_LOGGER, logging.WARNING, __file__, 1, "Set HF_TOKEN to retry", (), None,
                                func="hf_raise_for_status")
        self.assertTrue(f.filter(rec), "a token named anywhere else still shows")

    def test_weights_present_takes_the_filtered_snapshot_and_a_full_one(self):
        for key in ("f2llm-v2-0.6b", "f2llm-v2-4b", "nemotron35-rerank-8b"):
            for full in (False, True):
                with self.subTest(key=key, full=full):
                    cache = os.path.join(self.root, "hub-%s-%s" % (key, full))
                    r = row(key)
                    hub = StandInHub(cache, r["id"], r["rev"], LISTINGS[key]["files"], modules_json(key))
                    if full:
                        for p in hub.files:
                            hub._write(p)
                    else:
                        self.download(hub)
                    with mock.patch.dict(os.environ, {"HF_HUB_CACHE": cache}):
                        ok, why = M.weights_present(key)
                    self.assertTrue(ok, why)
        cache = os.path.join(self.root, "hub-short")
        r = row("f2llm-v2-4b")
        hub = StandInHub(cache, r["id"], r["rev"], LISTINGS["f2llm-v2-4b"]["files"], modules_json("f2llm-v2-4b"))
        self.download(hub)
        os.unlink(os.path.join(hub.snapshot(), "model-00002-of-00002.safetensors"))
        with open(os.path.join(hub.snapshot(), "model.safetensors.index.json"), "w") as f:
            json.dump({"weight_map": {"a": "model-00001-of-00002.safetensors",
                                      "b": "model-00002-of-00002.safetensors"}}, f)
        with mock.patch.dict(os.environ, {"HF_HUB_CACHE": cache}):
            ok, why = M.weights_present("f2llm-v2-4b")
        self.assertFalse(ok)
        self.assertIn("shards missing", why)


class TestTheUvLookup(unittest.TestCase):
    """Outside the test hooks, called on its own: nothing here runs uv or any other tool."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-ie-uv-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "h")
        os.mkdir(self.home)
        self.brew = os.path.join(self.root, "brew", "bin", "uv")
        self.other = os.path.join(self.root, "other", "bin", "uv")
        self.places = (self.brew, self.other, "~/.local/bin/uv")
        p = mock.patch.object(S, "UV_PLACES", self.places)
        p.start()
        self.addCleanup(p.stop)

    def env(self, path="/usr/bin:/bin:/usr/sbin:/sbin", **kw):
        e = {"HOME": self.home, "PATH": path}
        e.update(kw)
        return e

    def program(self, path, mode=0o755):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(path, mode)
        return path

    def test_a_bare_path_finds_uv_in_the_usual_places(self):
        self.assertEqual(S.resolve_tool("uv", self.env()), S.NOT_FOUND + "uv")
        self.program(self.other)
        self.assertEqual(S.resolve_tool("uv", self.env()), self.other)
        self.program(self.brew)
        self.assertEqual(S.resolve_tool("uv", self.env()), self.brew, "the first place that holds one")
        self.assertIsNone(S.uv_problem(self.brew, self.env()))
        on_path = self.program(os.path.join(self.root, "path-bin", "uv"))
        self.assertEqual(S.resolve_tool("uv", self.env(os.path.dirname(on_path) + ":/usr/bin")), on_path,
                         "PATH comes first")

    def test_a_place_under_home_follows_home_and_a_file_that_isnt_a_program_is_skipped(self):
        self.program(self.brew, 0o644)
        self.assertEqual(S.resolve_tool("uv", self.env()), S.NOT_FOUND + "uv")
        local = self.program(os.path.join(self.home, ".local", "bin", "uv"))
        self.assertEqual(S.resolve_tool("uv", self.env()), local)

    def test_the_profiles_tools_uv_wins(self):
        self.program(self.brew)
        prof = os.path.join(self.root, "profile.json")
        named = os.path.join(self.root, "named", "uv")
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "tools": {"uv": named}}, f)
        env = self.env(HAYFIND_PROFILE=prof)
        self.assertEqual(S.resolve_tool("uv", env), named)
        why = S.uv_problem(named, env)
        self.assertIn("the profile's tools.uv names %s, which isn't a program" % named, why)
        self.program(named)
        self.assertIsNone(S.uv_problem(named, env))

    def test_none_anywhere_says_what_is_missing_and_how_to_fix_it(self):
        uv = S.resolve_tool("uv", self.env())
        why = S.uv_problem(uv, self.env())
        for part in ("uv isn't installed, or setup can't find it", "PATH (/usr/bin:/bin:/usr/sbin:/sbin)",
                     os.path.dirname(self.brew), os.path.dirname(self.other), "~/.local/bin", "brew install uv",
                     "tools.uv", "run setup again"):
            self.assertIn(part, why)

    def test_make_venv_asks_no_uv_that_isnt_a_program(self):
        state = os.path.join(self.root, "st")
        os.mkdir(state)
        with mock.patch.object(S, "_run", side_effect=AssertionError("ran a program")):
            why = S.make_venv(state, S.NOT_FOUND + "uv", lambda *_: None, env=self.env())
        self.assertIn("uv isn't installed", why)
        self.assertFalse(os.path.exists(os.path.join(state, "venv")))

    def test_setup_venv_stops_before_anything_is_made(self):
        err = io.StringIO()
        with mock.patch.object(S, "_run", side_effect=AssertionError("ran a program")), \
                mock.patch.object(S, "make_state", side_effect=AssertionError("made the state folder")), \
                contextlib.redirect_stderr(err):
            rc = S.main(["--venv", "--no-deploy"], env=self.env())
        self.assertEqual(rc, S.EXIT_FAILED, err.getvalue())
        self.assertIn("uv isn't installed", err.getvalue())
        self.assertEqual(os.listdir(self.home), [], "nothing made")


class TestTheVenvIsCompiled(unittest.TestCase):
    def test_uv_compiles_the_bytecode_as_it_installs(self):
        w = VenvWorld(self)
        r = w.setup("--no-deploy", "--venv")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pip = [c for c in w.uv_calls() if c[:2] == ["pip", "install"]]
        self.assertEqual(len(pip), 1)
        self.assertIn("--compile-bytecode", pip[0])
        self.assertIn("compiled to bytecode", r.stdout)

    def test_a_kept_venv_is_compiled_too(self):
        # uv compiles only what it installs, so a kept venv (nothing new to install) is compiled by its own Python.
        w = VenvWorld(self)
        self.assertEqual(w.setup("--no-deploy").returncode, 0)
        venv = os.path.join(w.state, "venv")
        os.makedirs(os.path.join(venv, "bin"))
        write_exec(os.path.join(venv, "bin", "python"),
                   '#!/bin/sh\necho "$*" >> "$CALLS_DIR/venv-python.txt"\necho \'cpython 3.14.8\'\n')
        r = w.setup("--no-deploy", "--venv")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = w.uv_calls()
        self.assertEqual([c[:2] for c in calls], [["python", "list"], ["pip", "install"]])
        self.assertIn("--compile-bytecode", calls[1])
        self.assertIn("-I -B -m compileall -q -j 0 %s" % os.path.join(venv, "lib"), w.lines("venv-python.txt"))
        self.assertIn("compiled to bytecode)", r.stdout)
        write_exec(os.path.join(venv, "bin", "python"),
                   '#!/bin/sh\ncase "$*" in *compileall*) exit 1 ;; esac\necho \'cpython 3.14.8\'\n')
        r = w.setup("--no-deploy", "--venv")
        self.assertEqual(r.returncode, 0, "a file compileall can't compile is no problem: " + r.stdout + r.stderr)
        self.assertIn("compileall exited 1: what it couldn't compile is read from its source", r.stdout)

    def test_a_uv_stand_in_that_isnt_a_program_stops_setup_before_anything_is_made(self):
        w = VenvWorld(self)
        r = w.setup("--no-deploy", "--venv", _HAYFIND_UV=os.path.join(w.bin, "no-such-uv"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("isn't a program", r.stderr)
        self.assertFalse(os.path.exists(w.state))

    def test_the_plan_says_it(self):
        w = VenvWorld(self)
        r = w.setup("--plan", "--venv")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("compiled to bytecode", r.stdout)
        self.assertIn("through uv (%s)" % w.uv, r.stdout)


def named(key):
    f = tiers.model_info(key)["download"]
    return "%s (%s@%s, %.1f GB)" % (key, f["repo"], f["revision"][:8], f["bytes"] / 1e9)


class TestThePlanNamesTheModels(unittest.TestCase):
    def test_a_new_profiles_tier_and_its_size(self):
        w = HubWorld(self)
        before = w.listing()
        r = w.setup("--plan", "--models", HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  models: %s: the files a model's loader reads" % named("voyage-4-nano"), r.stdout)
        self.assertEqual(w.listing(), before, "nothing written")
        self.assertEqual(w.lines("hub.txt"), [], "the hub never asked")
        r = w.setup("--plan", "--models", HAYFIND_FAKE_MEMSIZE_GB="8")         # tier 1 under 12 GiB
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  models: %s: the files a model's loader reads" % named("f2llm-v2-0.6b"), r.stdout)
        self.assertEqual(w.listing(), before, "nothing written")
        r = w.setup("--plan", HAYFIND_FAKE_MEMSIZE_GB="64")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        both = [tiers.model_info(k)["download"]["bytes"] for k in ("nemotron3-8b", "nemotron35-rerank-8b")]
        self.assertIn("  models: no (--models, or --venv, gets %s and %s, %.1f GB in all)"
                      % (named("nemotron3-8b"), named("nemotron35-rerank-8b"), sum(both) / 1e9), r.stdout)

    def test_an_existing_profiles_models_and_tier_0(self):
        w = HubWorld(self)
        prof = os.path.join(w.root, "medium.json")
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "tier": "medium",
                       "models": {"embedder": "f2llm-v2-4b", "reranker": None}}, f)
        r = w.setup("--plan", "--models", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  models: %s: " % named("f2llm-v2-4b"), r.stdout)
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "tier": "exact"}, f)
        r = w.setup("--plan", "--models", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  models: none: the profile runs no model (tier 0, exact search)\n", r.stdout)
        r = w.setup("--plan", HAYFIND_PROFILE=prof)
        self.assertIn("  models: none: the profile runs no model (tier 0, exact search)\n", r.stdout)

    def test_the_download_line_says_the_size(self):
        w = HubWorld(self)
        r = w.setup("--no-deploy", "--models", HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        f = tiers.model_info("voyage-4-nano")["download"]
        self.assertIn("voyage-4-nano (%s@%s): downloading %.1f GB\n" % (f["repo"], f["revision"][:8],
                                                                         f["bytes"] / 1e9), r.stdout)

    def test_the_text_of_a_selection(self):
        self.assertEqual(S.plan_models_text(None), "the profile's (it can't be read now; step 3 of a run says why)")
        self.assertEqual(S.plan_models_text([{"key": "a", "fact": None}]), "a (no download size recorded)")
        two = [{"key": "a", "fact": {"repo": "o/a", "revision": "1" * 40, "bytes": 1500000000}},
               {"key": "b", "fact": None}]
        self.assertEqual(S.plan_models_text(two), "a (o/a@11111111, 1.5 GB) and b (no download size recorded)")


class TestTheStepNumbers(unittest.TestCase):
    def test_each_number_once_in_order(self):
        w = VenvWorld(self)
        r = w.setup("--venv")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        nums = [ln.split(".", 1)[0] for ln in r.stdout.splitlines() if ln[:1].isdigit() and ". " in ln[:4]]
        self.assertEqual(nums, ["1", "2", "3", "4", "5", "6", "7", "8"], r.stdout)
        self.assertIn("5. venv", r.stdout)
        self.assertIn("6. models", r.stdout)
        self.assertIn("7. launchd jobs", r.stdout)
        self.assertIn("8. Full Disk Access", r.stdout)


class TestSelftestFromAnInstall(unittest.TestCase):
    def test_it_says_it_compiled_and_ran_no_test(self):
        w = World(self)
        site = os.path.join(w.root, "site")
        shutil.copytree(str(PKG), os.path.join(site, "hayfind"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        r = subprocess.run([sys.executable, "-I", "-B", os.path.join(site, "hayfind", "libexec", "hayfind"),
                            "selftest", "--quick"], env=w.env(), capture_output=True, text=True, timeout=600,
                           stdin=subprocess.DEVNULL, cwd=w.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        n = r.stdout.split("py_compile (/usr/bin/python3, ", 1)[1].split(" module", 1)[0]
        self.assertIn("selftest: compiled %s modules; no tests in this install" % n, r.stdout)
        self.assertNotIn("PASSED", r.stdout)
        self.assertFalse([p for p, _, fs in os.walk(site) for f in fs if f.endswith(".pyc")], "no bytecode left")


class TestDoctorJudgesTheTelemetryFolder(unittest.TestCase):
    def setUp(self):
        self.w = Doctor(self)
        self.folder = os.path.join(self.w.home, "Library", "Application Support", "Microsoft", "DeveloperTools",
                                   ".onnxruntime")
        self.venv = os.path.join(self.w.state, "venv")

    def telemetry(self):
        rc, c, out = self.w.doctor()
        return c["telemetry"]

    def make_folder(self, when):
        os.makedirs(self.folder)
        entry = os.path.join(self.folder, "entry")
        with open(entry, "w") as f:
            f.write("x")
        for p in (entry, self.folder):
            os.utime(p, (when, when))

    def make_venv(self, onnxruntime):
        os.makedirs(os.path.join(self.venv, "lib", "python3.14", "site-packages"))
        with open(os.path.join(self.venv, "pyvenv.cfg"), "w") as f:
            f.write("version_info = 3.14.8\n")
        if onnxruntime:
            os.makedirs(os.path.join(self.venv, "lib", "python3.14", "site-packages", "onnxruntime"))

    def test_no_folder_is_ok(self):
        self.assertEqual(self.telemetry()["level"], "ok")

    def test_another_apps_folder_is_info_naming_why(self):
        self.make_folder(time.time() - 60 * 86400)
        t = self.telemetry()
        self.assertEqual(t["level"], "info", t)
        self.assertIn("another app on this Mac made it", t["message"])
        self.assertIn("there is no venv yet", t["message"])
        self.assertNotIn("bug", json.dumps(t))

    def test_a_venv_without_onnxruntime_clears_hayfind_whatever_the_folders_age(self):
        self.make_venv(onnxruntime=False)
        self.make_folder(time.time() + 3600)
        t = self.telemetry()
        self.assertEqual(t["level"], "info", t)
        self.assertIn("hayfind's venv holds no onnxruntime", t["message"])

    def test_with_onnxruntime_in_the_venv_only_a_newer_folder_warns(self):
        self.make_venv(onnxruntime=True)
        self.make_folder(time.time() - 60 * 86400)
        t = self.telemetry()
        self.assertEqual(t["level"], "info", t)
        self.assertIn("older than hayfind's venv", t["message"])
        shutil.rmtree(self.folder)
        self.make_folder(time.time() + 3600)
        rc, c, out = self.w.doctor()
        t = c["telemetry"]
        self.assertEqual(t["level"], "warn", t)
        self.assertIn("after hayfind's venv was made", t["message"])
        self.assertIn("ORT_DISABLE_TELEMETRY=1", t["hint"])
        self.assertIn("onnxruntime", t["hint"])


if __name__ == "__main__":
    unittest.main()
