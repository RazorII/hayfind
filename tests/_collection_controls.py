"""_collection_controls.py: what a stranger's profile controls in collection, checked end to end.

    from _collection_controls import SwitchChecks, ExcludedChecks, CollectionChecks

test_s_collection_controls runs these on /usr/bin/python3 and test_v_collection_controls on the venv's
Python; every child process runs on the same interpreter as its test (sys.executable), so both interpreters
collect, refuse and report.

- The profile's `sources` switches (docs/contracts.md 4.1): the default profile leaves Notes and Reminders off,
  so collect never reads them and names them "off"; a plug-in reader is on unless its own switch says false.
- A source the access probe finds missing is optional unless the user named it (a root) or the index holds its
  documents: a stranger's Mac without that app or folder ends the run ok, with no alert.
- The files probe makes a real read of a file the reader would take, at any depth: a root with no file at its
  top level is ok, and so is one that lists but holds nothing readable.
- Exclusions, once in guard.walk: a folder holding the marker file is never entered, nothing at or below an
  exclude.paths entry is read (Shared/ never takes Shared-private/), and exclude.dir_names still works.
- Every root the profile names is collected, each file once.
- The index's recorded zone is adopted before a run takes its time stamps, and status picks the newest run by
  its instant.
- An index of an older schema is refused in one line, exit 5, at every writer, and status flags it.
- stores/ and stores/readers/ are made 0700.

Each world is invented, in a temp folder, with a temp HOME and state home; the children get no environment but
what is set here (fake models, dry notify, no launchd, no auto-deploy). stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("_collection_controls")

from hayfind import config                  # noqa: E402
from hayfind import schema                  # noqa: E402
from hayfind import sources as S            # noqa: E402

PY = sys.executable
RUN = str(LIBEXEC / "hayfind-run")
CLI = str(LIBEXEC / "hayfind")


def _given_tools():
    """The tools the given profile names (the secret scanner, the converters): where a program is installed is
    this machine's business, not the stranger's settings under test."""
    p = os.environ.get("HAYFIND_PROFILE")
    if not p:
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    tools = data.get("tools")
    return dict(tools) if isinstance(tools, dict) else {}


TOOLS = _given_tools()

# ====================================================================== the switches, in this process


class SwitchChecks(object):
    """sources.switch_state and run_order under profiles made with config.loads (this process's registry: the
    six built-in readers)."""

    def state(self, sources=None):
        data = {"contract": "profile", "contract_version": 1}
        if sources is not None:
            data["sources"] = sources
        return S.switch_state(config.loads(json.dumps(data)))

    def test_the_defaults_leave_notes_and_reminders_off(self):
        got = self.state()
        self.assertEqual(got, {"convo": "on", "file": "on", "page": "on", "note": "off", "reminder": "off"})

    def test_the_contract_keys_and_the_readers_own_names(self):
        got = self.state({"claude_transcripts": False, "apple_notes": True, "apple_reminders": True})
        self.assertEqual((got["convo"], got["note"], got["reminder"]), ("off", "on", "on"))
        got = self.state({"convo": False, "page": False})
        self.assertEqual((got["convo"], got["page"], got["file"]), ("off", "off", "on"))
        got = self.state({"apple_notes": True, "note": False})               # any switch that says false wins
        self.assertEqual(got["note"], "off")

    def test_a_switch_for_a_source_no_reader_serves(self):
        got = self.state({"ghost": True, "phantom": False})
        self.assertEqual(got.get("ghost"), "missing")
        self.assertNotIn("phantom", got)

    def test_run_order_leaves_out_what_is_off(self):
        prof = config.loads(json.dumps({"contract": "profile", "contract_version": 1,
                                        "sources": {"apple_notes": True, "page": False}}))
        self.assertEqual(S.run_order(profile=prof), ["convo", "file", "note"])
        self.assertEqual(S.run_order(include_off=True), S.registry().names())

    def test_switch_keys(self):
        self.assertEqual(S.switch_keys("note"), ["apple_notes", "note"])
        self.assertEqual(S.switch_keys("textdir"), ["textdir"])

    def test_a_switch_spelled_with_an_alias(self):
        got = self.state({"files": False, "chats": False})               # an alias switches off
        self.assertEqual((got["file"], got["convo"]), ("off", "off"))
        got = self.state({"files": True, "chat": True, "notes": True, "apple_notes": True})
        self.assertEqual((got["file"], got["convo"], got["note"]), ("on", "on", "on"))
        self.assertNotIn("missing", got.values())                     # an alias is never a source no reader serves
        self.assertEqual(sorted(got), sorted(S.registry().names()))
        got = self.state({"notes": True, "note": False})
        self.assertEqual(got["note"], "off")

# ====================================================================== guard.excluded, in this process


class ExcludedChecks(object):
    """guard.excluded(path) under exclusions set for the length of a test (the profile's keys, patched)."""

    def setUp(self):
        from unittest import mock
        from hayfind import common as C
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ce-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        for rel in ("Shared/a.md", "Shared-private/b.md", "plain/c.md", "marked/d/e.md"):
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / rel).write_text("x", encoding="utf-8")
        (self.tmp / "marked" / ".hayfind-ignore").write_text("", encoding="utf-8")
        patch = mock.patch.dict(C.SETTINGS, {"exclude.paths": [str(self.tmp / "Shared")],
                                             "exclude.marker_file": ".hayfind-ignore"})
        patch.start()
        self.addCleanup(patch.stop)
        from hayfind import guard
        self.G = guard

    def test_a_trailing_slash_compare(self):
        ex = self.G.excluded
        self.assertTrue(ex(self.tmp / "Shared"))
        self.assertTrue(ex(self.tmp / "Shared" / "a.md"))
        self.assertTrue(ex(str(self.tmp / "Shared") + "/"))
        self.assertFalse(ex(self.tmp / "Shared-private" / "b.md"))
        self.assertFalse(ex(self.tmp / "plain" / "c.md"))

    def test_a_folder_holding_the_marker(self):
        ex = self.G.excluded
        self.assertTrue(ex(self.tmp / "marked"))
        self.assertTrue(ex(self.tmp / "marked" / "d" / "e.md"))
        self.assertFalse(ex(self.tmp))

    def walked(self):
        import collections
        from hayfind import common as C
        ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=C.P.staging)
        return sorted(os.path.relpath(p, str(self.tmp)) for p, _ in self.G.walk(str(self.tmp), ctx))

    def test_an_exclusion_by_its_path_and_through_a_link(self):
        from unittest import mock
        from hayfind import common as C
        want = ["Shared-private/b.md", "plain/c.md"]
        self.assertEqual(self.walked(), want)
        link = self.tmp / "other-name"
        os.symlink(str(self.tmp / "Shared"), str(link))
        with mock.patch.dict(C.SETTINGS, {"exclude.paths": [str(link)]}):
            self.assertEqual(self.walked(), want)                # by where the entry leads
        with mock.patch.dict(C.SETTINGS, {"exclude.paths": [], "exclude.marker_file": None}):
            self.assertEqual(self.walked(), ["Shared-private/b.md", "Shared/a.md", "marked/d/e.md", "plain/c.md"])

    def test_the_walk_records_what_the_user_excluded(self):
        import collections
        from unittest import mock
        from hayfind import common as C
        from hayfind import guard as G
        tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-cx-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(tmp), True)
        for rel in ("a.md", "Shared/b.md", "quiet/c.md", "quiet/.hayfind-ignore", "deep/x/d.md"):
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_text("x", encoding="utf-8")
        with mock.patch.dict(C.SETTINGS, {"exclude.paths": [str(tmp / "Shared"), str(tmp / "deep" / "x" / "d.md")],
                                          "exclude.marker_file": ".hayfind-ignore"}):
            ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=C.P.staging)
            got = sorted(os.path.relpath(p, str(tmp)) for p, _ in G.walk(str(tmp), ctx))
            self.assertEqual(got, ["a.md"])
            self.assertEqual(ctx.excluded, {"Shared", "quiet", "deep/x/d.md"})
            ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=C.P.staging)
            self.assertEqual(list(G.walk(str(tmp / "Shared"), ctx)), [])
            self.assertEqual(ctx.excluded, {""})                   # the whole root

