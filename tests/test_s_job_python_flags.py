"""test_s_job_python_flags.py: the background jobs' scripts run /usr/bin/python3 isolated, every time.

    scripts/run-tests.sh test_s_job_python_flags

The index job (run_job.sh, job_steps.sh), the freshness check, the deploy and the full build (build_full.sh) run
under bash, which holds the Mac's file permissions, and every Python they start inherits them. So each call of the
system Python there passes -I -B, as the scheduler's always did: no PYTHON* variable, no user site-packages (no
.pth file runs and no user-installed distribution's entry points are seen), no script folder or working folder on
sys.path, and no bytecode written.

- every script in libexec/ is read (a new one included), and the five known job scripts are among them;
- every place those scripts run /usr/bin/python3, by its path, as a bare `python3`, or through a variable that
  holds it ($PY, or any other variable set to it or to such a variable, written $NAME, "$NAME", ${NAME} or
  "${NAME}"), passes -I -B first (read from the scripts' text; comment lines aside), and the check itself sees each
  of those spellings in an invented script;
- no script runs a launcher (libexec/hayfind or hayfind-run, by its path or through a variable set to it, such as $CLI
  and $MODRUN, a default or a check in its braces included) as a command of its own, directly, as the condition of if,
  elif, while or until, in a brace group, as the first command of a case arm (its pattern quoted or escaped, a space
  inside included), behind nohup, command, env, timeout, exec, time, nice, caffeinate, taskpolicy, xargs, sudo or arch
  (by name or path, with their options, long ones with their value as the next word, and an end-of-options --), or
  through the job's `run NAME` step: its `#!/usr/bin/env python3` line would start the system Python without -I -B;
  the check sees each such spelling, and leaves alone a launcher handed to an interpreter, in an invented script, and
  finds each further spelling on its own in a planted one;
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

KNOWN = ("build_full.sh", "deploy.sh", "freshness_check.sh", "job_steps.sh", "run_job.sh")
SCRIPTS = tuple(sorted(p.name for p in LIBEXEC.glob("*.sh")))    # every job script, a new one included
SYSTEM_PY = "/usr/bin/python3"
LAUNCHERS = ("hayfind", "hayfind-run")                            # each starts on #!/usr/bin/env python3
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
    return re.compile(r'(?<![\w/$={])(?<!=")(?:/usr/bin/python3|python3(?![\w.-])|"\$(?:%s)"|"\$\{(?:%s)\}"|'
                      r'\$\{(?:%s)\}|\$(?:%s)\b)' % (alt, alt, alt, alt))


def calls(name):
    """(line number, the line, what follows the call) of every call of the system Python in a script, comments
    aside: by its path, as a bare python3, or through a variable that holds it (system_python_names), written
    $NAME, "$NAME", ${NAME} or "${NAME}"; an assignment's value is not a call."""
    call = call_pattern(system_python_names(name))
    out = []
    for n, line in enumerate(_lines(name), 1):
        for m in call.finditer(line):
            out.append((n, line, line[m.end():]))
    return out


