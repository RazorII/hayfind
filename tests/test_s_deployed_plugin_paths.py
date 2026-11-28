"""test_s_deployed_plugin_paths.py: run from a deploy, plugin_paths names the deployed copies.

    scripts/run-tests.sh test_s_deployed_plugin_paths

deploy.sh copies every plug-in folder the profile names into code/plugins/<id>/ and maps it in DEPLOYED.json's
"plugins". The deployed code reads the profile's plugin_paths as those copies (config.deployed_plugins), so a
launchd job never opens a plug-in folder in a synced or protected place; code outside a deploy reads the
folders as the profile names them, and a folder with no copy stays as it is.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from _harness import PKG, require_temp_home   # noqa: E402

require_temp_home("test_s_deployed_plugin_paths")

PROBE = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind import config, sources\n"
         "print(json.dumps([config.load().path_list('plugin_paths'), sources.plugin_paths(),"
         " config.effective()['plugin_paths']]))\n")


class TestDeployedPluginPaths(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-pp-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home, self.state = os.path.join(self.root, "h"), os.path.join(self.root, "st")
        for d in (self.home, self.state):
            os.mkdir(d, 0o700)
        self.src = os.path.join(self.root, "src")
        shutil.copytree(str(PKG), os.path.join(self.src, "hayfind"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        self.plug = os.path.join(self.root, "plug")
        self.other = os.path.join(self.root, "other")
        os.mkdir(self.plug)
        with open(os.path.join(self.plug, "mod.py"), "w") as f:
            f.write("X = 1\n")
        self.prof = os.path.join(self.root, "profile.json")
        with open(self.prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "plugin_paths": [self.plug]}, f)
        self.env = {"HOME": self.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HAYFIND_HOME": self.state,
                    "HAYFIND_PROFILE": self.prof, "HAYFIND_FAKE_MODELS": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run(["/bin/bash", os.path.join(self.src, "hayfind", "libexec", "deploy.sh")], env=self.env,
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def paths(self, root):
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", PROBE, root], env=self.env, capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_the_deploy_reads_its_copies_and_the_source_the_folders(self):
        copy = os.path.join(os.path.realpath(os.path.join(self.state, "code")), "plugins",
                            hashlib.sha256(self.plug.encode("utf-8")).hexdigest()[:12])
        self.assertTrue(os.path.isfile(os.path.join(copy, "mod.py")))
        self.assertEqual(self.paths(os.path.join(self.state, "code")), [[copy]] * 3)
        self.assertEqual(self.paths(self.src), [[self.plug]] * 3)

    def test_a_folder_with_no_copy_stays_as_named(self):
        os.mkdir(self.other)
        with open(self.prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "plugin_paths": [self.other]}, f)
        self.assertEqual(self.paths(os.path.join(self.state, "code")), [[self.other]] * 3)


if __name__ == "__main__":
    unittest.main()
