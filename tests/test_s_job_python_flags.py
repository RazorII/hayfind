"""test_s_job_python_flags.py: the background jobs' scripts run /usr/bin/python3 isolated, every time.

    scripts/run-tests.sh test_s_job_python_flags

The index job (run_job.sh, job_steps.sh), the freshness check and the deploy run under bash, which holds the
Mac's file permissions, and every Python they start inherits them. So each call of the system Python there
passes -I -B, as the scheduler's always did: no PYTHON* variable, no user site-packages (no .pth file runs and no
user-installed distribution's entry points are seen), no script folder or working folder on sys.path, and no
bytecode written.

- every place those scripts run /usr/bin/python3, by its path or through a variable that holds it ($PY, or any
  other variable set to it or to such a variable, written $NAME, "$NAME", ${NAME} or "${NAME}"), passes -I -B
  first (read from the scripts' text; comment lines aside), and the check itself sees each of those spellings in
  an invented script;
- a .pth file in the user site-packages of a temp $HOME, which /usr/bin/python3 would run at start-up without -I,
  never runs when the freshness check raises an alert (its notify call), in the daily run and the job's.

Each run copies the package into a temp tree with a temp HOME, state folder and model cache, under the fake-model
hooks and dry mail. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_job_python_flags")

from test_s_freshness_models import Tree   # noqa: E402

SCRIPTS = ("run_job.sh", "job_steps.sh", "freshness_check.sh", "deploy.sh")
SYSTEM_PY = "/usr/bin/python3"
COMMENT = re.compile(r"(?:^|\s)#(?:\s.*)?$")          # a comment line, or a comment after a command
ASSIGN = re.compile(r"""^\s*(?:(?:export|local|readonly|declare(?:\s+-\w+)*)\s+)?"""
                    r"""([A-Za-z_]\w*)=(["']?)(\S*?)\2(?:\s|;|$)""")   # NAME=value, NAME="value", local NAME=...


def _lines(name):
    return [COMMENT.sub("", line) for line in (LIBEXEC / name).read_text(encoding="utf-8").splitlines()]


def system_python_names(*names):
    """PY and every variable these scripts (and `names`) set to the system Python or to such a variable, so a
    script that sources another one is read with its names too."""
    assigned = []
    for name in SCRIPTS + names:
        if (LIBEXEC / name).is_file():
            assigned += [m.group(1, 3) for m in map(ASSIGN.match, _lines(name)) if m]
    out, grew = {"PY"}, True
    while grew:
        grew = False
        for var, value in assigned:
            if var not in out and (value == SYSTEM_PY or (value.startswith("$") and value.strip("${}") in out)):
                out.add(var)
                grew = True
    return out


def call_pattern(names):
    alt = "|".join(sorted(re.escape(v) for v in names))
    return re.compile(r'(?<![\w/$={])(?<!=")(?:/usr/bin/python3|"\$(?:%s)"|"\$\{(?:%s)\}"|\$\{(?:%s)\}|\$(?:%s)\b)'
                      % (alt, alt, alt, alt))


def calls(name):
    """(line number, the line, what follows the call) of every call of the system Python in a script, comments
    aside: by its path, or through a variable that holds it (system_python_names), written $NAME, "$NAME",
    ${NAME} or "${NAME}"; an assignment's value is not a call."""
    call = call_pattern(system_python_names(name))
    out = []
    for n, line in enumerate(_lines(name), 1):
        for m in call.finditer(line):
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


class TestCallCheck(unittest.TestCase):
    """The call check reads every spelling of the system Python a script can use, in an invented script."""

    TEXT = "\n".join([
        'PY=/usr/bin/python3',                       # 1  assignments are not calls
        'SYS_PY="/usr/bin/python3"',                 # 2
        'ALIAS="$SYS_PY"',                           # 3
        'X=$(/usr/bin/python3 -c pass)',             # 4  calls, none isolated
        '"$PY" -c pass',                             # 5
        '$PY -c pass',                               # 6
        '"${PY}" -c pass',                           # 7
        '${PY} -c pass',                             # 8
        '"$SYS_PY" -c pass',                         # 9
        '${SYS_PY} -c pass',                         # 10
        '$ALIAS -c pass',                            # 11
        '"${ALIAS}" -I -B -c pass',                  # 12 isolated
        'echo done  # "$PY" in a comment',           # 13
        'PYTHONX=1 "$PYTHONX" -c pass',              # 14 another variable
        '',
    ])

    def test_every_spelling_is_a_call(self):
        tmp = tempfile.mkdtemp(prefix="hf-jpf-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "invented.sh"), "w") as f:
            f.write(self.TEXT)
        with mock.patch(__name__ + ".LIBEXEC", Path(tmp)):
            got = calls("invented.sh")
        self.assertEqual([n for n, line, rest in got], list(range(4, 13)), got)
        isolated = [n for n, line, rest in got if re.match(r"^\s+-I\s+-B(\s|$)", rest)]
        self.assertEqual(isolated, [12], got)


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