# Where a word starts a command: a line's start, after ; & | ( then do else elif if while until exec time ! or {, an
# unescaped ` or $(, after a case arm's pattern and its closing ) (a pattern's words may be quoted or escaped, a space
# inside included), or as the command the job's `run NAME` step runs; then any NAME=value words (a value with no $(
# or ` in it) and the prefix commands nohup, command, env, timeout, exec, time, nice, caffeinate, taskpolicy, xargs,
# sudo and arch (by name or by any path, with their options, a bare -- among them, and timeout's duration), before
# it, in any order. A prefix's option takes the next word as its value only when it is one of the options that take
# a value (nice -n, caffeinate -t, xargs -I, sudo -u or --user, env -u, timeout -s, exec -a, ...): any other is a
# flag, so the word after it is the command. command takes only -p, time (/usr/bin/time's) -a, -h, -l, -p and
# -o FILE, exec only -c, -l and -a NAME, and arch its own: -arch NAME, -e NAME=VALUE, -d NAME and any other one-dash
# word (-x86_64, -arm64e, -32).
WORD = r"""(?:"[^"]*"|'[^']*'|\\.|[^\s()|;&<>"'\\])+"""
CASE_ARM = r"""(?:^|;;&?|;&|\bin\s)\s*\(?\s*%s(?:\s*\|\s*%s)*\s*\)""" % (WORD, WORD)
VALUE = r"""(?:"[^"]*"|'[^']*'|[^\s;&|()]+)"""
# name: (its short options that take a value, its long options that take a value, its short flags (None: any other
# letter), the words it takes before the command)
PREFIXES = {
    "caffeinate": ("tw", (), None, 0),
    "command": ("", (), "p", 0),
    "env": ("CLPSUu", ("chdir", "split-string", "unset"), None, 0),
    "exec": ("a", (), "cl", 0),
    "nice": ("n", ("adjustment",), None, 0),
    "nohup": ("", (), "", 0),
    "sudo": ("CDcghpRrTtUu", ("chdir", "chroot", "close-from", "command-timeout", "group", "host", "other-user",
                               "prompt", "role", "type", "user"), None, 0),
    "taskpolicy": ("dgcpmjPStl", (), None, 0),
    "time": ("o", (), "ahlp", 0),
    "timeout": ("ks", ("kill-after", "signal"), None, 1),
    "xargs": ("EIJLnPRSs", ("arg-file", "delimiter", "eof", "max-args", "max-chars", "max-lines", "max-procs",
                            "process-slot-var"), None, 0),
}
ARCH_OPTION = r"""(?:-arch\s+%s|-[de]\s*%s|-\w+|--)""" % (VALUE, VALUE)


def _prefix(name, values, longs, flags, operands):
    opts = [r"""--(?:[\w-]+(?:=\S*)?)?"""]
    if longs:
        opts.append(r"""--(?:%s)\s+%s""" % ("|".join(re.escape(x) for x in longs), VALUE))
    if flags is None:
        opts.append(r"""-[^\s;&|()=%s-]*(?:[%s]\s*%s)?""" % (values, values, VALUE) if values else
                    r"""-[^\s;&|()=-]*""")
    else:
        if flags:
            opts.append(r"""-[%s]+""" % flags)
        if values:
            opts.append(r"""-%s[%s]\s*%s""" % ("[%s]*" % flags if flags else "", values, VALUE))
    return (r"""(?:[^\s"';&|()=]*/)?%s(?:\s+(?:%s))*%s"""
            % (name, "|".join(opts), r"""\s+%s""" % VALUE * operands))


PREFIX = "(?:%s)" % "|".join([_prefix(n, *v) for n, v in sorted(PREFIXES.items())] +
                             [r"""(?:[^\s"';&|()=]*/)?arch(?:\s+%s)*""" % ARCH_OPTION])
COMMAND_START = (r"""(?:^|[;&|(]|(?<!\\)`|(?<!\\)\$\(|\b(?:then|do|else|elif|if|while|until|exec|time)\s|!\s|"""
                 r"""(?<![$\w])\{\s|\brun\s+[\w.-]+\s|""" + CASE_ARM + r""")\s*"""
                 r"""(?:(?:[A-Za-z_]\w*=(?:(?!\$\(|`)\S)*|""" + PREFIX + r""")\s+)*""")


def var_ref(names):
    """A pattern for a variable among `names` written as a word: $NAME, ${NAME}, or ${NAME} with a default, an
    alternative or a check in its braces (${NAME:-word}, ${NAME-word}, ${NAME:=word}, ${NAME:?}, ${NAME:+word}; the
    word may hold one ${...} of its own)."""
    alt = "|".join(sorted(re.escape(v) for v in names)) or "(?!)"
    return r"""\$\{(?:%s)(?::?[-=?+](?:\$\{[^{}]*\}|[^{}])*)?\}|\$(?:%s)\b""" % (alt, alt)


def launcher_names(*names):
    """Every variable these scripts (and `names`) set to a path whose last part is a launcher: CLI, MODRUN, ..."""
    files = "|".join(re.escape(x) for x in LAUNCHERS)
    out = set()
    for name in SCRIPTS + names:
        if (LIBEXEC / name).is_file():
            for m in map(ASSIGN.match, _lines(name)):
                if m and re.search(r"(?:^|/)(?:%s)$" % files, m.group(3)):
                    out.add(m.group(1))
    return out


