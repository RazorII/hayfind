"""test_s_setup_models.py: `hayfind setup --models` gets the weights of the models the profile runs, and only
those, on the system Python (3.9).

    scripts/run-tests.sh test_s_setup_models

- On tier 1 it downloads the pinned revision of the embedder the Mac's memory gives the tier (voyage-4-nano on
  16 GiB, F2LLM-v2-0.6B on 8), on tier 3 the embedder's and the reranker's, each once, with the hub online, then
  proves each resolves with the hub offline (HF_HUB_OFFLINE=1) and reads its files as models.weights_present
  does; a second run downloads nothing and proves them again. --venv runs the same step after the venv.
- On tier 0 nothing is downloaded and the hub is never asked.
- A download that fails, one that leaves no weight file, and a model that doesn't resolve offline are each a
  problem (exit 1) naming the model; a hub stand-in setup can't use is refused before anything is made (exit 2).
- Outside the test hooks the step runs on the venv's Python (HUB_CODE: the revision's listing, its modules.json,
  then snapshot_download of the files its loader reads, by name; try_to_load_from_cache of config.json at the
  pinned revision), and without a venv it names `hayfind setup --venv`; HUB_CODE itself is run here against a
  stand-in huggingface_hub module, never the network (test_s_install_edges checks the files it picks).
- The freshness check's alert for missing weights names `hayfind setup --models`, and is quiet once the step ran.
- The weights land in the cache the jobs and servers read: an HF_HOME the caller has goes into every job, a
  direct server's environment (client.spawn_env) and the hub run, so models.weights_present finds them there, and
  doctor flags a job without it; XDG_CACHE_HOME, which huggingface_hub follows and models.hub_cache doesn't, is
  never followed (the hub runs with HF_HUB_CACHE set to the cache the models read).
- The venv's pins and pyproject's `models` extra are the same exact versions, huggingface-hub among them.

The hub is reached only through the _HAYFIND_HUB stand-in, a script that logs its calls and makes a snapshot in
the temp HOME's model cache. stdlib only; runs on /usr/bin/python3 3.9 and the venv (test_v_setup_steps).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import shutil
import unittest
from unittest import mock

from _harness import ROOT, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_setup_models")

from test_s_doctor import Doctor                               # noqa: E402
from test_s_setup import World, write_exec                     # noqa: E402
from test_s_freshness_models import Tree, WEIGHTS              # noqa: E402
from hayfind import estimate as E                               # noqa: E402
from hayfind import labels                                      # noqa: E402
from hayfind import models as M                                 # noqa: E402
from hayfind import setup as S                                  # noqa: E402

HUB = r'''#!/bin/bash
echo "$1 $2 $3 offline=${HF_HUB_OFFLINE:-} telemetry=${HF_HUB_DISABLE_TELEMETRY:-}" \
  "no-token=${HF_HUB_DISABLE_IMPLICIT_TOKEN:-}" >> "$CALLS_DIR/hub.txt"
if [ -n "${HF_HUB_CACHE:-}" ]; then cache="$HF_HUB_CACHE"
elif [ -n "${HF_HOME:-}" ]; then cache="$HF_HOME/hub"
else cache="${XDG_CACHE_HOME:-$HOME/.cache}/huggingface/hub"; fi
dir="$cache/models--${2%%/*}--${2#*/}/snapshots/$3"
case "$1" in
  download)
    [ "${STUB_HUB_FAIL:-}" = download ] && exit 1
    [ "${HF_HUB_OFFLINE:-}" = 1 ] && exit 9
    /bin/mkdir -p "$dir"
    echo '{}' > "$dir/config.json"
    [ "${STUB_HUB_EMPTY:-}" = 1 ] || echo weights > "$dir/model.safetensors"
    echo "$dir" ;;
  resolve)
    [ "${STUB_HUB_FAIL:-}" = resolve ] && exit 1
    [ "${HF_HUB_OFFLINE:-}" = 1 ] || exit 8
    [ -s "$dir/config.json" ] || exit 1
    echo "$dir/config.json" ;;
  *) exit 2 ;;
esac
'''
SMALL = "voyage-4-nano"             # tier 1's embedder on the 16 GiB Mac these tests stand in for
SMALL_8 = "f2llm-v2-0.6b"            # and under 12 GiB
LARGE, RERANK = "nemotron3-8b", "nemotron35-rerank-8b"
# In a child with a given environment: whether the weights of the profile's main model are there
# (models.weights_present), and client.spawn_env() (the environment a direct server gets).
PRESENT = r"""import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import models as M
print(json.dumps(list(M.weights_present(M.MAIN))))
"""
SPAWN_ENV = r"""import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import client
print(json.dumps(client.spawn_env()))
"""


def child(code, env, cwd):
    r = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(SRC)], env=env, cwd=cwd, capture_output=True,
                       text=True, timeout=120)
    if r.returncode != 0:
        raise AssertionError("exit %d: %s" % (r.returncode, (r.stdout + r.stderr)[-2000:]))
    return json.loads(r.stdout.strip().splitlines()[-1])


def pin(key):
    row = M.MODELS.get(key) or M.RERANKERS[key]
    return row["id"], row["rev"]


class HubWorld(World):
    def __init__(self, case):
        World.__init__(self, case)
        self.hub = os.path.join(self.bin, "hub-stand-in")
        write_exec(self.hub, HUB)

    def env(self, **kw):
        kw.setdefault("_HAYFIND_HUB", self.hub)
        return World.env(self, **kw)

    def hub_calls(self):
        return [line.split() for line in self.lines("hub.txt")]


class HubDoctor(HubWorld, Doctor):
    pass


class TestTheModelsStep(unittest.TestCase):
    def setUp(self):
        self.w = HubWorld(self)

    def expect(self, keys):
        """The hub calls one run makes for these models, none there yet: each download, then each proof."""
        out = []
        for k in keys:
            repo, rev = pin(k)
            out.append(["download", repo, rev, "offline=", "telemetry=1", "no-token=1"])
        for k in keys:
            repo, rev = pin(k)
            out.append(["resolve", repo, rev, "offline=1", "telemetry=1", "no-token=1"])
        return out

    def test_with_options_nothing_is_counted_or_timed(self):
        """The terminal's screens count the folders and time the Mac. With options setup only takes away what a killed
        timing left behind, once the models are there."""
        w, seen, said = self.w, [], []
        w.setup("--no-deploy", HAYFIND_FAKE_MEMSIZE_GB="16")          # the profile, with the tier the stand-in Mac gets
        env = w.env(HAYFIND_FAKE_MEMSIZE_GB="16")
        p = argparse.ArgumentParser()
        S.add_arguments(p)
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(
                E, "sweep_leftovers", lambda: seen.append(len(w.hub_calls()))), mock.patch.object(
                E, "count", side_effect=AssertionError("counted")), mock.patch.object(
                E, "take_sample", side_effect=AssertionError("timed")):
            for args in (["--no-deploy"], ["--plan", "--models"], ["--no-deploy", "--models"]):
                self.assertEqual(S.run(p.parse_args(args), env, said.append), 0, said)
        self.assertEqual(seen, [len(self.expect([SMALL]))])

    def test_tier_1_downloads_its_embedder_once_and_proves_it_offline(self):
        w = self.w
        r = w.setup("--no-deploy", "--models", HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(w.hub_calls(), self.expect([SMALL]))
        repo, rev = pin(SMALL)
        self.assertIn("%s (%s@%s): " % (SMALL, repo, rev[:8]), r.stdout)
        self.assertIn("resolves offline", r.stdout)
        os.unlink(os.path.join(w.calls, "hub.txt"))
        r = w.setup("--no-deploy", "--models")                    # there already: proved again, nothing fetched
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([c[0] for c in w.hub_calls()], ["resolve"])
        self.assertIn("there already", r.stdout)

    def test_tier_1_under_12_gib_downloads_the_other_embedder(self):
        w = self.w
        r = w.setup("--no-deploy", "--models", HAYFIND_FAKE_MEMSIZE_GB="8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(w.hub_calls(), self.expect([SMALL_8]))
        repo, rev = pin(SMALL_8)
        self.assertIn("%s (%s@%s): " % (SMALL_8, repo, rev[:8]), r.stdout)
        self.assertNotIn(SMALL, r.stdout)

    def test_tier_3_downloads_its_embedder_and_reranker(self):
        w = self.w
        r = w.setup("--no-deploy", "--models", HAYFIND_FAKE_MEMSIZE_GB="64")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(w.hub_calls(), self.expect([LARGE, RERANK]))

    def test_venv_runs_the_models_step_after_the_venv(self):
        w = self.w
        uv = os.path.join(w.bin, "uv-stand-in")
        write_exec(uv, '#!/bin/bash\necho "uv $*" >> "$CALLS_DIR/uv.txt"\nexit 0\n')
        r = w.setup("--no-deploy", "--venv", HAYFIND_FAKE_MEMSIZE_GB="16", _HAYFIND_UV=uv)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([l.split()[1] for l in w.lines("uv.txt")], ["python", "venv", "pip"])
        self.assertEqual(w.hub_calls(), self.expect([SMALL]))
        self.assertLess(r.stdout.index("5. venv"), r.stdout.index("6. models"))

    def test_tier_0_downloads_nothing(self):
        w = self.w
        prof = os.path.join(w.root, "exact.json")
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "tier": "exact"}, f)
        r = w.setup("--no-deploy", "--models", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("runs no model", r.stdout)
        self.assertEqual(w.hub_calls(), [])

    def test_what_fails_is_named(self):
        repo, rev = pin(SMALL)
        for stub, why in (("download", "the download failed"), ("resolve", "doesn't resolve offline")):
            with self.subTest(stub=stub):
                w = HubWorld(self)
                r = w.setup("--no-deploy", "--models", HAYFIND_FAKE_MEMSIZE_GB="16", STUB_HUB_FAIL=stub)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(why, r.stdout)
                self.assertIn("%s@%s" % (repo, rev[:8]), r.stdout)
        w = HubWorld(self)
        r = w.setup("--no-deploy", "--models", HAYFIND_FAKE_MEMSIZE_GB="16", STUB_HUB_EMPTY="1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no weight files", r.stdout)
        self.assertEqual([c[0] for c in w.hub_calls()], ["download"], "nothing to prove once its files are missing")

    def test_a_stand_in_setup_cant_use_is_refused_before_anything_is_made(self):
        w = self.w
        for val in ("no-such-hub-for-a-test", "sub/hub", "-x"):
            with self.subTest(val=val):
                r = w.setup("--no-deploy", "--models", _HAYFIND_HUB=val)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("refused", r.stderr)
        self.assertFalse(os.path.exists(w.state))
        r = w.setup("--no-deploy", "--models", HAYFIND_FAKE_MEMSIZE_GB="16", _HAYFIND_HUB=None)
        self.assertEqual(r.returncode, 1, "unnamed: /usr/bin/false, a download that fails")


    def test_hf_home_reaches_every_job_and_the_direct_server(self):
        w = HubDoctor(self)
        hf = os.path.join(w.root, "hf-home")
        r = w.setup("--models", "--load", "all", HAYFIND_FAKE_MEMSIZE_GB="16", HF_HOME=hf)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("model weights in %s (HF_HOME; written into the jobs)" % os.path.join(hf, "hub"), r.stdout)
        self.assertTrue(os.path.isdir(os.path.join(hf, "hub")))
        self.assertFalse(os.path.exists(os.path.join(w.home, ".cache")), "nothing in the default cache")
        for label, job in w.plists().items():
            self.assertEqual(job["EnvironmentVariables"].get("HF_HOME"), hf, label)
            self.assertNotIn("HF_HUB_CACHE", job["EnvironmentVariables"], label)
        server = w.plists()[labels.label("server")]
        job_env = dict(server["EnvironmentVariables"], HOME=w.home, HAYFIND_FAKE_MODELS="1")
        self.assertEqual(child(PRESENT, job_env, w.root)[0], True, "the server job finds the weights setup proved")
        spawn = child(SPAWN_ENV, w.env(HF_HOME=hf), w.root)
        self.assertEqual(spawn.get("HF_HOME"), hf)
        self.assertEqual(child(PRESENT, dict(spawn, HAYFIND_FAKE_MODELS="1"), w.root)[0], True,
                         "a direct server started from the same shell finds them too")
        del job_env["HF_HOME"]
        self.assertEqual(child(PRESENT, job_env, w.root)[0], False, "without it the default cache holds nothing")
        rc, c, out = w.doctor(HF_HOME=hf, STUB_LOADED="1")
        for kind in labels.KINDS:
            self.assertEqual(c["job." + kind]["level"], "ok", c["job." + kind])
        rc, c, out = w.doctor(STUB_LOADED="1")                  # a caller without either variable: nothing to say
        self.assertEqual(c["job.index"]["level"], "ok", c["job.index"])
        other = os.path.join(w.root, "other")
        rc, c, out = w.doctor(STUB_LOADED="1", HF_HOME=other)
        self.assertEqual(c["job.index"]["level"], "warn", c["job.index"])
        self.assertIn("its HF_HOME isn't this one's", c["job.index"]["message"])

    def test_a_shell_that_names_no_model_folder_keeps_the_jobs_one(self):
        w = HubDoctor(self)
        hf, line = os.path.join(w.root, "hf-home"), "model folder %s: kept as it was set up before"
        has = lambda: {(j["EnvironmentVariables"].get("HF_HOME"), j["EnvironmentVariables"].get("HF_HUB_CACHE"))
                       for j in w.plists().values()}
        r = w.setup("--models", "--load", "all", HAYFIND_FAKE_MEMSIZE_GB="16", HF_HOME=hf)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("kept as it was set up before", r.stdout)
        for args in (("--plan",), ("--no-deploy", "--load", "server"), ("--no-deploy", "--models", "--load", "all")):
            with self.subTest(args=args):
                r = w.setup(*args)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(line % os.path.join(hf, "hub"), r.stdout)
                self.assertEqual(has(), {(hf, None)})
        self.assertFalse(os.path.exists(os.path.join(w.home, ".cache")), "the models are looked for there, too")
        hub = os.path.join(w.root, "hub")
        r = w.setup("--no-deploy", "--load", "all", HF_HUB_CACHE=hub)            # a shell that names one decides
        self.assertNotIn("kept as it was set up before", r.stdout)
        self.assertEqual(has(), {(None, hub)})
        state = os.path.join(w.root, "another")                                   # the jobs of another state folder
        r = w.setup("--no-deploy", HAYFIND_HOME=state)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for job in w.plists(state).values():
            self.assertNotIn("HF_HUB_CACHE", job["EnvironmentVariables"])

    def test_hf_hub_cache_wins_and_goes_into_the_jobs(self):
        w = self.w
        cache = os.path.join(w.root, "hub-cache")
        r = w.setup("--no-deploy", "--models", HAYFIND_FAKE_MEMSIZE_GB="16", HF_HUB_CACHE=cache,
                    HF_HOME=os.path.join(w.root, "unused"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo, rev = pin(SMALL)
        self.assertTrue(os.path.isdir(os.path.join(cache, "models--" + repo.replace("/", "--"), "snapshots", rev)))
        for label, job in w.plists().items():
            self.assertEqual(job["EnvironmentVariables"].get("HF_HUB_CACHE"), cache, label)

    def test_xdg_cache_home_is_never_followed(self):
        w = self.w
        xdg = os.path.join(w.root, "xdg")
        r = w.setup("--no-deploy", "--models", HAYFIND_FAKE_MEMSIZE_GB="16", XDG_CACHE_HOME=xdg)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(xdg, "huggingface")))
        default = os.path.join(w.home, ".cache", "huggingface", "hub")
        self.assertTrue(os.path.isdir(default))
        self.assertIn("model weights in %s\n" % default, r.stdout)
        for label, job in w.plists().items():
            self.assertFalse({"HF_HOME", "HF_HUB_CACHE"} & set(job["EnvironmentVariables"]), label)


class TestOutsideTheTestHooks(unittest.TestCase):
    def test_the_step_runs_on_the_venv_and_needs_it(self):
        state = os.path.realpath(tempfile.mkdtemp(prefix="hf-sm-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, state, True)
        env = {"HOME": state}
        cmd, why = S.hub_command(state, env)
        self.assertIsNone(cmd)
        self.assertIn("`hayfind setup --venv`", why)
        py = os.path.join(state, "venv", "bin", "python")
        os.makedirs(os.path.dirname(py))
        write_exec(py, "#!/bin/sh\nexit 0\n")
        cmd, why = S.hub_command(state, env)
        self.assertEqual((cmd, why), ([py, "-I", "-B", "-c", S.HUB_CODE], None))

    def test_the_hub_is_online_only_for_the_download(self):
        base = {"HOME": "/tmp/x", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
        on, off = S.hub_env(base, True), S.hub_env(base, False)
        self.assertNotIn("HF_HUB_OFFLINE", on)
        self.assertNotIn("TRANSFORMERS_OFFLINE", on)
        self.assertEqual((off["HF_HUB_OFFLINE"], off["TRANSFORMERS_OFFLINE"]), ("1", "1"))
        for e in (on, off):
            self.assertEqual((e["HF_HUB_DISABLE_TELEMETRY"], e["DO_NOT_TRACK"]), ("1", "1"))
            self.assertEqual(e["HF_HUB_DISABLE_IMPLICIT_TOKEN"], "1", "no token of the person's goes to Hugging Face")
        self.assertEqual(base["HF_HUB_OFFLINE"], "1", "the caller's environment is left as it was")

    def test_the_hub_runs_on_the_cache_the_models_read(self):
        home = "/tmp/hf-sm-home"
        for extra, want in (({}, home + "/.cache/huggingface/hub"),
                            ({"XDG_CACHE_HOME": "/tmp/x"}, home + "/.cache/huggingface/hub"),
                            ({"HF_HOME": "~/hf"}, home + "/hf/hub"),
                            ({"HF_HOME": "/tmp/a", "HF_HUB_CACHE": "/tmp/b"}, "/tmp/b")):
            with self.subTest(extra=extra):
                env = dict(extra, HOME=home)
                self.assertEqual(S.hub_cache(env), want)
                for online in (True, False):
                    self.assertEqual(S.hub_env(env, online)["HF_HUB_CACHE"], want)

    def test_the_venv_and_the_models_extra_pin_the_same_exact_versions(self):
        p = os.path.join(str(ROOT), "pyproject.toml")
        if not os.path.exists(p):
            self.skipTest("no pyproject.toml beside the tests")
        with open(p, encoding="utf-8") as f:
            block = f.read().split("\nmodels = [", 1)[1].split("\n]", 1)[0]
        pins = re.findall(r'^\s*"([^"]+)"', block, re.M)
        self.assertEqual(pins, list(S.VENV_PINS))
        for pin_ in pins:
            self.assertRegex(pin_, r"^[A-Za-z0-9_.-]+(\[[a-z,]+\])?==[0-9][0-9A-Za-z.]*$")
        self.assertIn("huggingface-hub==1.33.0", pins, "the models step calls it directly")

    def test_hub_code_against_a_stand_in_module(self):
        d = os.path.realpath(tempfile.mkdtemp(prefix="hf-sm-hub-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, d, True)
        log = os.path.join(d, "log.jsonl")
        with open(os.path.join(d, "modules.json"), "w") as f:
            f.write("[]")
        with open(os.path.join(d, "huggingface_hub.py"), "w") as f:
            f.write("import json, os\n"
                    "def _log(*a):\n"
                    "    with open(os.environ['STUB_LOG'], 'a') as f:\n"
                    "        f.write(json.dumps(list(a)) + '\\n')\n"
                    "class _F(object):\n"
                    "    def __init__(self, path, size):\n"
                    "        self.path, self.size = path, size\n"
                    "class HfApi(object):\n"
                    "    def list_repo_tree(self, repo, recursive=False, revision=None):\n"
                    "        _log('list', repo, revision, recursive)\n"
                    "        return [_F('config.json', 2), _F('modules.json', 2), _F('model.safetensors', 9),\n"
                    "                _F('onnx/model.onnx', 99)]\n"
                    "def hf_hub_download(repo, filename, revision=None):\n"
                    "    _log('file', repo, filename, revision)\n"
                    "    return os.path.abspath(filename)\n"
                    "def snapshot_download(repo, revision=None, allow_patterns=None):\n"
                    "    _log('download', repo, revision, allow_patterns, os.environ.get('HF_HUB_OFFLINE'))\n"
                    "    return '/cache/' + repo\n"
                    "def try_to_load_from_cache(repo, filename, revision=None):\n"
                    "    _log('resolve', repo, filename, revision)\n"
                    "    return '/cache/c.json' if os.environ.get('STUB_HIT') == '1' else None\n")

        def run(*args, **env):
            e = {"PATH": "/usr/bin:/bin", "STUB_LOG": log, "PYTHONDONTWRITEBYTECODE": "1"}
            e.update(env)
            return subprocess.run([sys.executable, "-B", "-c", S.HUB_CODE] + list(args), cwd=d, env=e,
                                  capture_output=True, text=True, timeout=60)
        r = run("download", "org/model", "0123456789abcdef")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "/cache/org/model"), r.stderr)
        self.assertEqual(run("resolve", "org/model", "0123456789abcdef", STUB_HIT="1").returncode, 0)
        r = run("resolve", "org/model", "0123456789abcdef")
        self.assertEqual(r.returncode, 1)
        self.assertIn("doesn't resolve offline", r.stderr)
        self.assertNotEqual(run("upload", "org/model", "x").returncode, 0)
        with open(log) as f:
            got = [json.loads(line) for line in f]
        self.assertEqual(got, [["list", "org/model", "0123456789abcdef", True],
                               ["file", "org/model", "modules.json", "0123456789abcdef"],
                               ["download", "org/model", "0123456789abcdef",
                                ["config.json", "model.safetensors", "modules.json"], None],
                               ["resolve", "org/model", "config.json", "0123456789abcdef"],
                               ["resolve", "org/model", "config.json", "0123456789abcdef"]])


class TestTheHealthAlertNamesTheStep(unittest.TestCase):
    def test_missing_weights_name_the_command_and_the_step_quiets_it(self):
        t = Tree(self)
        t.profile(tier="small", models={"embedder": SMALL, "reranker": None})
        r, weights = t.run("--job")
        self.assertEqual(len(weights), 1, r.stdout + r.stderr)
        self.assertIn("`hayfind setup --models`", weights[0])
        self.assertNotIn("install.sh", r.stdout + r.stderr)
        w = HubWorld(self)
        r = w.setup("--no-deploy", "--models", HAYFIND_PROFILE=t.prof, HF_HOME=t.hf)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r, weights = t.run("--job")
        self.assertEqual(weights, [], r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
