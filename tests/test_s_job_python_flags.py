"""test_s_job_python_flags.py: the background jobs' scripts run /usr/bin/python3 isolated, every time.

    scripts/run-tests.sh test_s_job_python_flags

The index job (run_job.sh, job_steps.sh), the freshness check and the deploy run under bash, which holds the
Mac's file permissions, and every Python they start inherits them. So each call of the system Python there
passes -I -B, as the scheduler's always did: no PYTHON* variable, no user site-packages (no .pth file runs and no
user-installed distribution's entry points are seen), no script folder or working folder on sys.path, and no
bytecode written.

- every place those scripts run /usr/bin/python3, by its path or through the $PY variable that holds it, passes
  -I -B first (read from the scripts' text; comment lines aside);
- a .pth file in the user site-packages of a temp $HOME, which /usr/bin/python3 would run at start-up without -I,
  never runs when the freshness check raises an alert (its notify call), in the daily run and the job's.

Each run copies the package into a temp tree with a temp HOME, state folder and model cache, under the fake-model
hooks and dry mail. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import re
import subprocess
import unittest

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_job_python_flags")

from test_s_freshness_models import Tree   # noqa: E402

SCRIPTS = ("run_job.sh", "job_steps.sh", "freshness_check.sh", "deploy.sh")
SYSTEM_PY = "/usr/bin/python3"
CALL = re.compile(r'(?<![\w/$={])(?:/usr/bin/python3|"\$PY"|\$PY\b)')
COMMENT = re.compile(r"(?:^|\s)#(?:\s.*)?$")          # a comment line, or a comment after a command


def calls(name):
    """(line number, the line, what follows the call) of every call of the system Python in a script, comments
    aside."""
    out = []
    for n, line in enumerate((LIBEXEC / name).read_text(encoding="utf-8").splitlines(), 1):
        line = COMMENT.sub("", line)
        for m in CALL.finditer(line):
            out.append((n, line, line[m.end():]))
    return out


class TestFlags(unittest.TestCase):
    def test_py_holds_the_system_python(self):
        found = 0
        for name in SCRIPTS:
            text = (LIBEXEC / name).read_text(encoding="utf-8")
            for value in re.findall(r"^\s*PY=(\S+)", text, re.M):
                found += 1
                self.assertEqual(value, SYSTEM_PY, name)
        self.assertGreaterEqual(found, 1)

    def test_every_system_python_call_is_isolated(self):
        seen = 0
        for name in SCRIPTS:
            for n, line, rest in calls(name):
                seen += 1
                with self.subTest(script=name, line=n):
                    self.assertRegex(rest, r"^\s+-I\s+-B(\s|$)", "%s:%d runs the system Python without -I -B: %s"
                                     % (name, n, line.strip()))
        self.assertGreaterEqual(seen, 20)


class TestUserSite(unittest.TestCase):
    def user_site(self, home):
        r = subprocess.run([SYSTEM_PY, "-I", "-B", "-c", "import site; print(site.getusersitepackages())"],
                           env={"HOME": home, "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        path = r.stdout.strip()
        self.assertTrue(path.startswith(home + os.sep), path)
        return path

    def test_a_pth_file_in_the_user_site_never_runs_in_the_freshness_check(self):
        t = Tree(self)
        t.profile(tier="large", models={"embedder": "nemotron3-8b", "challenger": "f2llm-v2-4b",
                                        "reranker": "nemotron35-rerank-8b"})   # no weights: an alert
        site = self.user_site(t.home)
        os.makedirs(site)
        mark = os.path.join(t.root, "pth-ran")
        with open(os.path.join(site, "zz-probe.pth"), "w") as f:
            f.write("import os; open(%r, 'a').write('ran\\n')\n" % mark)
        for mode in ([], ["--job"]):
            with self.subTest(mode=mode):
                r, weights = t.run(*mode)
                self.assertEqual(len(weights), 1, r.stdout + r.stderr)           # the alert's notify call ran
                self.assertFalse(os.path.exists(mark), "a .pth in the user site ran: " + r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