def launcher_pattern(names):
    files = "|".join(re.escape(x) for x in LAUNCHERS)
    return re.compile(COMMAND_START + r"""(["']?)(?:%s|[^\s"';&|()=]*/(?:%s)|(?:%s))\1"""
                      r"""(?=\s|;|\)|$)""" % (var_ref(names), files, files))


def launcher_runs(name):
    """(line number, the line) of every place a script runs a launcher as a command of its own, comments aside."""
    run = launcher_pattern(launcher_names(name))
    return [(n, line) for n, line in enumerate(_lines(name), 1) if run.search(line)]


VENV_VALUE = re.compile(r"""HAYFIND_VENV_PYTHON|/venv/bin/python[\d.]*(?=[}"'\s]|$)""")


def venv_python_names(*names):
    """HAYFIND_VENV_PYTHON and every variable these scripts (and `names`) set to the model environment's Python (a
    value naming HAYFIND_VENV_PYTHON or a .../venv/bin/python path, as VENV's default does) or to such a variable."""
    assigned = []
    for name in SCRIPTS + names:
        if (LIBEXEC / name).is_file():
            assigned += [m.group(1, 3) for m in map(ASSIGN.match, _lines(name)) if m]
    out, grew = {"HAYFIND_VENV_PYTHON"}, True
    while grew:
        grew = False
        for var, value in assigned:
            if var not in out and (VENV_VALUE.search(value) or (value.startswith("$") and value.strip("${}") in out)):
                out.add(var)
                grew = True
    return out


def venv_calls(name):
    """(line number, the line, what follows the call) of every place a script runs the model environment's Python
    as a command, comments aside: through a variable that holds it (venv_python_names), written $NAME, "$NAME",
    ${NAME} or "${NAME}", a default or a check in the braces included (var_ref), or by a .../venv/bin/python path,
    at any place a command starts (COMMAND_START); a test such as [ -x "$VENV" ], a message naming it and an
    assignment are not calls."""
    call = re.compile(COMMAND_START + r"""(["']?)(?:%s|[^\s"';&|()=]*/venv/bin/python[\d.]*)\1"""
                      r"""(?=\s|;|\)|$)""" % var_ref(venv_python_names(name)))
    out = []
    for n, line in enumerate(_lines(name), 1):
        for m in call.finditer(line):
            out.append((n, line, line[m.end():]))
    return out


