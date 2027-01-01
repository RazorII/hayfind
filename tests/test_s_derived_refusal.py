"""test_s_derived_refusal.py: the re-derive commands that read originals refuse to start without their deny-lists, on
/usr/bin/python3 (3.9).

    scripts/run-tests.sh test_s_derived_refusal

`derived sample`, `gate` and `apply` read originals through the guard, as collect does, and the guard puts its
deny-lists together from the core's lists and the DENYLIST_EXTRA literals of the profile's plugin_paths
(docs/contracts.md 4.5). So, with a plug-in folder that isn't there or can't be listed, or a plug-in whose extras
can't be used:
- each of the three refuses as collect does: one line on stderr naming the cause and doctor's deny_lists check,
  exit 5, no traceback, nothing on stdout, from hayfind-run (the index job's way) and from `python -m`;
- it reads nothing: no converter runs (not even for its version), the store, the index, staging and the event log
  stay as they were, and with no store yet none is made;
- `derived check` and `derived status` behave as before (exit 0, status's answer unchanged), and `decide`, which reads
  no original, isn't refused; a usage error (a bad --n, or apply's bad --minutes) is still 2 and a missing state
  folder still 3;
- with the deny-lists in order, `sample` reads the queued original (the converter runs), so the check above can see
  a read;
- the index job judges gate's and apply's exit 5 a failure: only decide --rank's 5 is a deferral.

Every run is a subprocess on this interpreter with a temp HOME and temp state (test_s_doctor's world, stand-ins for
tmutil and launchctl); the queue is made with the store's own functions and an invented "PDF" (plain text) that fake
pdftotext and pdfinfo read. test_v_derived_refusal runs the same tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import unittest

from _harness import LIBEXEC, PKG, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_derived_refusal")

from test_s_doctor import Doctor, tools    # noqa: E402

BAD_EXTRA = 'DENYLIST_EXTRA = {"SAFARI_ALLOWED": ["History.db"]}\n'     # a list a plug-in may not add to
READERS = ("sample", "gate", "apply")

FAKE = r'''#!/usr/bin/python3 -IS
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
name = os.path.basename(sys.argv[0])
with open(os.path.join(here, "calls.log"), "a") as f:
    f.write(name + " " + " ".join(sys.argv[1:]) + "\n")
if sys.argv[1:] == ["-v"]:
    with open(os.path.join(here, "version")) as f:
        sys.stderr.write("%s version %s\n" % (name, f.read().strip()))
    sys.exit(0)
if name == "pdfinfo":
    sys.exit(0)
with open(sys.argv[-2], "rb") as f:
    sys.stdout.write(f.read().decode("utf-8", "replace"))
'''

# Run with the world's environment and good deny-lists: an invented PDF document made by pdftotext 1.0, then 2.0
# installed, so the store's queue holds it (derived.note moves the kind's producer).
SEED = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
from hayfind import derived as D
from hayfind.readers import files as F
version = os.path.join(sys.argv[2], "version")
db = C.open_index()
when = "2026-01-01T00:00:00+00:00"
db.execute("INSERT INTO documents(doc_id, source, title, born, content_hash, source_key, first_seen, last_seen) "
           "VALUES ('file:a.pdf', 'file', 'a', ?, 'h', 'k', ?, ?)", (when, when, when))
first = F.producer("pdf")
assert first and first["tool_version"] == "1.0", first
print(D.note("pdf", first, index=db))
db.execute("INSERT INTO doc_producer(doc_id, producer_key) VALUES ('file:a.pdf', ?)", (D.producer_key(first),))
db.commit()
with open(version, "w") as f:
    f.write("2.0\n")
print(D.note("pdf", F.producer("pdf"), index=db))
db.close()
"""


