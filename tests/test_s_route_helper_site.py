"""test_s_route_helper_site.py: a route's helper runs without its interpreter's user site-packages.

    scripts/run-tests.sh test_s_route_helper_site

fetch.run_helper starts a plug-in route's helper script on the route's own interpreter, inside page fetching, which
the index job runs under the Mac's file permissions. That interpreter need not be a venv: the system Python or a
Homebrew one reads the user site-packages of $HOME at start-up, where a .pth file runs code before the helper does.
So the helper runs with -s:

- a .pth file in the interpreter's user site-packages under a temp $HOME never runs, and the helper sees the user
  site turned off;
- the helper's own folder stays first on sys.path, so a module beside it still imports (which -I would break);
- the clean environment's PYTHONDONTWRITEBYTECODE still holds (which -E would drop): no bytecode beside the helper.

The interpreter is /usr/bin/python3, a stand-in for a route's own interpreter outside a venv; the helper and the
module beside it are invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import require_temp_home   # noqa: E402

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_route_helper_site")

from hayfind import fetch as L             # noqa: E402

SYSTEM_PY = "/usr/bin/python3"

HELPER = '''
import json
import site
import sys

import beside_helper

print(json.dumps({"user_site": bool(site.ENABLE_USER_SITE), "no_user_site": sys.flags.no_user_site,
                  "beside": beside_helper.VALUE, "first": sys.path[0], "args": sys.argv[1:]}))
'''


class TestRouteHelperSite(unittest.TestCase):
    def setUp(self):
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-rh-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        self.home = self.dir / "home"
        self.home.mkdir(mode=0o700)
        self.plugins = self.dir / "plugins"
        self.plugins.mkdir()
        self.helper = self.plugins / "_probe_helper.py"
        self.helper.write_text(HELPER, encoding="utf-8")
        (self.plugins / "beside_helper.py").write_text("VALUE = 'beside'\n", encoding="utf-8")
        self.mark = self.dir / "pth-ran"
        site = self.user_site()
        os.makedirs(site)
        with open(os.path.join(site, "zz-probe.pth"), "w") as f:
            f.write("import os; open(%r, 'a').write('ran\\n')\n" % str(self.mark))

    def user_site(self):
        r = subprocess.run([SYSTEM_PY, "-I", "-B", "-c", "import site; print(site.getusersitepackages())"],
                           env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        path = r.stdout.strip()
        self.assertTrue(path.startswith(str(self.home) + os.sep), path)
        return path

    def run_helper(self):
        route = L.Route("probe", lambda *a: None, python=SYSTEM_PY)
        run = SimpleNamespace(budget=lambda seconds: (seconds, False))
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            rc, out, err, cut = L.run_helper(run, route, self.helper, ["--json", "x"], 60)
        self.assertEqual(rc, 0, err.decode("utf-8", "replace"))
        self.assertFalse(cut)
        return json.loads(out.decode("utf-8"))

    def test_the_stand_in_interpreter_reads_the_user_site_on_its_own(self):
        """Without the flag the .pth would run: the check below proves something."""
        r = subprocess.run([SYSTEM_PY, str(self.helper)], env={"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                                                               "PYTHONDONTWRITEBYTECODE": "1"},
                           cwd=str(self.home), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["user_site"])
        self.assertTrue(self.mark.exists())

    def test_a_pth_file_in_the_user_site_never_runs(self):
        got = self.run_helper()
        self.assertFalse(self.mark.exists(), "a .pth in the user site ran in the route's helper")
        self.assertFalse(got["user_site"])
        self.assertEqual(got["no_user_site"], 1)
        self.assertEqual(got["args"], ["--json", "x"])

    def test_a_module_beside_the_helper_imports_and_no_bytecode_is_written(self):
        got = self.run_helper()
        self.assertEqual(got["beside"], "beside")
        self.assertEqual(os.path.realpath(got["first"]), str(self.plugins))
        self.assertEqual(sorted(p.name for p in self.plugins.iterdir()), ["_probe_helper.py", "beside_helper.py"])


if __name__ == "__main__":
    unittest.main()