# ====================================================================== the stranger's world, in children


class World(object):
    """A temp HOME, state home, profile and roots for one stranger. run() starts hayfind-run or the CLI on this
    test's interpreter with nothing of this process's environment."""

    def __init__(self, base):
        self.base = Path(base)
        self.home = self.base / "stranger-home"
        self.state = self.base / "state"
        for d in (self.home, self.state):
            d.mkdir(parents=True)
        self.state.chmod(0o700)
        self.profile_path = self.base / "profile.json"
        self.profile({})

    def profile(self, data):
        prof = {"contract": "profile", "contract_version": 1}
        if TOOLS:
            prof["tools"] = dict(TOOLS)
        prof.update(data)
        self.profile_path.write_text(json.dumps(prof, indent=1), encoding="utf-8")

    def root(self, name, files):
        r = self.base / name
        r.mkdir(parents=True, exist_ok=True)
        for rel, text in files.items():
            p = r / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return r

    def env(self, **extra):
        env = {"HOME": str(self.home), "HAYFIND_HOME": str(self.state), "HAYFIND_PROFILE": str(self.profile_path),
               "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1", "HAYFIND_NO_AUTODEPLOY": "1",
               "HAYFIND_FAKE_MEMSIZE_GB": "16",         # never this Mac's own memory
               "HAYFIND_NO_LAUNCHD": "1", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
               "PYTHONDONTWRITEBYTECODE": "1"}
        env.update({k: v for k, v in extra.items() if v is not None})
        return env

    def run(self, program, *args, **extra):
        r = subprocess.run([PY, "-I", "-B", program] + [str(a) for a in args], env=self.env(**extra),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300, cwd=str(self.base))
        return r.returncode, r.stdout, r.stderr

    def collect(self, *args, **extra):
        rc, out, err = self.run(RUN, "collect", "--json", *args, **extra)
        lines = [l for l in out.splitlines() if l.startswith("{")]
        return rc, (json.loads(lines[-1]) if lines else None), err

    def status(self, *args, **extra):
        rc, out, err = self.run(CLI, "status", "--no-scan", *args, **extra)
        return rc, out, err

    def status_json(self, **extra):
        rc, out, err = self.status("--json", **extra)
        if rc != 0:
            raise AssertionError("status exited %d: %s" % (rc, err[-2000:]))
        return json.loads(out)

    def db(self):
        return sqlite3.connect(str(self.state / "index.db"))

    def stop_server(self):
        """Stop the direct server a search here started (its pid is in run/server.json), so it doesn't wait out
        its idle time after the test, and wait until it's gone: the next command would reach one that is leaving."""
        try:
            pid = int(json.loads((self.state / "run" / "server.json").read_text()).get("pid"))
            os.kill(pid, signal.SIGTERM)
            end = time.monotonic() + 30
            while time.monotonic() < end:
                os.kill(pid, 0)                          # raises once it's gone
                time.sleep(0.02)
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def docs(self):
        db = self.db()
        try:
            return sorted(r[0] for r in db.execute("SELECT doc_id FROM documents"))
        finally:
            db.close()

    def runs(self):
        db = self.db()
        try:
            return db.execute("SELECT run_id, started, ended FROM runs ORDER BY rowid").fetchall()
        finally:
            db.close()

    def events(self, kind=None):
        out = []
        logs = self.state / "logs"
        for f in sorted(logs.glob("events-*.jsonl")) if logs.is_dir() else ():
            for line in f.read_text(encoding="utf-8").splitlines():
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if kind is None or e.get("kind") == kind:
                    out.append(e)
        return out

    def alerts(self):
        """The kinds of the alerts collect raised (its own event lines; the notifier logs its own beside them)."""
        return [e["alert"] for e in self.events("alert") if "alert" in e]