def sha(path):
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Home(Doctor):
    """A set-up state folder with a files root holding one invented PDF, fake converters, and profiles naming
    plug-in folders."""

    def __init__(self, case, seed=True):
        super(Home, self).__init__(case)
        self.case = case
        self.conv = os.path.join(self.root, "conv")
        os.mkdir(self.conv, 0o700)
        self.made = 0
        for n in ("pdftotext", "pdfinfo"):
            p = os.path.join(self.conv, n)
            with open(p, "w") as f:
                f.write(FAKE)
            os.chmod(p, 0o755)
        self.set_version("1.0")
        self.files = os.path.join(self.root, "files")
        os.mkdir(self.files, 0o700)
        with open(os.path.join(self.files, "a.pdf"), "w") as f:
            f.write("An invented kettle descaling guide: citric acid, one spoon per litre, boil and rinse twice.\n")
        self.good = self.with_folders()
        r = self.setup("--no-deploy", HAYFIND_PROFILE=self.good)
        case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        if seed:
            r = subprocess.run([sys.executable, "-I", "-B", "-c", SEED, str(SRC), self.conv],
                               env=self.env(HAYFIND_PROFILE=self.good), capture_output=True, text=True, timeout=120,
                               stdin=subprocess.DEVNULL, cwd=self.root)
            case.assertEqual((r.returncode, r.stdout.split()), (0, ["first", "moved"]), r.stdout + r.stderr)
            st = self.status()
            case.assertEqual(st["kinds"]["pdf"]["queue"], {"queued": 1}, st)

    def set_version(self, v):
        with open(os.path.join(self.conv, "version"), "w") as f:
            f.write(v + "\n")

    def with_folders(self, *folders):
        data = tools()
        data["tools"].update({"pdftotext": os.path.join(self.conv, "pdftotext"),
                              "pdfinfo": os.path.join(self.conv, "pdfinfo")})
        data["roots"] = [self.files]
        data["plugin_paths"] = list(folders)
        self.made += 1                                  # a profile file of its own each time
        return self.profile(data, name="plugins-%d.json" % self.made)

    def folder(self, name, files=None, mode=0o700):
        p = os.path.join(self.root, name)
        os.mkdir(p, 0o700)
        for fn, text in sorted((files or {}).items()):
            with open(os.path.join(p, fn), "w") as f:
                f.write(text)
        os.chmod(p, mode)
        if mode != 0o700:
            self.case.addCleanup(os.chmod, p, 0o700)
        return p

    def derived(self, *args, **env):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind-run"), "derived"] + list(args),
                              env=self.env(**env), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL, cwd=self.root)

    def module(self, *args, **env):
        e = self.env(**env)
        e["PYTHONPATH"] = str(SRC)
        return subprocess.run([sys.executable, "-B", "-m", "hayfind.derived"] + list(args), env=e,
                              capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL, cwd=self.root)

    def status(self, **env):
        r = self.derived("status", "--json", HAYFIND_PROFILE=env.pop("prof", self.good), **env)
        self.case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def converted(self):
        """The fake converters' calls, in order (each a "-v" for its version, or a file it converts)."""
        p = os.path.join(self.conv, "calls.log")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return f.read().splitlines()

    def clear_converted(self):
        p = os.path.join(self.conv, "calls.log")
        if os.path.exists(p):
            os.unlink(p)

    def view(self):
        """What a read or a write would change: the store, the index and their side files, staging, the logs."""
        out = {}
        for n in sorted(os.listdir(self.state)):
            p = os.path.join(self.state, n)
            if os.path.isfile(p) and n.startswith(("derived.db", "index.db")):
                out[n] = (sha(p), os.stat(p).st_mtime_ns)
        for sub in ("staging", "logs", "run"):
            d = os.path.join(self.state, sub)
            if os.path.isdir(d):
                for n in sorted(os.listdir(d)):
                    p = os.path.join(d, n)
                    out["%s/%s" % (sub, n)] = sha(p) if os.path.isfile(p) else "folder"
        return out


