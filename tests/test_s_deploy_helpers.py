"""test_s_deploy_helpers.py: the owner's helpers reach the deploy through a plug-in's DEPLOY_FILES, on the system
Python (3.9).

    scripts/run-tests.sh test_s_deploy_helpers

test_s_cli's World lays the package out in the owner's engine layout, with stub helpers at the places the owner's
plug-in folder (_owner) names in DEPLOY_FILES, and names that folder in its profile. There:
- the deploy holds every helper the plug-in names, at the paths its routes, page fetcher and mailer read, and not
  the sweep's list, which nothing reads any more;
- a deploy redeploying itself, because its source is gone, keeps the helpers it holds: up to date, nothing dropped;
- a second plug-in folder whose DEPLOY_FILES names one of those paths aborts the deploy, and the current code stays.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_deploy_helpers")

from hayfind import common as C          # noqa: E402
import _owner                            # noqa: E402
from test_s_cli import World             # noqa: E402
from test_s_layout import vendored_list_name   # noqa: E402


def helper_paths():
    """The helpers' paths in code/, as the owner's plug-in names them in DEPLOY_FILES; the ones the page routes and
    fetcher read (their *_script functions) among them."""
    names = sorted(_owner.deploy_sources())
    pages = _owner.plugin("owner_pages")
    read = sorted(str(getattr(pages, n)().relative_to(C.P.code)) for n in dir(pages) if n.endswith("_script"))
    assert len(read) >= 3 and set(read) <= set(names), (read, names)
    return names


@_owner.needs_owner
class TestHelpers(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def deploy(self, script=None):
        return subprocess.run(["/bin/bash", str(script or self.w.libexec / "deploy.sh")], env=self.w.env(),
                              capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)

    def deployed(self):
        return json.loads((self.w.ls / "code" / "DEPLOYED.json").read_text())

    def test_the_deploy_holds_the_helpers_fetch_reads_and_not_the_sweep_list(self):
        r = self.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        sources = self.deployed()["sources"]
        for rel in helper_paths():
            self.assertIn(rel, sources)
            self.assertTrue((self.w.ls / "code" / rel).is_file(), rel)
        self.assertNotIn("vendor/" + vendored_list_name(), sources)
        self.assertEqual([s for s in sources if s.startswith("vendor/") and s not in helper_paths()], [],
                         "vendor/ holds only the helpers the plug-in declares")

    def test_a_deploy_redeploying_itself_keeps_its_helpers(self):
        self.assertEqual(self.deploy().returncode, 0)
        first = os.readlink(str(self.w.ls / "code"))
        shutil.rmtree(str(self.w.pkg))                                     # the source is gone
        r = self.deploy(self.w.ls / "code" / "hayfind" / "libexec" / "deploy.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("up to date", r.stdout, r.stdout + r.stderr)
        self.assertEqual(os.readlink(str(self.w.ls / "code")), first)
        for rel in helper_paths():
            self.assertTrue((self.w.ls / "code" / rel).is_file(), rel)

    def test_a_plugin_naming_a_helpers_path_aborts_the_deploy(self):
        self.assertEqual(self.deploy().returncode, 0)
        first = os.readlink(str(self.w.ls / "code"))
        src = self.w.root / "other.py"
        src.write_text("# another file\n")
        plug = self.w.root / "plug"
        plug.mkdir()
        (plug / "mod.py").write_text("DEPLOY_FILES = %r\n" % {helper_paths()[0]: str(src)})
        prof = self.w.home / ".config" / "hayfind" / "profile.json"
        data = json.loads(prof.read_text())
        data["plugin_paths"] = list(data.get("plugin_paths") or []) + [str(plug)]
        prof.write_text(json.dumps(data))
        r = self.deploy()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("DEPLOY_FILES names %r, which " % helper_paths()[0], r.stderr)
        self.assertIn("names too", r.stderr)
        self.assertEqual(os.readlink(str(self.w.ls / "code")), first)


if __name__ == "__main__":
    unittest.main()