class TestFlags(unittest.TestCase):
    def test_every_job_script_is_read(self):
        self.assertEqual(sorted(set(KNOWN) - set(SCRIPTS)), [], SCRIPTS)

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

    def test_every_model_environment_call_is_isolated(self):
        seen = set()
        for name in SCRIPTS:
            for n, line, rest in venv_calls(name):
                seen.add(name)
                with self.subTest(script=name, line=n):
                    self.assertRegex(rest, r"^\s+-I\s+-B(\s|$)", "%s:%d runs the model environment's Python without "
                                     "-I -B: %s" % (name, n, line.strip()))
        self.assertEqual(sorted(seen), ["build_full.sh", "job_steps.sh"])

    def test_no_launcher_runs_on_its_own_first_line(self):
        for name in SCRIPTS:
            for n, line in launcher_runs(name):
                with self.subTest(script=name, line=n):
                    self.fail("%s:%d runs a launcher on its #!/usr/bin/env python3 line, not isolated: %s"
                              % (name, n, line.strip()))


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

    VENV_TEXT = "\n".join([
        'VENV="${HAYFIND_VENV_PYTHON:-$H/venv/bin/python}"',      # 1  assignments are not calls
        'MODEL_PY="$VENV"',                                       # 2
        '[ -x "$VENV" ] || exit 2',                               # 3  a test and a message are not calls
        'echo "no venv at $VENV"',                                # 4
        '"$VENV" x.py',                                           # 5  calls, none isolated
        '(cd "$HOME" && A=1 B=2 "$VENV" "$@")',                   # 6
        'exec "$VENV" "$@"',                                      # 7
        'run embed "${MODEL_PY}" x',                              # 8
        '"${HAYFIND_VENV_PYTHON}" x',                             # 9
        '$VENV -I -B x',                                          # 10 isolated
        '"$H/venv/bin/python" -I -B x',                           # 11
        '"$VENV" "$CODE/hayfind/libexec/hayfind-run" embed run',  # 12 not isolated
        'echo done  # "$VENV" in a comment',                      # 13
        '"${HAYFIND_VENV_PYTHON:-$H/venv/bin/python}" x',         # 14 a default or a check in the braces, not isolated
        '"${VENV:?}" x',                                          # 15
        '${MODEL_PY-$H/venv/bin/python} -I -B x',                 # 16 isolated
        '"${VENV:-${H}/venv/bin/python}" -I -B x',                # 17 isolated, a nested default
        'run embed "${VENV:+$VENV}" x',                           # 18 not isolated
        '[ -x "${VENV:-}" ] || echo "${VENV:?}"',                 # 19 a test and a message are not calls
        '',
    ])

    def test_every_spelling_of_the_model_environment_is_a_call(self):
        name = self.invented(self.VENV_TEXT)
        self.assertEqual(venv_python_names(name), {"HAYFIND_VENV_PYTHON", "VENV", "MODEL_PY"})
        got = venv_calls(name)
        self.assertEqual([n for n, line, rest in got], [5, 6, 7, 8, 9, 10, 11, 12, 14, 15, 16, 17, 18], got)
        self.assertEqual([n for n, line, rest in got if re.match(r"^\s+-I\s+-B(\s|$)", rest)], [10, 11, 16, 17], got)

    def invented(self, text):
        tmp = tempfile.mkdtemp(prefix="hf-jpf-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "invented.sh"), "w") as f:
            f.write(text)
        p = mock.patch(__name__ + ".LIBEXEC", Path(tmp))
        p.start()
        self.addCleanup(p.stop)
        return "invented.sh"

    def test_a_bare_python3_is_a_call(self):
        name = self.invented("\n".join(['python3 x.py',                 # 1 calls
                                         'x=$(python3 -c y)',            # 2
                                         'env python3 -I -B x.py',       # 3 isolated
                                         '/opt/x/python3.14 y',          # 4 neither
                                         'echo python3-config', '']))    # 5
        got = calls(name)
        self.assertEqual([n for n, line, rest in got], [1, 2, 3], got)
        self.assertEqual([n for n, line, rest in got if re.match(r"^\s+-I\s+-B(\s|$)", rest)], [3], got)

    # Each a launcher run as a command of its own (the line is flagged), or not (it isn't).
    LAUNCHED = ('"$CLI" collect', '$MODRUN notify job', '"${CLI}" gc', 'exec "$CLI" status',
                '"$HERE/hayfind-run" notify a b', '/x/code/hayfind/libexec/hayfind wait-ac',
                'cd x && hayfind search q', 'if true; then "$CLI" status; fi', 'x=$("$CLI" jobmeta get d)',
                'run collect "$CLI" collect', 'A=1 B="2" "$TOOL" x', 'f || "$MODRUN" notify job s b',
                'x=`hayfind status`', 'if "$CLI" status; then :; fi', 'elif "$CLI" x; then', 'while "$CLI" x; do',
                'until "$CLI" x', '{ "$CLI" gc; }', 'f() { "$CLI" gc; }', 'nohup "$CLI" gc &', 'command "$CLI" gc',
                'env "$CLI" gc', '/usr/bin/env "$CLI" gc', 'timeout 5 "$CLI" gc', 'nohup env A=1 "$MODRUN" x',
                'if ! "$CLI" x; then',
                # the first command of a case arm (build_full.sh's construct), and behind a prefix command
                '  76) "$CLI" wait-ac ;;', '  5) "$CODE/hayfind/libexec/hayfind" gpu wait-free ;;',
                '*) /x/libexec/hayfind-run notify a b ;;', '(7) "$CLI" x ;;', 'a|b) "$MODRUN" x ;;',
                'case "$1" in go) "$CLI" collect ;; esac', 'x) f ;; y) "$CLI" gc ;;', 'nice "$CLI" gc',
                'nice -n 10 "$CLI" gc', '/usr/bin/nice -n 5 "$MODRUN" notify a b', 'caffeinate -i "$CLI" collect',
                '/usr/bin/caffeinate -dims -t 3600 hayfind collect', 'taskpolicy -b "$CLI" collect',
                '/usr/bin/taskpolicy -c background "$CLI" x', '/usr/sbin/taskpolicy -b "$CLI" x',
                'ls | xargs "$CLI" forget', 'xargs -n 1 -P 2 "$CLI" forget',
                '/usr/bin/xargs -0 -I {} "$MODRUN" notify {} a', 'sudo "$CLI" gc',
                '/usr/bin/sudo -u nobody -E "$CLI" gc', 'nice -n 10 caffeinate -i nohup "$CLI" gc &',
                # behind a prefix's end of options
                'sudo -u bob -- "$CLI" x', 'nice -- "$CLI" x', 'xargs -- "$CLI" x', 'caffeinate -s -- "$CLI" x',
                '/usr/bin/nice -n 5 -- "$MODRUN" notify a b')
    NOT_LAUNCHED = ('CLI="$LIBEXEC/hayfind"', 'MODRUN="$LIBEXEC/hayfind-run"', 'TOOL=/x/libexec/hayfind',
                    '"$PY" -I -B "$CLI" collect', '/usr/bin/python3 -I -B "$H/code/hayfind/libexec/hayfind-run" x',
                    'run collect "$PY" -I -B "$CLI" a', 'run embed venv "$MODRUN" embed run',
                    'run_heavy replay "$MODRUN" replay run', '"$VENV" "$CODE/hayfind/libexec/hayfind-run" embed run',
                    'for f in "$HERE/hayfind-run" "$PKG/x.py"; do', '[ -f "$H/code/hayfind/notify.py" ]',
                    'echo "see hayfind setup"', 'echo done  # "$CLI" in a comment',
                    'echo "run \\`hayfind setup --venv\\`" >&2', 'x=$("$PY" "$CLI" jobmeta get d)',
                    'x=$("$PY" -I -B "$CLI" jobmeta get d)', 'if "$PY" -I -B "$CLI" status; then',
                    'while read -r line; do echo "$line"; done', 'nohup "$PY" -I -B "$CLI" gc &',
                    'env -i PATH=/usr/bin "$PY" -I -B "$CLI" x', 'timeout 5 "$PY" -I -B "$CLI" gc',
                    '{ echo "$CLI"; }', 'A=`date` "$PY" -I -B "$CLI" x', 'case "$rc" in',
                '  76) "$PY" -I -B "$CLI" wait-ac ;;',
                '    5)  say "busy"; "$PY" -I -B "$CODE/hayfind/libexec/hayfind" gpu wait-free ;;',
                '  *) echo "$CLI" ;;', 'nice -n 10 "$PY" -I -B "$CLI" x', 'caffeinate -i "$PY" -I -B "$CLI" collect',
                'ls | xargs "$PY" -I -B "$CLI" forget', '/usr/bin/sudo -u nobody "$PY" -I -B "$CLI" gc',
                '/usr/sbin/taskpolicy -b /usr/bin/python3 -I -B "$CLI" x', 'echo "nice $CLI"',
                'sudo -u bob -- "$PY" -I -B "$CLI" x', 'nice -- /usr/bin/python3 -I -B "$CLI" x')
    # A launcher handed to the system Python without -I -B is the call check's, not this one's.
    UNISOLATED_CALL = 'x=$("$PY" "$CLI" jobmeta get d)'

    def test_a_launcher_run_as_a_command_is_found(self):
        lines = ['CLI="$LIBEXEC/hayfind"', 'MODRUN="$LIBEXEC/hayfind-run"', 'TOOL=/x/libexec/hayfind']
        name = self.invented("\n".join(lines + list(self.LAUNCHED) + list(self.NOT_LAUNCHED) + [""]))
        self.assertEqual(launcher_names(name), {"CLI", "MODRUN", "TOOL"})
        found = [line for n, line in launcher_runs(name)]
        self.assertEqual([line.strip() for line in found], [line.strip() for line in self.LAUNCHED])
        unisolated = [line for n, line, rest in calls(name) if not re.match(r"^\s+-I\s+-B(\s|$)", rest)]
        self.assertIn(self.UNISOLATED_CALL, unisolated)

    # Each a launcher run as a command of its own: a case arm whose pattern is quoted or escaped with a space in it,
    # sudo's long options with their value as the next word, the prefixes nohup, command, env, timeout, exec and
    # time with their options, and arch with its own.
    MORE_LAUNCHED = ('"go now") "$CLI" collect ;;', "'a b'|c) \"$MODRUN\" notify a b ;;",
                     'case "$1" in "x y") "$CLI" gc ;; esac', '*" --retry "*) "$CLI" gc ;;', 'go\\ now) "$CLI" gc ;;',
                     'sudo --user bob "$CLI" gc', '/usr/bin/sudo --user nobody --group staff -- "$MODRUN" notify a b',
                     'env -i "$CLI" gc', '/usr/bin/env -i PATH=/usr/bin "$CLI" gc', 'env -u HOME "$CLI" gc',
                     'env -i -u A -- "$MODRUN" notify a b', 'command -p "$CLI" gc', 'timeout -s KILL 5 "$CLI" gc',
                     'timeout --signal TERM -k 2 60 "$MODRUN" notify a b', 'exec -a job "$CLI" gc',
                     'exec -c "$MODRUN" notify a b', 'time -p "$CLI" gc', '/usr/bin/time -p "$CLI" gc',
                     'if time -p "$CLI" x; then :; fi', '/usr/bin/time -l "$CLI" gc', 'time -h "$CLI" gc',
                     '/usr/bin/time -o t.txt "$CLI" gc', '/usr/bin/time -a -o t.txt -l "$MODRUN" notify a b',
                     '/usr/bin/time -lp "$CLI" gc', '/usr/bin/time -ao t.txt "$CLI" gc',
                     '/usr/bin/time -ot.txt "$CLI" gc', '/usr/bin/time -o t.txt -- "$CLI" gc',
                     'nohup env -i "$CLI" gc &', 'arch "$CLI" gc',
                     'arch -x86_64 "$CLI" gc', 'arch -arm64e "$CLI" gc',
                     '/usr/bin/arch -arch arm64 "$MODRUN" notify a b', 'arch -e A=1 -arm64 "$CLI" gc',
                     'arch -d HOME -arm64 hayfind collect', '"${CLI:-$LIBEXEC/hayfind}" gc', '${MODRUN:?} notify a b',
                     '"${CLI-${LIBEXEC}/hayfind}" gc', 'nice -n 5 "${CLI:+$CLI}" gc')
    MORE_NOT_LAUNCHED = ('"go now") "$PY" -I -B "$CLI" collect ;;',
                         '*" --retry "*) "$PY" -I -B "$CLI" jobmeta set d x ;;', 'command -v "$CLI" >/dev/null',
                         'command -V hayfind', 'sudo --user bob "$PY" -I -B "$CLI" gc', 'env -i "$PY" -I -B "$CLI" gc',
                         'env -u HOME /usr/bin/python3 -I -B "$CLI" gc', 'timeout -s KILL 5 "$PY" -I -B "$CLI" gc',
                         'exec -a job "$PY" -I -B "$MODRUN" notify a b', 'time -p "$PY" -I -B "$CLI" x',
                         '/usr/bin/time -l "$PY" -I -B "$CLI" x', 'time -a -o t.txt /usr/bin/python3 -I -B "$CLI" x',
                         'arch -arm64 /usr/bin/python3 -I -B "$CLI" x', 'echo "a b) $CLI"', 'echo "arch $CLI"',
                         '"$PY" -I -B "${CLI:-$LIBEXEC/hayfind}" gc', 'echo "${CLI:?}"', '[ -x "${MODRUN:-}" ]')

    def found_in_a_planted_script(self, line):
        tmp = tempfile.mkdtemp(prefix="hf-jpf-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "planted.sh"), "w") as f:
            f.write("\n".join(['CLI="$LIBEXEC/hayfind"', 'MODRUN="$LIBEXEC/hayfind-run"', line, ""]))
        with mock.patch(__name__ + ".LIBEXEC", Path(tmp)):
            return [found.strip() for n, found in launcher_runs("planted.sh")]

    def test_each_further_spelling_is_found_in_a_planted_script(self):
        for line in self.MORE_LAUNCHED:
            with self.subTest(line=line):
                self.assertEqual(self.found_in_a_planted_script(line), [line.strip()])
        for line in self.MORE_NOT_LAUNCHED:
            with self.subTest(line=line):
                self.assertEqual(self.found_in_a_planted_script(line), [])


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