class TestDerivedRefusal(unittest.TestCase):
    def setUp(self):
        self.w = Home(self)
        self.gone = os.path.join(self.w.root, "gone-plugins")

    def assert_refused(self, r, named):
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        lines = r.stderr.splitlines()
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertTrue(lines[0].startswith("derived: refused: "), lines[0])
        self.assertIn(named, lines[0])
        self.assertIn("nothing was read", lines[0])
        self.assertIn("deny_lists", lines[0])
        self.assertNotIn("Traceback", r.stderr)

    def broken(self):
        """(profile, what its refusal names) for each way the deny-lists can't be put together."""
        out = [(self.w.with_folders(self.gone), self.gone)]
        bad = self.w.folder("extras-bad", {"extras.py": BAD_EXTRA})
        out.append((self.w.with_folders(bad), os.path.join(bad, "extras.py")))
        if os.geteuid() != 0:                               # root lists any folder
            shut = self.w.folder("shut-plugins", {"extras.py": "X = 1\n"}, mode=0)
            out.append((self.w.with_folders(shut), shut))
        return out

    def test_sample_gate_and_apply_refuse_in_one_line_and_read_nothing(self):
        for prof, named in self.broken():
            for cmd in READERS:
                with self.subTest(cmd=cmd, named=os.path.basename(named)):
                    self.w.clear_converted()
                    before = self.w.view()
                    self.assert_refused(self.w.derived(cmd, HAYFIND_PROFILE=prof), named)
                    self.assertEqual(self.w.converted(), [])
                    self.assertEqual(self.w.view(), before)
        self.assertEqual(self.w.status()["kinds"]["pdf"]["queue"], {"queued": 1})

    def test_python_dash_m_refuses_too(self):
        prof = self.w.with_folders(self.gone)
        for cmd in READERS:
            with self.subTest(cmd=cmd):
                self.assert_refused(self.w.module(cmd, HAYFIND_PROFILE=prof), self.gone)

    def test_with_no_store_none_is_made(self):
        w = Home(self, seed=False)
        prof = w.with_folders(os.path.join(w.root, "gone-plugins"))
        for cmd in READERS:
            with self.subTest(cmd=cmd):
                self.assert_refused(w.derived(cmd, HAYFIND_PROFILE=prof), "gone-plugins")
                self.assertFalse(os.path.exists(os.path.join(w.state, "derived.db")))
        self.assertEqual(w.converted(), [])

    def test_check_status_and_decide_are_not_refused(self):
        before = self.w.status()
        prof = self.w.with_folders(self.gone)
        for cmd in (("check",), ("status",), ("status", "--json"), ("decide",)):
            with self.subTest(cmd=cmd):
                r = self.w.derived(*cmd, HAYFIND_PROFILE=prof)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertNotIn("refused", r.stderr)
        self.assertEqual(self.w.status(prof=prof), before)

    def test_a_usage_error_and_a_missing_state_folder_come_first(self):
        prof = self.w.with_folders(self.gone)
        r = self.w.derived("sample", "--n", "0", HAYFIND_PROFILE=prof)
        self.assertEqual((r.returncode, "Traceback" in r.stderr), (2, False), r.stderr)
        for bad in ("-1", "nan", "inf"):                       # apply's minutes are checked first too
            r = self.w.derived("apply", "--minutes=" + bad, HAYFIND_PROFILE=prof)
            self.assertEqual((r.returncode, "Traceback" in r.stderr), (2, False), r.stderr)
            self.assertEqual(r.stderr.splitlines(), ["derived: --minutes must be 0 or more"])
        r = self.w.derived("apply", HAYFIND_PROFILE=prof, HAYFIND_HOME=os.path.join(self.w.root, "no-state"))
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("doesn't exist: `hayfind setup --no-deploy` creates it, with its Time Machine exclusion", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.w.root, "no-state")))

    def test_with_the_lists_in_order_sample_reads(self):
        good = self.w.folder("extras-a", {"extras.py": 'DENYLIST_EXTRA = {"CREDENTIAL_FILE_PARTS": ["x-cache"]}\n'})
        for prof in (self.w.good, self.w.with_folders(good)):
            with self.subTest(folders=prof):
                self.w.clear_converted()
                r = self.w.derived("sample", HAYFIND_PROFILE=prof)
                self.assertNotIn("refused", r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                read = [c for c in self.w.converted() if c.startswith("pdftotext ") and not c.endswith(" -v")]
                self.assertEqual(len(read), 2, self.w.converted())       # runner.py's known file, then the original
                self.assertTrue(read[1].endswith(".pdf -"), read)

    def test_the_index_job_judges_gate_and_apply_failed(self):
        with open(str(PKG / "libexec" / "job_steps.sh"), encoding="utf-8") as f:
            text = f.read()
        judges = dict(re.findall(r'^\s*judge (rederive-[a-z]+) "\$RC"(.*)$', text, re.M))
        self.assertEqual(sorted(judges), ["rederive-apply", "rederive-check", "rederive-gate", "rederive-rank"])
        self.assertEqual(judges["rederive-gate"].strip(), "")
        self.assertEqual(judges["rederive-apply"].strip(), "")
        self.assertEqual(judges["rederive-rank"].strip(), "gpu")
        self.assertIn('[ "$rc" = 5 ] && [ "$kind" != gpu ] && rc=5x', text)


if __name__ == "__main__":
    unittest.main()