TEXT = "This invented page talks about compost heaps, sourdough starters and the best way to stack firewood.\n"


def transcript(projects, project, sid, words):
    """An invented transcript, projects/<project>/<sid>.jsonl: a title and one exchange about `words`."""
    p = Path(projects) / project / (sid + ".jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    recs = [{"type": "custom-title", "customTitle": "Talk " + sid[:4], "sessionId": sid},
            {"type": "user", "message": {"role": "user", "content": words}, "timestamp": "2026-10-01T20:30:00Z",
             "sessionId": sid, "cwd": "/somewhere", "isSidechain": False},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "On " + words}]},
             "timestamp": "2026-10-01T20:31:00Z", "sessionId": sid, "cwd": "/somewhere", "isSidechain": False}]
    p.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    return p


class CollectionChecks(object):
    def setUp(self):
        require_temp_home("_collection_controls")
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-cc-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.w.stop_server)              # runs before the tree is removed (cleanups go last first)

    # ------------------------------------------------------------------ switches and optional sources

    def test_a_stranger_default_profile_collects_ok_with_notes_and_reminders_off(self):
        root = self.w.root("garden-notes", {"garden/compost.md": "# Compost\n\n" + TEXT,
                                            "kitchen/bread.txt": TEXT, "kitchen/photo.jpg": "not read"})
        self.w.profile({"roots": [str(root)]})
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertTrue(res["ok"], res)
        self.assertEqual(res.get("off"), ["note", "reminder"])
        self.assertEqual(res["access.file"], "ok")
        self.assertNotIn("access.note", res)
        self.assertNotIn("access.reminder", res)
        self.assertEqual(self.w.docs(), ["file:garden/compost.md", "file:kitchen/bread.txt"])
        self.assertEqual(self.w.alerts(), [])
        st = self.w.status_json()
        self.assertEqual(st["readers"]["off"], ["note", "reminder"])
        self.assertIn("note", [r["name"] for r in st["readers"]["installed"]])
        self.assertFalse(st["index"]["needs_migrate"])
        rc, text, err = self.w.status()
        self.assertEqual(rc, 0, err[-2000:])
        self.assertIn("off (hayfind apps switches them): notes, reminders", text)

    def test_a_switched_off_source_named_on_the_command_line_is_not_read(self):
        self.w.profile({"roots": [str(self.w.root("r", {"a.md": TEXT}))]})
        rc, res, err = self.w.collect("--source", "notes")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertTrue(res["ok"], res)
        self.assertNotIn("access.note", res)
        self.assertEqual(res["off"], ["note", "reminder"])
        self.assertEqual(res.get("docs_changed", 0), 0)

    def test_a_plugin_reader_is_on_unless_its_switch_says_false(self):
        from _reader_plugin import write_plugin
        plugins = write_plugin(Path(self.tmp) / "plugins")
        texts = self.w.root("texts", {"one.txt": TEXT})
        base = {"plugin_paths": [str(plugins)], "readers": {"textdir": {"root": str(texts)}}}
        self.w.profile(dict(base, sources={"textdir": False}))
        rc, res, err = self.w.collect("--source", "textdir")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertIn("textdir", res["off"])
        self.assertEqual(self.w.docs(), [])
        self.w.profile(base)
        rc, res, err = self.w.collect("--source", "textdir")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertNotIn("textdir", res.get("off", []))
        self.assertEqual(self.w.docs(), ["textdir:one.txt"])

    def test_a_switch_spelled_with_an_alias_switches_the_reader_off(self):
        root = self.w.root("al", {"a.md": TEXT})
        self.w.profile({"roots": [str(root)], "sources": {"files": False}})
        rc, res, err = self.w.collect("--all")
        self.assertEqual((rc, res["ok"]), (0, True), err[-2000:])
        self.assertIn("file", res["off"])
        self.assertNotIn("access.file", res)
        self.assertEqual(self.w.docs(), [])
        self.w.profile({"roots": [str(root)], "sources": {"files": True, "chat": True}})
        st = self.w.status_json()
        self.assertEqual(st["readers"].get("missing", []), [])
        rc, text, err = self.w.status()
        self.assertNotIn("no reader installed", text)

    def test_a_missing_source_fails_only_when_it_holds_documents(self):
        root = self.w.root("r", {"a.md": TEXT})
        self.w.profile({"roots": [str(root)]})
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.convo"]), (0, True, "missing"), err[-2000:])
        db = self.w.db()                                 # the index once held a conversation: its folder has gone
        try:
            when = "2026-01-01T00:00:00+00:00"
            db.execute("INSERT INTO documents(doc_id, source, title, born, content_hash, source_key, first_seen,"
                       " last_seen) VALUES ('convo:s-1', 'convo', 'x', ?, 'h', 'k', ?, ?)", (when, when, when))
            db.commit()
        finally:
            db.close()
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.convo"]), (6, False, "missing"))
        self.assertEqual(self.w.alerts(), ["permission"])
        self.assertIn("convo:s-1", self.w.docs())       # nothing of it deleted

    def test_a_named_root_that_is_missing_fails_the_run(self):
        self.w.profile({"roots": [str(Path(self.tmp) / "not-there")]})
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"]), (6, False, "missing"))
        self.assertEqual(self.w.alerts(), ["permission"])

    def test_no_root_reads_nothing_and_is_ok(self):
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"]), (0, True, "missing"), err[-2000:])
        self.assertEqual(self.w.alerts(), [])

    def test_taking_every_root_out_keeps_what_was_collected(self):
        root = self.w.root("was", {"a.md": TEXT})
        self.w.profile({"roots": [str(root)]})
        self.assertEqual(self.w.collect()[0], 0)
        self.w.profile({"roots": []})
        for _ in range(2):
            rc, res, err = self.w.collect()
            self.assertEqual((rc, res["ok"], res["access.file"]), (0, True, "missing"), err[-2000:])
        self.assertEqual(self.w.alerts(), [])
        self.assertEqual(self.w.docs(), ["file:a.md"])

    # ------------------------------------------------------------------ the files probe

    def test_the_probe_reads_a_file_at_any_depth(self):
        root = self.w.root("deep", {"one/two/three/notes.txt": TEXT})
        self.w.profile({"roots": [str(root)]})
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"]), (0, True, "ok"), err[-2000:])
        self.assertEqual(self.w.docs(), ["file:one/two/three/notes.txt"])
        deep = root / "one" / "two" / "three" / "notes.txt"
        os.chmod(str(deep), 0)                           # the read reached it: refused there, denied
        self.addCleanup(os.chmod, str(deep), 0o600)
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"]), (6, False, "denied"))
        self.assertEqual(self.w.docs(), ["file:one/two/three/notes.txt"])

    def test_a_root_with_nothing_readable_is_ok(self):
        root = self.w.root("empty", {"pictures/cat.jpg": "not a document", "sub/.hidden.md": TEXT})
        (root / "nothing").mkdir()
        self.w.profile({"roots": [str(root)]})
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"]), (0, True, "ok"), err[-2000:])
        self.assertEqual(self.w.docs(), [])

    def test_the_probe_reads_the_tag_marker_when_the_profile_names_one(self):
        root = self.w.root("tagged", {"MARK.md": "# Mark\n", "a/b.md": TEXT})
        self.w.profile({"roots": [str(root)], "tags": {"marker_file": "MARK.md", "depth": 1}})
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["access.file"]), (0, "ok"), err[-2000:])
        os.chmod(str(root / "MARK.md"), 0)               # the one real read is the marker's: refused, denied
        self.addCleanup(os.chmod, str(root / "MARK.md"), 0o600)
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"]), (6, False, "denied"))
        self.assertEqual(len(self.w.docs()), 2)          # nothing deleted
        self.w.profile({"roots": [str(root)]})           # no marker named: the first file the walk finds
        os.chmod(str(root / "MARK.md"), 0o600)
        os.chmod(str(root / "a" / "b.md"), 0)            # read only by the scan, which keeps it as it was
        self.addCleanup(os.chmod, str(root / "a" / "b.md"), 0o600)
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["access.file"], len(self.w.docs())), (0, "ok", 2), err[-2000:])

    # ------------------------------------------------------------------ exclusions

    def test_exclusions(self):
        root = self.w.root("ex", {
            "keep/a.md": TEXT,
            "quiet/.hayfind-ignore": "",
            "quiet/b.md": TEXT,
            "quiet/deep/c.md": TEXT,
            "Shared/d.md": TEXT,
            "Shared/sub/e.md": TEXT,
            "Shared-private/f.md": TEXT,
            "skipme/g.md": TEXT,
            "loose.md": TEXT,
        })
        os.symlink(str(root / "quiet" / "b.md"), str(root / "keep" / "link-to-quiet.md"))
        self.w.profile({"roots": [str(root)], "exclude": {"paths": [str(root / "Shared"), str(root / "loose.md")],
                                                          "dir_names": ["skipme"]}})
        rc, res, err = self.w.collect("--all")
        self.assertEqual((rc, res["ok"]), (0, True), err[-2000:])
        self.assertEqual(self.w.docs(), ["file:Shared-private/f.md", "file:keep/a.md"])

    def test_an_exclusion_added_later_removes_what_was_collected(self):
        root = self.w.root("later", {"a.md": TEXT, "private/b.md": TEXT, "private/c/d.md": TEXT})
        self.w.profile({"roots": [str(root)]})
        self.assertEqual(self.w.collect()[0], 0)
        self.assertEqual(self.w.docs(), ["file:a.md", "file:private/b.md", "file:private/c/d.md"])
        (root / "private" / ".hayfind-ignore").write_text("", encoding="utf-8")
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res.get("docs_deleted")), (0, 2), err[-2000:])
        self.assertEqual(self.w.docs(), ["file:a.md"])

    def test_an_excluded_conversation_is_deleted_and_the_run_stays_ok(self):
        projects = Path(self.tmp) / "projects"
        one, two = "11111111-aaaa-48fd-8259-cff8cfb74f00", "22222222-aaaa-4a1c-868d-b10f2f2678dc"
        transcript(projects, "-proj-a", one, "compost heaps")
        transcript(projects, "-proj-b", two, "zebra quartz")
        base = {"readers": {"convo": {"projects": str(projects)}}}
        self.w.profile(base)
        rc, res, err = self.w.collect("--source", "convo")
        self.assertEqual((rc, res["access.convo"]), (0, "ok"), err[-2000:])
        self.assertEqual(self.w.docs(), ["convo:" + one, "convo:" + two])

        def found(words):
            rc, out, err = self.w.run(CLI, "search", "--exact", "--json", "--no-log", words)
            self.assertIn(rc, (0, 1), err[-2000:])                   # 1: nothing found
            return out if rc == 0 else ""

        self.assertIn(two, found("zebra quartz"))
        self.w.profile(dict(base, exclude={"paths": [str(projects / "-proj-b")]}))     # one project, by path
        rc, res, err = self.w.collect("--source", "convo")
        self.assertEqual((rc, res["ok"], res.get("docs_deleted"), res.get("docs_missing", 0)), (0, True, 1, 0),
                         err[-2000:])
        self.assertEqual(self.w.docs(), ["convo:" + one])
        self.assertNotIn(two, found("zebra quartz"))
        self.assertIn(one, found("compost heaps"))
        (projects / "-proj-a" / ".hayfind-ignore").write_text("", encoding="utf-8")  # the rest, by the marker
        rc, res, err = self.w.collect("--source", "convo")
        self.assertEqual((rc, res["ok"], res["access.convo"], res.get("docs_deleted")), (0, True, "ok", 1),
                         err[-2000:])
        self.assertEqual(self.w.docs(), [])
        rc, res, err = self.w.collect("--source", "convo")                          # and it stays quiet
        self.assertEqual((rc, res["ok"], res["access.convo"]), (0, True, "ok"), err[-2000:])
        self.assertEqual(self.w.alerts(), [])

    def test_the_whole_projects_folder_excluded_after_it_was_collected(self):
        projects = Path(self.tmp) / "projects"
        sid = "33333333-aaaa-4d0f-8383-53805dfc8dfe"
        transcript(projects, "-proj-c", sid, "firewood stacks")
        base = {"readers": {"convo": {"projects": str(projects)}}}
        self.w.profile(base)
        self.assertEqual(self.w.collect("--source", "convo")[0], 0)
        self.assertEqual(self.w.docs(), ["convo:" + sid])
        self.w.profile(dict(base, exclude={"paths": [str(projects)]}))
        for _ in range(2):
            rc, res, err = self.w.collect("--source", "convo")
            self.assertEqual((rc, res["ok"], res["access.convo"]), (0, True, "ok"), err[-2000:])
        self.assertEqual(self.w.docs(), [])
        self.assertEqual(self.w.alerts(), [])

    def test_a_marker_the_profile_names_and_a_path_through_a_link(self):
        real = self.w.root("real", {"a.md": TEXT, "hide/b.md": TEXT, "box/c.md": TEXT})
        link = Path(self.tmp) / "via-link"
        os.symlink(str(real), str(link))
        (real / "box" / "NOINDEX").write_text("", encoding="utf-8")
        self.w.profile({"roots": [str(real)], "exclude": {"paths": [str(link / "hide")], "marker_file": "NOINDEX"}})
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"]), (0, True), err[-2000:])
        self.assertEqual(self.w.docs(), ["file:a.md"])

    def test_an_entry_spelled_in_another_case(self):
        root = self.w.root("case", {"a.md": TEXT, "Private/b.md": TEXT})
        other = root / "PRIVATE"
        insensitive = other.exists()                     # the volume decides whether the spelling names the folder
        self.w.profile({"roots": [str(root)], "exclude": {"paths": [str(other)]}})
        rc, res, err = self.w.collect()
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual(self.w.docs(), ["file:a.md"] if insensitive else ["file:Private/b.md", "file:a.md"])

    def test_an_excluded_root_yields_nothing(self):
        root = self.w.root("whole", {"a.md": TEXT, ".hayfind-ignore": ""})
        self.w.profile({"roots": [str(root)]})
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"]), (0, True, "ok"), err[-2000:])
        self.assertEqual(self.w.docs(), [])

    # ------------------------------------------------------------------ every root

    def test_every_root_is_collected_once(self):
        one = self.w.root("one", {"a.md": TEXT, "inner/b.md": TEXT})
        two = self.w.root("two", {"c.md": TEXT, "sub/d.txt": TEXT})
        self.w.profile({"roots": [str(one), str(two), str(one / "inner"), str(two)]})
        rc, res, err = self.w.collect("--all")
        self.assertEqual((rc, res["ok"], res["access.file"]), (0, True, "ok"), err[-2000:])
        want = ["file:" + str(two / "c.md"), "file:" + str(two / "sub" / "d.txt"), "file:a.md", "file:inner/b.md"]
        self.assertEqual(self.w.docs(), sorted(want))
        db = self.w.db()
        try:
            paths = dict(db.execute("SELECT doc_id, path FROM documents"))
        finally:
            db.close()
        self.assertEqual(paths["file:a.md"], "a.md")
        self.assertEqual(paths["file:" + str(two / "c.md")], str(two / "c.md"))
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res.get("docs_unchanged"), res.get("docs_deleted", 0)), (0, 4, 0), err[-2000:])
        (two / "c.md").unlink()
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res.get("docs_deleted")), (0, 1), err[-2000:])
        self.assertNotIn("file:" + str(two / "c.md"), self.w.docs())

    def test_a_root_reached_through_a_link_is_read_once(self):
        alpha = self.w.root("alpha", {"sub/a.md": TEXT, "top.md": TEXT})
        link = Path(self.tmp) / "alias"
        os.symlink(str(alpha / "sub"), str(link))                    # a later root that is an earlier one's folder
        parent = Path(self.tmp) / "parent-link"
        os.symlink(self.tmp, str(parent))                            # one spelled through a linked parent
        for later in (link, parent / "alpha" / "sub", parent / "alpha"):
            self.w.profile({"roots": [str(alpha), str(later)]})
            rc, res, err = self.w.collect("--all")
            self.assertEqual((rc, res["ok"]), (0, True), err[-2000:])
            self.assertEqual(self.w.docs(), ["file:sub/a.md", "file:top.md"], later)
        outer = self.w.root("outer", {"other.md": TEXT})
        os.rename(str(alpha), str(outer / "alpha"))                  # a later root holding the first one, via a link
        out_link = Path(self.tmp) / "outer-link"
        os.symlink(str(outer), str(out_link))
        self.w.profile({"roots": [str(outer / "alpha"), str(out_link)]})
        rc, res, err = self.w.collect("--all")
        self.assertEqual((rc, res["ok"]), (0, True), err[-2000:])
        self.assertEqual(self.w.docs(), ["file:" + str(out_link / "other.md"), "file:sub/a.md", "file:top.md"])

    def test_each_root_keeps_its_own_unlisted_folders(self):
        one = self.w.root("one", {"a.md": TEXT, "sub/x.md": TEXT, "sub/z.md": TEXT})
        two = self.w.root("two", {"c.md": TEXT, "sub/y.md": TEXT})
        self.w.profile({"roots": [str(one), str(two)]})
        self.assertEqual(self.w.collect()[0], 0)
        y = "file:" + str(two / "sub" / "y.md")
        self.assertEqual(len(self.w.docs()), 5)
        (one / "sub" / "x.md").unlink()                             # root one's file goes ...
        os.chmod(str(two / "sub"), 0)                               # ... while root two's same-named folder is shut
        try:
            rc, res, err = self.w.collect()
        finally:
            os.chmod(str(two / "sub"), 0o700)
        self.assertEqual((rc, res.get("docs_deleted"), res.get("docs_kept_unlisted")), (0, 1, 1), err[-2000:])
        self.assertNotIn("file:sub/x.md", self.w.docs())
        self.assertIn(y, self.w.docs())
        (two / "sub" / "y.md").unlink()                             # and the other way round
        os.chmod(str(one / "sub"), 0)
        try:
            rc, res, err = self.w.collect()
        finally:
            os.chmod(str(one / "sub"), 0o700)
        self.assertEqual((rc, res.get("docs_deleted"), res.get("docs_kept_unlisted")), (0, 1, 1), err[-2000:])
        self.assertNotIn(y, self.w.docs())
        self.assertIn("file:sub/z.md", self.w.docs())

    def test_a_later_roots_documents_carry_no_folder_tags(self):
        two = self.w.root("two", {"c.md": TEXT})
        top = Path(self.tmp).parts[1]                                # the first folder of the later root's path
        one = self.w.root("one", {"a.md": TEXT, top + "/MARK.md": "# Mark\n", top + "/b.md": TEXT})
        self.w.profile({"roots": [str(one), str(two)], "tags": {"marker_file": "MARK.md", "depth": 1}})
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, err[-2000:])
        db = self.w.db()
        try:
            tags = sorted(db.execute("SELECT doc_id, value FROM doc_tags WHERE kind='ws'"))
        finally:
            db.close()
        self.assertIn(("file:%s/b.md" % top, top), tags)
        self.assertEqual([t for t in tags if t[0].startswith("file:/")], [])

    def test_a_later_root_that_is_missing_leaves_the_others_collected(self):
        one = self.w.root("one", {"a.md": TEXT})
        two = self.w.root("two", {"b.md": TEXT, "sub/c.md": TEXT})
        self.w.profile({"roots": [str(one), str(two)]})
        self.assertEqual(self.w.collect()[0], 0)
        shutil.rmtree(str(two))                                     # an unmounted volume, say
        (one / "new.md").write_text(TEXT, encoding="utf-8")
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"], res.get("roots_unreachable")), (0, True, "ok", 1),
                         err[-2000:])
        self.assertEqual(res.get("docs_kept_unlisted"), 2)
        self.assertEqual(self.w.docs(), sorted(["file:a.md", "file:new.md", "file:" + str(two / "b.md"),
                                                "file:" + str(two / "sub" / "c.md")]))
        self.assertEqual(self.w.alerts(), ["root-missing"])

    def test_the_first_root_missing_or_denied(self):
        one = self.w.root("one", {"a.md": TEXT})
        two = self.w.root("two", {"b.md": TEXT})
        self.w.profile({"roots": [str(one), str(two)]})
        self.assertEqual(self.w.collect()[0], 0)
        os.chmod(str(one), 0)                                       # the first root denied: the other is still read
        (two / "c.md").write_text(TEXT, encoding="utf-8")
        try:
            rc, res, err = self.w.collect()
            self.assertEqual((rc, res["ok"], res["access.file"], res.get("roots_denied")), (0, True, "ok", 1),
                             err[-2000:])
            self.assertEqual(self.w.docs(), sorted(["file:a.md", "file:" + str(two / "b.md"),
                                                    "file:" + str(two / "c.md")]))
            self.assertEqual(self.w.alerts(), ["folder-denied"])
            os.chmod(str(two), 0)                                   # every root denied: the source fails
            rc, res, err = self.w.collect()
            self.assertEqual((rc, res["ok"], res["access.file"]), (6, False, "denied"), err[-2000:])
        finally:
            os.chmod(str(one), 0o700)
            os.chmod(str(two), 0o700)
        self.assertEqual(self.w.alerts(), ["folder-denied", "permission"])
        self.assertEqual(len(self.w.docs()), 3)
        (two / "c.md").unlink()
        shutil.rmtree(str(one))                                     # the first root missing: the others still read
        (two / "new.md").write_text(TEXT, encoding="utf-8")
        (two / "b.md").unlink()                                     # and a later root's gone file still goes
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"], res.get("roots_unreachable")), (0, True, "ok", 1),
                         err[-2000:])
        self.assertEqual((res.get("docs_deleted"), res.get("docs_kept_unlisted")), (2, 1))
        self.assertEqual(self.w.docs(), sorted(["file:a.md", "file:" + str(two / "new.md")]))
        shutil.rmtree(str(two))                                     # no root left: the source fails, as one root does
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.file"]), (6, False, "missing"))
        self.assertEqual(len(self.w.docs()), 2)

    # ------------------------------------------------------------------ the zone and the runs

    def test_runs_rows_are_in_the_index_zone(self):
        from zoneinfo import ZoneInfo
        root = self.w.root("z", {"a.md": TEXT})
        self.w.profile({"roots": [str(root)]})
        self.assertEqual(self.w.collect(TZ="America/New_York")[0], 0)
        self.w.profile({"roots": [str(root)], "timezone": "Asia/Tokyo"})
        rc, res, err = self.w.collect(TZ="Asia/Tokyo")
        self.assertEqual(rc, 0, err[-2000:])
        runs = self.w.runs()
        self.assertEqual(len(runs), 2)
        for run_id, started, ended in runs:
            for t in (started, ended):
                d = datetime.fromisoformat(t)
                self.assertEqual(d.utcoffset(), d.astimezone(ZoneInfo("America/New_York")).utcoffset(), t)
        st = self.w.status_json(TZ="Asia/Tokyo")
        self.assertEqual(st["runs"]["collect"]["run_id"], res["run_id"])

    def test_the_index_zone_is_adopted_when_the_index_has_no_shm(self):
        from zoneinfo import ZoneInfo
        root = self.w.root("z", {"a.md": TEXT})
        self.w.profile({"roots": [str(root)], "timezone": "America/New_York"})
        self.assertEqual(self.w.collect()[0], 0)
        index = self.w.state / "index.db"
        db = sqlite3.connect(str(index))                             # what a venv writer's last close leaves
        try:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            db.close()
        for suffix in ("-wal", "-shm"):
            try:
                os.unlink(str(index) + suffix)
            except FileNotFoundError:
                pass
        self.assertEqual(sorted(p.name for p in self.w.state.iterdir() if p.name.startswith("index.db")),
                         ["index.db"])
        self.w.profile({"roots": [str(root)], "timezone": "Asia/Tokyo"})
        rc, res, err = self.w.collect()
        self.assertEqual(rc, 0, err[-2000:])
        ny = ZoneInfo("America/New_York")
        for run_id, started, ended in self.w.runs():
            for t in (started, ended):
                d = datetime.fromisoformat(t)
                self.assertEqual(d.utcoffset(), d.astimezone(ny).utcoffset(), (run_id, t))
            stamp = datetime.strptime(run_id.split("-")[1] + run_id.split("-")[2], "%Y%m%d%H%M%S")
            gap = (datetime.fromisoformat(started).replace(tzinfo=None) - stamp).total_seconds()
            self.assertTrue(0 <= gap <= 5, (run_id, started))      # run_id in the same zone as started

    def test_status_takes_the_newest_run_by_its_instant(self):
        root = self.w.root("o", {"a.md": TEXT})
        self.w.profile({"roots": [str(root)]})
        self.assertEqual(self.w.collect()[0], 0)
        db = self.w.db()
        try:                                             # the later instant has the text that sorts first
            for run_id, started in (("collect-a", "2031-05-01T16:00:00+09:00"), ("collect-b", "2031-05-01T02:30:00-05:00")):
                db.execute("INSERT INTO runs(run_id, kind, started, ended, ok, stats) VALUES (?, 'collect', ?, ?, 0, ?)",
                           (run_id, started, started, json.dumps({"access.file": "ok"})))
            db.commit()
        finally:
            db.close()
        st = self.w.status_json()
        self.assertEqual(st["runs"]["collect"]["run_id"], "collect-b")
        self.assertEqual(st["runs"]["collect"]["last_failed"][0], "collect-b")

    # ------------------------------------------------------------------ an index of an older schema

    def _v1_index(self):
        db = sqlite3.connect(str(self.w.state / "index.db"))
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("BEGIN;" + schema.SCHEMA_V1 + "COMMIT;")
            db.executemany("INSERT INTO meta(key, value) VALUES (?, ?)",
                           [("schema_version", "1"), ("index_gen", "3"), ("created", "2026-03-01T09:00:00+03:00")])
            db.commit()
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            db.close()
        return hashlib.sha256((self.w.state / "index.db").read_bytes()).hexdigest()

    def test_a_version_1_index_is_refused_in_one_line_at_every_writer(self):
        self.w.profile({"roots": [str(self.w.root("v", {"a.md": TEXT}))]})
        before = self._v1_index()
        for argv, prog in ((["collect"], RUN), (["fetch", "sync"], RUN), (["collect", "--all"], CLI),
                           (["pages", "sync"], CLI),
                           (["record-run", "--run-id", "job-x", "--kind", "job", "--started", "2026-03-01T09:00:00+03:00",
                             "--ok", "1"], CLI),
                           (["jobmeta", "set", "k", "v"], CLI)):
            rc, out, err = self.w.run(prog, *argv)
            lines = [l for l in err.splitlines() if l.strip()]
            self.assertEqual(rc, 5, (argv, out[-500:], err[-2000:]))
            self.assertEqual(len(lines), 1, (argv, err[-2000:]))
            self.assertIn("hayfind migrate", lines[0], argv)
            self.assertNotIn("Traceback", err)
        self.assertEqual(hashlib.sha256((self.w.state / "index.db").read_bytes()).hexdigest(), before)
        st = self.w.status_json()
        self.assertTrue(st["index"]["needs_migrate"])
        self.assertEqual(st["index"]["schema_version"], 1)
        rc, text, err = self.w.status()
        self.assertEqual(rc, 0, err[-2000:])
        self.assertIn("hayfind migrate", text)

    # ------------------------------------------------------------------ the stores folders

    def test_the_stores_folders_are_private(self):
        from _reader_plugin import write_plugin
        plugins = write_plugin(Path(self.tmp) / "plugins")
        texts = self.w.root("texts", {"one.txt": TEXT})
        self.w.profile({"plugin_paths": [str(plugins)], "readers": {"textdir": {"root": str(texts)}}})
        rc, res, err = self.w.collect("--source", "textdir")
        self.assertEqual(rc, 0, err[-2000:])
        for p in (self.w.state / "stores", self.w.state / "stores" / "readers",
                  self.w.state / "stores" / "readers" / "textdir"):
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o700, p)
        for p in (self.w.state / "stores", self.w.state / "stores" / "readers"):
            p.chmod(0o755)                               # a folder an older run left open is closed again
        rc, res, err = self.w.collect("--source", "textdir")
        self.assertEqual(rc, 0, err[-2000:])
        for p in (self.w.state / "stores", self.w.state / "stores" / "readers"):
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o700, p)
