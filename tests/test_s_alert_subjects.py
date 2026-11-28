"""test_s_alert_subjects.py: an alert's subject names the product once, in every backend, on /usr/bin/python3 (3.9).

    scripts/run-tests.sh test_s_alert_subjects

notify.alert gives every subject its prefix ("hayfind: " unless the profile or the backend names another), so a
caller's subject never names the product, which the prefix names once (collect's subjects name their step). So:
- no alert the package sends, from Python (collect's _alert, notify.alert) or from the job's shell scripts
  (hayfind-run notify, their alert functions), has a subject that starts with the product's name;
- collect's alert for a named root that isn't there reads "hayfind: collect couldn't find file" in the log, none,
  macos (a stand-in osascript) and smtp (a loopback port nothing listens on, or one the offline sandbox refuses)
  backends, as notify records it, and in the log backend's alerts.jsonl and the notification's title too; a denied
  root's reads "hayfind: collect couldn't read file"; a profile's own prefix replaces the product's, and an empty
  one leaves the subject alone.

The collect runs are subprocesses on this interpreter with a temp HOME and temp state (test_s_doctor's world,
stand-ins for tmutil, launchctl and osascript; no real notification or mail). test_v_alert_subjects runs the same
tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import ast
import glob
import json
import os
import re
import socket
import unittest

from _harness import PKG, require_temp_home   # noqa: E402

require_temp_home("test_s_alert_subjects")

from test_s_doctor_missing_root import Home   # noqa: E402

PRODUCT = "hayfind"
RECORDER = """#!/usr/bin/python3 -I
import json, os, sys
with open(os.environ["_REC"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
"""


def _head(node, funcs):
    """The literal text a subject expression starts with, or None: a string, a %-format or .format() of one, an
    f-string's first part, or the first item of the tuple a called function of this module returns."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return _head(node.left, funcs)
    if isinstance(node, ast.JoinedStr) and node.values:
        return _head(node.values[0], funcs)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return _head(node.func.value, funcs)
    if isinstance(node, ast.Starred) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name):
        out = []
        for r in ast.walk(funcs.get(node.value.func.id) or ast.Module(body=[], type_ignores=[])):
            if isinstance(r, ast.Return) and isinstance(r.value, ast.Tuple) and r.value.elts:
                out += _head(r.value.elts[0], funcs) or []
        return out or None
    return None


def python_subjects():
    """[(file, line, subject's literal start)] of every alert call in the package: _alert(kind, subject, …) and
    <x>.alert(kind, subject, …); a subject that isn't literal at its start is listed as None, but for a name or an
    item passed on as it came (collect's _alert to notify.alert, notify's own command line), whose callers are the
    ones listed."""
    out = []
    for path in sorted(glob.glob(str(PKG / "**" / "*.py"), recursive=True)):
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call) or len(n.args) < 2:
                continue
            f = n.func
            if (isinstance(f, ast.Name) and f.id == "_alert") or (isinstance(f, ast.Attribute) and f.attr == "alert"):
                if isinstance(n.args[1], (ast.Name, ast.Subscript)):
                    continue
                for h in _head(n.args[1], funcs) or [None]:
                    out.append((os.path.relpath(path, str(PKG)), n.lineno, h))
    return out


SHELL_ALERT = re.compile(r'(?:^|\|\||&&|;)\s*alert\s+(?:[a-z][a-z-]*\s+)?"([^"]*)"')
SHELL_NOTIFY = re.compile(r'\bnotify\s+[a-z][a-z-]*\s+"([^"]*)"')


def shell_subjects():
    """[(file, line, subject)] of every alert the job's shell scripts send: their alert functions' calls and
    hayfind-run notify KIND SUBJECT."""
    out = []
    for path in sorted(glob.glob(str(PKG / "libexec" / "*"))):
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                if line.lstrip().startswith("#"):
                    continue
                for m in list(SHELL_ALERT.finditer(line)) + list(SHELL_NOTIFY.finditer(line)):
                    if not m.group(1).startswith("$"):        # an alert function passing its caller's on
                        out.append((os.path.basename(path), i, m.group(1)))
    return out


class TestEveryCaller(unittest.TestCase):
    def test_no_python_subject_names_the_product(self):
        found = python_subjects()
        files = {f for f, _, _ in found}
        self.assertTrue({"collect.py", "derived.py", "report.py"} <= files, found)
        self.assertGreaterEqual(len(found), 8, found)          # collect's six, derived's and the report's
        self.assertEqual([x for x in found if x[2] is None], [], "a subject that doesn't start with its text")
        self.assertEqual([x for x in found if x[2].lower().lstrip().startswith(PRODUCT)], [])
        collect = sorted(h.split(" ")[0] for f, _, h in found if f == "collect.py")
        self.assertEqual(set(collect), {"collect"}, collect)    # each of collect's names its step

    def test_no_shell_subject_names_the_product(self):
        found = shell_subjects()
        self.assertTrue({"freshness_check.sh", "run_job.sh", "job_steps.sh"} <= {f for f, _, _ in found}, found)
        self.assertGreaterEqual(len(found), 9, found)
        self.assertEqual([x for x in found if x[2].lower().lstrip().startswith(PRODUCT)], [])


def closed_port():
    """A loopback port nothing listens on: one just bound and let go; 9 (discard, never served on a Mac) where
    binding is refused, as under the offline sandbox, which refuses the connect too."""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    except OSError:
        return 9
    finally:
        s.close()


class TestEveryBackend(unittest.TestCase):
    def setUp(self):
        self.w = Home(self)
        self.rec = os.path.join(self.w.root, "osascript-calls.jsonl")
        self.osascript = os.path.join(self.w.root, "osascript-stand-in")
        with open(self.osascript, "w") as f:
            f.write(RECORDER)
        os.chmod(self.osascript, 0o755)

    def collect(self, notify, *roots):
        """A collect run, no dry run, whose alert goes out through `notify` (the profile's notify object); the
        subjects notify recorded in the event log (with the backend that handled each)."""
        self.w.clear_alerts()
        logs = os.path.join(self.w.state, "logs")
        for n in os.listdir(logs) if os.path.isdir(logs) else ():
            os.unlink(os.path.join(logs, n))
        prof = self.w.with_roots(*roots, notify=notify)
        r = self.w.hf("collect", "--json", HAYFIND_PROFILE=prof, HAYFIND_DRY_MAIL=None, _REC=self.rec,
                      _HAYFIND_OSASCRIPT=self.osascript)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        out = []
        for n in sorted(os.listdir(os.path.join(self.w.state, "logs"))):
            if n.startswith("events-"):
                with open(os.path.join(self.w.state, "logs", n)) as f:
                    out += [(e["backend"], e["subject"]) for e in map(json.loads, f.read().splitlines())
                            if e.get("kind") == "alert" and "backend" in e]
        return out

    def assert_once(self, subject):
        self.assertEqual(subject.lower().count(PRODUCT), 1, subject)

    def test_a_missing_root_in_every_backend(self):
        want = "hayfind: collect couldn't find file"
        backends = {"log": {}, "none": {}, "macos": {},
                    "smtp": {"smtp": {"host": "127.0.0.1", "port": closed_port(), "from": "a@example.invalid",
                                      "to": "b@example.invalid"}}}
        for name, extra in sorted(backends.items()):
            with self.subTest(backend=name):
                got = self.collect(dict(extra, backend=name), self.w.path("root-gone"))
                self.assertEqual(got, [(name, want)])
                self.assert_once(got[0][1])
                if name == "log":
                    with open(os.path.join(self.w.state, "logs", "alerts.jsonl")) as f:
                        self.assertEqual([json.loads(x)["subject"] for x in f.read().splitlines()], [want])
                if name == "macos":
                    with open(self.rec) as f:
                        title = json.loads(f.read().splitlines()[-1])[6]
                    self.assertEqual(title, want)

    def test_a_denied_root(self):
        if os.geteuid() == 0:
            self.skipTest("root lists any folder")
        got = self.collect({"backend": "log"}, self.w.folder("root-shut", mode=0))
        self.assertEqual(got, [("log", "hayfind: collect couldn't read file")])

    def test_a_profiles_own_prefix(self):
        for prefix, want in (("Index: ", "Index: collect couldn't find file"), ("", "collect couldn't find file")):
            with self.subTest(prefix=prefix):
                got = self.collect({"backend": "log", "subject_prefix": prefix}, self.w.path("root-gone"))
                self.assertEqual(got, [("log", want)])


if __name__ == "__main__":
    unittest.main()
