"""test_s_cli.py: the command line and the scheduled job, and the search log, replay and report on the stdlib.

    scripts/run-tests.sh test_s_cli

No real state, no network, no model, no mail: every path points into a temp tree under /tmp/ls-e-*, set before
common is imported unless the runner gave one already. The shell scripts run under a fake $HOME with stub Pythons
and a stub launchctl and tmutil.
"""
from __future__ import annotations

import ast
import atexit
import contextlib
import hashlib
import io
import json
import os
import plistlib
import random
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unicodedata
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from _harness import BENCH_DIR, HERE, LIBEXEC, PKG, SWEEP_DIR, require_temp_home, stub_module, FIRST_ROOT_VAR, first_root, temp_tree, zone, zoned  # noqa: E402
import _owner                                                                                            # noqa: E402
import _legacy_zone                                                                                      # noqa: E402
if SWEEP_DIR.is_dir():
    sys.path.insert(1, str(SWEEP_DIR))

from _harness import LEGACY_STATE  # noqa: E402  (the old engine's state folder, never spelled here)
_REAL_STATE = os.path.realpath(os.path.expanduser("~/" + os.path.basename(LEGACY_STATE)))
_T = temp_tree("ls-e-")          # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
if os.path.realpath(os.environ["HAYFIND_HOME"]) == _REAL_STATE:
    raise SystemExit("test_s_cli refuses to run against the real %s (the old engine's state folder)" % _REAL_STATE)
require_temp_home("test_s_cli")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)
_owner.use_owner_plugins()        # a purchase row's result, its status scan and the mailer are the owner's plug-ins

# Folder tags in the fake files root, made before common caches them.
_ROOT = Path(os.environ.get(FIRST_ROOT_VAR) or first_root())   # the runner's variable, else the profile's first root
for _ws in ("Hobbies 🎨", "Hobbies 🎨/Sewing 🧵", "Music 🎵"):
    (_ROOT / _ws).mkdir(parents=True, exist_ok=True)
    (_ROOT / _ws / "CLAUDE.md").write_text("# fake\n")

from hayfind import common as C     # noqa: E402
from hayfind import client          # noqa: E402
from hayfind import exact           # noqa: E402
from hayfind import searchlog             # noqa: E402
from hayfind import report          # noqa: E402
from hayfind import cli as LS  # noqa: E402
from hayfind import cmd_search         # noqa: E402
from hayfind import cmd_status         # noqa: E402
from hayfind import notify             # noqa: E402

OWNER = searchlog.OWNER_INITIATOR                 # the search log's initiator for the owner's own searches
# One of the owner's askers besides the command line (the profile's log.owner_askers): a search it makes naming no
# initiator is the owner's.
OWNER_ASKER = next((a for a in searchlog.OWNER_ASKERS if a != "cli"), None)
LABEL = "Alex"                                 # how the made-up transcripts below name the person typing

ENG_FILES = ("run_job.sh", "deploy.sh", "job_steps.sh", "freshness_check.sh", "build_full.sh")
PKG_FILES = ("__init__.py", "notify.py", "config.py", "registry.py",   # what notify needs
             "statefolder.py", "scheduler.py", "hooks.py")     # and the job, and the owner's mailer plug-in
SESSION_A = "aaaaaaaa-1111-22ec-339e-cf215bb2cbbf"
SESSION_B = "bbbbbbbb-1111-288e-3f5f-2f4f7e13e33d"
HOBBY, SEWING = "Hobbies 🎨", "Hobbies 🎨/Sewing 🧵"
ROW_REL = "Hobbies 🎨/Sewing 🧵/Receipts/Shop A Orders/shop-a-order-items.csv"
FILE_REL = "Hobbies 🎨/Sewing 🧵/appliances.md"
ARCH_REL = "Hobbies 🎨/_archived/appliances.md"


def wipe_home():
    for p in C.HOME.iterdir():
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(str(p))
        else:
            p.unlink()


def add_doc(db, doc_id, source, title, texts, date="2026-08-10", born=None, path=None,
            ws=(), sessions=(), extra=None, content_hash=None, state="live", ts=None, date_last=None):
    now = C.now_iso()
    born = born or zoned("2026-08-10T10:00:00")
    db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key, "
               "state, first_seen, last_seen, n_chunks, extra) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (doc_id, source, title, date, born, date_last or date, path, content_hash or C.sha256_text(doc_id),
                "k", state, now, now, len(texts), json.dumps(extra or {}, ensure_ascii=False)))
    for t in ws:
        db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?, 'ws', ?)", (doc_id, t))
    for s in sessions:
        db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?, 'session', ?)", (doc_id, s))
    ids = []
    for i, text in enumerate(texts):
        cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,?,?,?,?,?)",
                         (doc_id, i, date, ts[i] if ts else None, text, C.sha256_text(text)))
        db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(text)))
        ids.append(cur.lastrowid)
    return ids


def build_index():
    """A small index of every source, with two identical files (one archived)."""
    db = C.open_index()
    add_doc(db, "convo:" + SESSION_A, "convo", "Choosing a glass-jar churn",
            ["Session: Choosing a glass-jar churn · 2026-08-10\n%s: the 4 kg one fits the pantry.\n" % LABEL +
             "Claude: The QT-2718 glass jar churn is 4 kg."],
            path="-Users-x/%s.jsonl" % SESSION_A, ws=[HOBBY], extra={"project": "-Users-x"},
            ts=["2026-08-10T03:00:00Z"])
    add_doc(db, "convo:" + SESSION_B, "convo", "The asking session",
            ["Session: The asking session · 2026-08-11\n%s: what about the QT-2718 glass jar churn again" % LABEL],
            date="2026-08-11", path="-Users-x/%s.jsonl" % SESSION_B, extra={"project": "-Users-x"},
            ts=["2026-08-11T03:00:00Z"])
    same = C.sha256_text("same bytes")
    add_doc(db, "file:" + FILE_REL, "file", "appliances.md",
            ["File: %s › Churn\nThe churn is a glass jar model QT-2718 bought in August." % FILE_REL],
            date="2026-08-20", path=FILE_REL, ws=[HOBBY, SEWING],
            content_hash=same, extra={"ext": "md"})
    add_doc(db, "file:" + ARCH_REL, "file", "appliances.md",
            ["File: %s › Churn\nThe churn is a glass jar model QT-2718 bought in August." % ARCH_REL],
            date="2026-08-20", date_last="2026-08-21", path=ARCH_REL, ws=[HOBBY], content_hash=same)
    add_doc(db, "note:N1", "note", "\u0e0b\u0e37\u0e49\u0e2d\u0e40\u0e04\u0e23\u0e37\u0e48\u0e2d\u0e07\u0e1b\u0e31\u0e48\u0e19\u0e40\u0e19\u0e22",
            ["Note: \u0e0b\u0e37\u0e49\u0e2d\u0e40\u0e04\u0e23\u0e37\u0e48\u0e2d\u0e07\u0e1b\u0e31\u0e48\u0e19\u0e40\u0e19\u0e22 · Notes · 2026-08-12\n\u0e0b\u0e37\u0e49\u0e2d\u0e40\u0e04\u0e23\u0e37\u0e48\u0e2d\u0e07\u0e1b\u0e31\u0e48\u0e19\u0e40\u0e19\u0e22\u0e17\u0e35\u0e48\u0e23\u0e49\u0e32\u0e19\u0e41\u0e25\u0e49\u0e27 \u0e23\u0e32\u0e04\u0e32\u0e14\u0e35"],
            date="2026-08-12", extra={"folder": "Notes"})
    add_doc(db, "rem:abcd1234:R1", "reminder", "Rinse the churn dasher",
            ["Reminder · list Home · done · created 2026-08-25 · done 2026-10-20\nRinse the churn dasher"],
            date="2026-08-25", extra={"list": "Home", "open": False, "done": "2026-10-20"})
    add_doc(db, "row:%s#123456789-1" % ROW_REL, "purchase", "butter churn glass jar 4 kg",
            ["Purchase: Shop A · 2026-08-14 · %s\norder_number: 123456789\nname: butter churn glass jar 4 kg" % ROW_REL],
            date="2026-08-14", path=ROW_REL, ws=[HOBBY, SEWING],
            extra={"store": "Shop A", "file": ROW_REL, "row_key": "123456789-1"})
    add_doc(db, "page:https://example.com/churn-review", "page", "Glass jar churn review",
            ["Page: Glass jar churn review · https://example.com/churn-review › Intro\nA review of glass jar churns."],
            path="https://example.com/churn-review", sessions=[SESSION_A], state="live",
            extra={"url": "https://example.com/churn-review", "fetched_at": zoned("2026-08-10T12:00:00")})
    C.meta_set(db, "index_gen", "7")
    db.commit()
    db.close()


def run_cli(args, env=None):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env or {}, clear=False):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = LS.main(list(args))
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 2
    return rc, out.getvalue(), err.getvalue()


def clean_env(**extra):
    """No session or asker leaks in from the session running the tests."""
    e = {"CLAUDE_CODE_SESSION_ID": "", "HAYFIND_ASKER": ""}
    e.update(extra)
    return e


class Base(unittest.TestCase):
    def setUp(self):
        wipe_home()
        for v in ("CLAUDE_CODE_SESSION_ID", "HAYFIND_ASKER"):
            os.environ.pop(v, None)

    def log_rows(self):
        db = searchlog.open_log(readonly=True)
        try:
            cols = searchlog.COLUMNS
            return [dict(zip(cols, r)) for r in db.execute("SELECT %s FROM searches ORDER BY search_id" % ",".join(cols))]
        finally:
            db.close()

# ------------------------------------------------------------------ compile

class TestCompile(unittest.TestCase):
    def test_stdlib_modules_compile_on_python_3_9(self):
        mods = [str(PKG / m) for m in ("searchlog.py", "exact.py", "report.py", "report_pdf.py", "notify.py",
                                       "client.py", "cli.py", "cmd_search.py", "cmd_status.py",
                                       "cmd_admin.py")] + [str(HERE / "test_s_cli.py")]
        pyc = tempfile.mkdtemp(prefix="ls-e-pyc-", dir="/tmp")
        try:
            r = subprocess.run(["/usr/bin/python3", "-m", "py_compile"] + mods, cwd=str(HERE),
                               env=dict(os.environ, PYTHONPYCACHEPREFIX=pyc), capture_output=True, text=True)
        finally:
            shutil.rmtree(pyc, ignore_errors=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_shell_scripts_parse(self):
        """The package's scripts, and the owner's (private since the split) when the private folder is here."""
        paths = [LIBEXEC / s for s in ENG_FILES] + (sorted(_owner.LEGACY.glob("*.sh")) if _owner.HAVE else [])
        for p in paths:
            r = subprocess.run(["/bin/bash", "-n", str(p)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, "%s: %s" % (p.name, r.stderr))

# ------------------------------------------------------------------ argument parsing and exit codes

class TestCli(_owner.cases("Cli"), Base):
    def setUp(self):
        Base.setUp(self)
        # search (every mode), show and mark go through the server: here one in this process answers them
        from _inproc_server import inproc_server
        server = inproc_server()
        self.srv = server.__enter__()
        self.addCleanup(server.__exit__, None, None, None)

    def test_source_aliases(self):
        if _owner.HAVE:                                  # the owner's purchase reader, with its alias
            self.assertEqual(cmd_search.parse_sources(["chats,rows", "Pages"]), ["convo", "purchase", "page"])
        else:
            self.assertEqual(cmd_search.parse_sources(["chats", "Pages"]), ["convo", "page"])
        want = list(C.SOURCES)                           # the owner's reader is listed right after the files
        if _owner.HAVE:
            want.insert(want.index("file") + 1, "purchase")
        self.assertEqual(cmd_search.parse_sources(None), want)
        with self.assertRaises(ValueError):
            cmd_search.parse_sources(["mail"])

    def test_usage_errors_exit_2(self):
        build_index()
        self.assertEqual(run_cli(["search", "x", "--source", "mail"], clean_env())[0], 2)
        self.assertEqual(run_cli(["search", "x", "-k", "51"], clean_env())[0], 2)
        self.assertEqual(run_cli(["search", "x", "-k", "0"], clean_env())[0], 2)
        self.assertEqual(run_cli(["search", "x", "--since", "Aug 1"], clean_env())[0], 2)
        self.assertEqual(run_cli(["search", "x", "--fast", "--exact"], clean_env())[0], 2)
        self.assertEqual(run_cli(["mark", "1", "liked"], clean_env())[0], 2)
        self.assertEqual(run_cli([], clean_env())[0], 2)

    def test_index_missing_exits_3(self):
        rc, out, err = run_cli(["search", "churn", "--exact"], clean_env())
        self.assertEqual(rc, 3)
        self.assertIn("collect", err)

    def test_ambiguous_or_unknown_folder_tag_is_refused(self):
        build_index()
        rc, out, err = run_cli(["search", "churn", "--exact", "--ws", "h"], clean_env())
        self.assertEqual(rc, 5)
        self.assertIn(HOBBY + "; " + SEWING, err)
        self.assertEqual(run_cli(["search", "churn", "--exact", "--ws", "garden"], clean_env())[0], 5)

    def test_exact_results_exit_0_none_exit_1(self):
        build_index()
        rc, out, _ = run_cli(["search", '"QT-2718"', "--exact"], clean_env())
        self.assertEqual(rc, 0, out)
        self.assertIn("· exact ·", out)
        rc, out, _ = run_cli(["search", '"no such phrase anywhere"', "--exact"], clean_env())
        self.assertEqual(rc, 1)
        self.assertIn("no results", out)

    def test_server_failure_exits_4_and_fallback_exact_answers(self):
        build_index()
        with mock.patch.object(client, "request", side_effect=client.ServerError("no venv")):
            rc, out, err = run_cli(["search", "QT-2718"], clean_env())
            self.assertEqual(rc, 4)
            rc, out, err = run_cli(["search", "QT-2718", "--fallback-exact", "--json"], clean_env())
            self.assertEqual(rc, 4, "exact mode is the server's too: a server it can't reach can't answer it")
        with mock.patch.object(self.srv, "op_search", return_value={"ok": False, "error": "no-vectors"}):
            rc, out, err = run_cli(["search", "QT-2718"], clean_env())
            self.assertEqual(rc, 4)
            rc, out, err = run_cli(["search", "QT-2718", "--fallback-exact", "--json"], clean_env())
        self.assertEqual(rc, 0, err)
        resp = json.loads(out)
        self.assertEqual(resp["mode_used"], "exact")
        self.assertTrue(any("exact mode" in n for n in resp["notes"]))
        row = self.log_rows()[-1]
        self.assertEqual((row["mode"], row["mode_used"]), ("full", "exact"))

    def test_gpu_busy_note_names_the_bench(self):
        build_index()
        busy = {"ok": False, "error": "busy"}
        with mock.patch.object(self.srv, "ensure_embedder", return_value=dict(busy, owner={"role": "bench", "pid": 1})):
            rc, out, _ = run_cli(["search", "QT-2718", "--fallback-exact", "--json"], clean_env())
        self.assertEqual(rc, 0)
        self.assertTrue(any("GPU held by the benchmark" in n for n in json.loads(out)["notes"]))
        with mock.patch.object(client, "request", return_value=busy), \
                mock.patch.object(cmd_search, "gpu_holder", return_value={"role": "bench", "pid": 1}):
            rc, _, err = run_cli(["search", "QT-2718"], clean_env())
        self.assertEqual(rc, LS.EXIT_SERVER)
        self.assertIn("GPU held by the benchmark", err)
        self.assertIn("--fallback-exact", err, "without the flag, the message says what to do next")

    def test_server_request_carries_scope_asker_initiator(self):
        build_index()
        resp = {"ok": True, "search_id": 412, "mode_used": "fast", "notes": [], "timings": {"total_ms": 96},
                "results": []}
        with mock.patch.object(client, "request", return_value=resp) as req:
            rc, out, _ = run_cli(["search", "churn", "--fast", "--ws", "sewing", "--source", "files",
                                  "--exclude-session", SESSION_A[:8]], clean_env(CLAUDE_CODE_SESSION_ID=SESSION_B))
        self.assertEqual(rc, 1)                                        # no results
        kw = req.call_args[1]
        self.assertEqual(kw["mode"], "fast")
        self.assertEqual(kw["scope"]["ws"], [SEWING])
        self.assertEqual(kw["scope"]["sources"], ["file"])
        self.assertEqual(kw["scope"]["exclude_sessions"], [SESSION_A[:8], SESSION_B])
        self.assertEqual((kw["asker"], kw["initiator"], kw["session_id"]), ("claude-session", "unknown", SESSION_B))

    def test_initiator_defaults(self):
        build_index()
        self.assertIsNotNone(OWNER_ASKER, "the test profile names no owner's asker besides cli (log.owner_askers)")
        cases = [({}, [], ("cli", OWNER, None)),
                 ({"HAYFIND_ASKER": OWNER_ASKER}, [], (OWNER_ASKER, OWNER, None)),
                 ({"HAYFIND_ASKER": "smoke"}, [], ("smoke", "unknown", None)),
                 ({"CLAUDE_CODE_SESSION_ID": SESSION_B}, [], ("claude-session", "unknown", SESSION_B)),
                 ({"CLAUDE_CODE_SESSION_ID": SESSION_B}, ["--initiator", OWNER], ("claude-session", OWNER, SESSION_B)),
                 ({}, ["--asker", "smoke", "--initiator", "claude"], ("smoke", "claude", None))]
        for env, extra, want in cases:
            rc, out, err = run_cli(["search", "QT-2718", "--exact"] + extra, clean_env(**env))
            self.assertEqual(rc, 0, err)
            r = self.log_rows()[-1]
            self.assertEqual((r["asker"], r["initiator"], r["session_id"]), want, env)

    def test_a_session_without_initiator_is_told(self):
        # The hint names the flag only when the row would be logged 'unknown', with the word owner, never a name.
        build_index()
        env = clean_env(CLAUDE_CODE_SESSION_ID=SESSION_B)
        rc, out, err = run_cli(["search", "QT-2718", "--exact"], env)
        self.assertEqual(rc, 0, err)
        hint = "--initiator %s" % cmd_search.OWNER_WORD
        self.assertIn(hint, err)
        for extra in (["--initiator", "claude"], ["--no-log"]):
            rc, out, err = run_cli(["search", "QT-2718", "--exact"] + extra, env)
            self.assertEqual(rc, 0, err)
            self.assertNotIn(hint, err, extra)
        rc, out, err = run_cli(["search", "QT-2718", "--exact"], clean_env())
        self.assertNotIn(hint, err, "a terminal search is the owner's: no hint")

    def test_asking_session_is_excluded_unless_include_self(self):
        build_index()
        env = clean_env(CLAUDE_CODE_SESSION_ID=SESSION_B)
        rc, out, _ = run_cli(["search", "QT-2718", "--exact", "--source", "convo", "--json"], env)
        ids = [r["doc_id"] for r in json.loads(out)["results"]]
        self.assertEqual(ids, ["convo:" + SESSION_A])
        rc, out, _ = run_cli(["search", "QT-2718", "--exact", "--source", "convo", "--include-self", "--json"], env)
        self.assertEqual(sorted(r["doc_id"] for r in json.loads(out)["results"]),
                         sorted(["convo:" + SESSION_A, "convo:" + SESSION_B]))

    def test_no_log(self):
        build_index()
        run_cli(["search", "QT-2718", "--exact", "--no-log"], clean_env())
        self.assertFalse(C.P.log_db.exists())

    def test_show_prints_redacted_text_and_resolves_paths(self):
        build_index()
        rc, out, _ = run_cli(["show", "rem:abcd1234:R1"], clean_env())
        self.assertEqual(rc, 0)
        self.assertIn("Rinse the churn dasher", out)
        nfd = unicodedata.normalize("NFD", str(first_root() / FILE_REL))
        rc, out, _ = run_cli(["show", nfd, "--json"], clean_env())
        self.assertEqual(json.loads(out)["doc_id"], "file:" + FILE_REL)
        self.assertEqual(run_cli(["show", "file:nope.md"], clean_env())[0], 1)

    def test_status_reads_only_its_sources(self):
        build_index()
        db = C.open_index()
        db.execute("INSERT INTO runs VALUES ('r1', 'collect', '%s', '%s', 1, ?)"
                   % (zoned("2026-11-02T10:00:00"), zoned("2026-11-02T10:01:00")),
                   (json.dumps({"docs_changed": 3, "evicted_skipped": 2, "redactions.github-pat": 4,
                                "access.file": "ok", "not_a_stat": 9}),))
        db.execute("INSERT INTO pages(url_norm, url, status) VALUES ('https://a.example/', 'https://a.example/', 'ok')")
        db.commit()
        db.close()
        cov = C.P.vec_dir / "nemotron3-8b-abcd1234"
        cov.mkdir(parents=True)
        (cov / "coverage.json").write_text(json.dumps({"covered": 9, "missing": 1}))
        with mock.patch.object(cmd_status, "_vec_folder", side_effect=lambda k: cov if k == "nemotron3-8b" else None):
            rc, out, _ = run_cli(["status", "--json", "--no-scan"], clean_env())
        st = json.loads(out)
        self.assertEqual(st["runs"]["collect"]["stats"]["evicted_skipped"], 2)
        self.assertNotIn("not_a_stat", st["runs"]["collect"]["stats"])
        self.assertEqual(st["redactions"], {"github-pat": 4})
        self.assertEqual(st["pages"], {"ok": 1})
        self.assertEqual(st["vectors"]["main"]["coverage"]["pct"], 90.0)
        self.assertEqual(st["index"]["documents"]["file"], {"live": 2})
        rc, out, _ = run_cli(["status", "--no-scan"], clean_env())
        self.assertEqual(rc, 0)
        self.assertIn("redactions per rule", out)

    def test_status_shows_the_probing_collect_not_the_page_only_one(self):
        """The hourly job's `collect --source page` comes after the full collect and carries no access.* results;
        status must still show the run that read the protected sources."""
        build_index()
        db = C.open_index()
        db.execute("INSERT INTO runs VALUES ('main', 'collect', '%s', '%s', " % (zoned("2026-11-02T10:33:00"),
                                                                              zoned("2026-11-02T10:34:00")) +
                   "1, ?)", (json.dumps({"access.file": "denied", "evicted_skipped": 5, "docs_changed": 2}),))
        db.execute("INSERT INTO runs VALUES ('pg', 'collect', '%s', '%s', " % (zoned("2026-11-02T10:40:00"),
                                                                            zoned("2026-11-02T10:40:05")) +
                   "1, ?)", (json.dumps({"docs_unchanged": 0, "incomplete": []}),))
        db.commit()
        db.close()
        rc, out, _ = run_cli(["status", "--json", "--no-scan"], clean_env())
        runs = json.loads(out)["runs"]
        self.assertEqual((runs["collect"]["run_id"], runs["collect"]["stats"]["access.file"]), ("main", "denied"))
        self.assertEqual(runs["collect_pages"]["run_id"], "pg")
        rc, out, _ = run_cli(["status", "--no-scan"], clean_env())
        self.assertIn("access: file denied", out)
        self.assertIn("last collect (pages only): %s" % zoned("2026-11-02T10:40:00"), out)
        db = C.open_index()                                # a newer full collect: the page-only run drops out
        db.execute("INSERT INTO runs VALUES ('main2', 'collect', '%s', '%s'," % (zoned("2026-11-02T11:33:00"),
                                                                              zoned("2026-11-02T11:34:00")) +
                   " 1, ?)", (json.dumps({"access.file": "ok"}),))
        db.commit()
        db.close()
        runs = json.loads(run_cli(["status", "--json", "--no-scan"], clean_env())[1])["runs"]
        self.assertEqual(runs["collect"]["run_id"], "main2")
        self.assertNotIn("collect_pages", runs)

    def test_record_run_and_jobmeta(self):
        build_index()
        self.assertEqual(run_cli(["jobmeta", "set", "daily_day", "2026-11-02"])[0], 0)
        rc, out, _ = run_cli(["jobmeta", "get", "daily_day"])
        self.assertEqual(out.strip(), "2026-11-02")
        rc, _, _ = run_cli(["record-run", "--run-id", "job-1", "--kind", "job", "--started", zoned("2026-11-02T10:33:00"),
                            "--ok", "1", "--stats", '{"steps_ok": 4, "deferred_battery": 1}'])
        self.assertEqual(rc, 0)
        db = C.open_index(readonly=True)
        r = db.execute("SELECT kind, ok, stats FROM runs WHERE run_id='job-1'").fetchone()
        db.close()
        self.assertEqual((r[0], r[1], json.loads(r[2])["deferred_battery"]), ("job", 1, 1))

    def test_venv_commands_exec_the_deployed_copy(self):
        code = C.HOME / "code-1"
        (code / "hayfind" / "libexec").mkdir(parents=True)
        os.symlink("code-1", str(C.P.code))
        (code / "hayfind" / "libexec" / "hayfind-run").write_text("")
        venv = C.HOME / "venv" / "bin"
        venv.mkdir(parents=True)
        (venv / "python").write_text("#!/bin/sh\n")
        calls = []
        with mock.patch.object(os, "execve", side_effect=lambda *a: calls.append(a)), \
                mock.patch.object(os, "chdir"):
            LS.main(["embed", "--model", "main", "--full"])
            LS.main(["replay", "--since", "2026-11-01"])
        run = str(C.P.code / "hayfind" / "libexec" / "hayfind-run")
        self.assertEqual(calls[0][1][1:], ["-I", "-B", run, "embed", "run", "--model", "main", "--full"])
        self.assertEqual(calls[1][1][1:], ["-I", "-B", run, "replay", "run", "--since", "2026-11-01"])
        self.assertEqual(calls[0][2]["HF_HUB_OFFLINE"], "1")

# ------------------------------------------------------------------ result format

class TestFormat(Base):
    def resp(self):
        return {"ok": True, "search_id": 412, "query": "which churn did we buy", "mode_used": "full",
                "notes": ["index building: 43% of chunks have vectors"], "timings": {"total_ms": 11410},
                "results": [
                    {"rank": 1, "doc_id": "row:x#1", "source": "purchase", "title": "butter churn, glass jar 4 kg",
                     "date": "2026-08-14", "path": ROW_REL, "locations": [ROW_REL], "snippet": "order_number: 1",
                     "state": "live", "row": {"file": ROW_REL, "key": "1", "store": "Shop A"}},
                    {"rank": 2, "doc_id": "convo:" + SESSION_A, "source": "convo", "title": "Choosing a glass-jar churn",
                     "date": "2026-08-10", "snippet": LABEL + ": the 4 kg one fits the pantry", "state": "missing",
                     "session": {"id": SESSION_A, "short": SESSION_A[:8]}},
                    {"rank": 3, "doc_id": "file:" + FILE_REL, "source": "file", "title": "appliances.md",
                     "date": "2026-08-20", "path": FILE_REL, "locations": [FILE_REL, ARCH_REL], "snippet": "…",
                     "state": "evicted"},
                    {"rank": 4, "doc_id": "page:u", "source": "page", "title": "Glass jar churn review", "date": "2026-08-10",
                     "page": {"url": "https://example.com/r", "fetched_at": "2026-08-10T12:00", "sessions": ["a", "b"]}},
                    {"rank": 5, "doc_id": "rem:x:1", "source": "reminder", "title": "Rinse the churn dasher",
                     "date": "2026-08-25", "snippet": "Rinse the churn dasher",
                     "reminder": {"list": "Home", "open": False, "done": "2026-10-20", "due": None}},
                    {"rank": 6, "doc_id": "note:1", "source": "note", "title": "Churn notes", "date": "2026-08-12",
                     "note": {"folder": "Home"}}]}

    def test_text_layout(self):
        out = client.format_results(self.resp())
        lines = out.splitlines()
        self.assertEqual(lines[0], 'hayfind · "which churn did we buy" · full · 6 hits · 11.4 s · search 412')
        self.assertIn("note: index building", lines[1])
        # the owner's reader's own line (its spec's describe), else the generic one: no reader serves the source
        row_line = "Shop A · butter churn" if _owner.HAVE else "butter churn, glass jar 4 kg · "
        self.assertTrue(any(l.startswith("1. purchase  2026-08-14  " + row_line) for l in lines))
        self.assertTrue(any("session %s" % SESSION_A in l and "(transcript expired; text kept)" in l for l in lines))
        self.assertTrue(any("(+1 copy)" in l and "(evicted from iCloud)" in l for l in lines))
        self.assertTrue(any('"Glass jar churn review" https://example.com/r (snapshot 2026-08-10, from 2 sessions)' in l
                            for l in lines))
        self.assertTrue(any("Rinse the churn dasher · list Home · done 2026-10-20" in l for l in lines))
        self.assertFalse(any(l.strip() == "Rinse the churn dasher" for l in lines))     # no repeated snippet
        self.assertTrue(lines[-1].startswith("mark: hayfind mark 412 used <n>"))

    def test_json_round_trips(self):
        self.assertEqual(json.loads(client.format_results(self.resp(), as_json=True))["search_id"], 412)

    def test_no_results(self):
        out = client.format_results({"query": "q", "mode_used": "exact", "results": [], "search_id": None})
        self.assertIn("0 hits", out)
        self.assertIn("no results", out)
        self.assertNotIn("mark:", out)

# ------------------------------------------------------------------ exact mode

def _eval_router():
    """eval_a2.exact_strings and its regexes, lifted by ast (the bench is never imported)."""
    src = (BENCH_DIR / "eval_a2.py").read_text()
    tree = ast.parse(src)
    keep = [n for n in tree.body if (isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("_QUOTED", "_FILE", "_ID")
                                                                      for t in n.targets))
            or (isinstance(n, ast.FunctionDef) and n.name == "exact_strings")]
    ns = {"re": __import__("re")}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "eval_a2_router", "exec"), ns)
    return ns["exact_strings"]


class TestExact(Base):
    def setUp(self):
        Base.setUp(self)
        build_index()
        self.db = C.open_index(readonly=True)

    def tearDown(self):
        self.db.close()

    def ids(self, q, **scope):
        return [r["doc_id"] for r in exact.exact_search(self.db, q, C.Scope(**scope), k=20)]

    def test_router_is_eval_a2s_verbatim(self):
        """The router's strings are the benchmark's: frozen in fixtures/benchmark-outputs.json, and checked against
        the benchmark itself where it is here (_HAYFIND_TEST_BENCH_DIR)."""
        frozen = json.loads((HERE / "fixtures" / "benchmark-outputs.json").read_text(encoding="utf-8"))["router"]
        self.assertEqual(len(frozen), 5)
        ref = _eval_router() if (BENCH_DIR / "eval_a2.py").is_file() else None
        for q, want in frozen:
            self.assertEqual(exact._router_strings(q), want, q)
            if ref is not None:
                self.assertEqual(ref(q), want, q)
        self.assertEqual(exact.exact_strings("plain words here"), ["plain words here"])

    def test_thai_phrase_through_bigrams(self):
        self.assertEqual(self.ids("\u0e40\u0e04\u0e23\u0e37\u0e48\u0e2d\u0e07\u0e1b\u0e31\u0e48\u0e19\u0e40\u0e19\u0e22"), ["note:N1"])

    def test_thai_touching_digits_or_latin_letters(self):
        """A Thai word written against digits or Latin letters with no space still matches (thai_bigrams used to
        fuse the run's edge bigram with them into one FTS token)."""
        self.assertEqual(C.fts_text("\u0e23\u0e32\u0e04\u0e32100\u0e1a\u0e32\u0e17"), " \u0e23\u0e32 \u0e32\u0e04 \u0e04\u0e32 100 \u0e1a\u0e32 \u0e32\u0e17 ")
        self.assertEqual(C.thai_bigrams("\u0e23\u0e32\u0e04\u0e32100\u0e1a\u0e32\u0e17"), "\u0e23\u0e32 \u0e32\u0e04 \u0e04\u0e32100\u0e1a\u0e32 \u0e32\u0e17")     # the bench's, unchanged
        db = C.open_index()
        add_doc(db, "note:T1", "note", "\u0e23\u0e32\u0e04\u0e32", ["Note: \u0e23\u0e32\u0e04\u0e32 · Notes · 2026-08-12\n\u0e23\u0e32\u0e04\u0e32100\u0e1a\u0e32\u0e17"], extra={"folder": "Notes"})
        add_doc(db, "note:T2", "note", "\u0e0b\u0e37\u0e49\u0e2d", ["Note: \u0e0b\u0e37\u0e49\u0e2d · Notes · 2026-08-12\n\u0e0b\u0e37\u0e49\u0e2diPhone\u0e23\u0e32\u0e04\u0e32\u0e16\u0e39\u0e01"],
                extra={"folder": "Notes"})
        db.commit()
        db.close()
        self.assertEqual(sorted(self.ids("\u0e23\u0e32\u0e04\u0e32", sources=["note"])), ["note:N1", "note:T1", "note:T2"])   # N1: "\u0e23\u0e32\u0e04\u0e32\u0e14\u0e35"
        self.assertEqual(self.ids("100\u0e1a\u0e32\u0e17"), ["note:T1"])
        self.assertEqual(self.ids("iPhone"), ["note:T2"])

    def test_order_number_and_snippet_line(self):
        res = exact.exact_search(self.db, "order 123456789", C.Scope(), k=5)
        self.assertEqual(res[0]["doc_id"], "row:%s#123456789-1" % ROW_REL)
        self.assertIn("123456789", res[0]["snippet"])
        self.assertEqual(res[0]["matched"], "123456789")
        self.assertIsNone(res[0]["score_vec"])

    def test_duplicates_fold_with_the_live_copy_first(self):
        res = exact.exact_search(self.db, '"model QT-2718"', C.Scope(sources=["file"]), k=5)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["doc_id"], "file:" + FILE_REL)
        self.assertEqual(res[0]["locations"], [FILE_REL, ARCH_REL])

    def test_scope_filters(self):
        self.assertEqual(set(self.ids('"QT-2718"', sources=["convo"])), {"convo:" + SESSION_A, "convo:" + SESSION_B})
        self.assertEqual(set(self.ids('"QT-2718"', sources=["convo"], exclude_sessions=[SESSION_B[:8]])),
                         {"convo:" + SESSION_A})
        self.assertEqual(set(self.ids("churn", ws=[SEWING])),
                         {"file:" + FILE_REL, "row:%s#123456789-1" % ROW_REL})
        self.assertEqual(self.ids("churn", since="2026-08-24", until="2026-08-31"), ["rem:abcd1234:R1"])

    def test_and_then_or(self):
        groups, strings, how = exact.exact_groups(self.db, '"QT-2718" and "churn dasher"', C.Scope())
        self.assertEqual(how, "or")
        groups, strings, how = exact.exact_groups(self.db, '"QT-2718" "glass jar"', C.Scope())
        self.assertEqual(how, "and")

    def test_a_natural_question_falls_back_to_its_words(self):
        groups, strings, how = exact.exact_groups(self.db, "which churn dasher should I rinse", C.Scope())
        self.assertEqual(how, "terms")
        self.assertEqual(groups[0]["rep"], "rem:abcd1234:R1")

    def test_punctuation_only_finds_nothing_without_error(self):
        self.assertEqual(self.ids('"..."'), [])

# ------------------------------------------------------------------ the log, marking, inferred rewords

def unit(v):
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v]


def vec_at(base, other, cos):
    """A unit vector at exactly `cos` to unit `base`, built with unit `other` orthogonal to it."""
    s = (1 - cos * cos) ** 0.5
    return [cos * a + s * b for a, b in zip(base, other)]


E1, E2, E3 = [1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0]


class TestLog(Base):
    def setUp(self):
        Base.setUp(self)
        build_index()
        self.t0 = datetime(2026, 11, 2, 10, 0, tzinfo=zone())

    def search(self, query="q", qvec=E1, minutes=0, session=SESSION_B, asker="claude-session", mode="full",
               shown=("convo:" + SESSION_A, "file:" + FILE_REL)):
        return searchlog.record_search({
            "ts": (self.t0 + timedelta(minutes=minutes)).isoformat(timespec="seconds"), "asker": asker,
            "initiator": OWNER, "session_id": session, "query": query, "mode": mode, "mode_used": mode,
            "scope": C.Scope(), "k": 8, "qvec": qvec, "vec_top": [], "shown": list(shown),
            "embed_model": "nemotron3-8b@abcd1234"})

    def outcomes(self):
        db = searchlog.open_log(readonly=True)
        try:
            return db.execute("SELECT search_id, outcome, doc_ids, inferred FROM outcomes ORDER BY id").fetchall()
        finally:
            db.close()

    def test_reword_inferred_as_a_count_only(self):
        a = self.search(qvec=E1)
        b = self.search(qvec=vec_at(E1, E2, 0.8), minutes=5)
        self.assertEqual(self.outcomes(), [(a, "reworded", None, 1)])
        row = self.log_rows()[-1]
        self.assertEqual((row["prev_search_id"], round(row["prev_sim"], 2)), (a, 0.8))
        searchlog.mark(b, "used", ["2"], by="test")
        found = searchlog.found_searches()
        self.assertEqual([f["search_id"] for f in found], [b])            # the inference handed a nothing
        self.assertEqual(found[0]["answers"], ["file:" + FILE_REL])

    def test_no_reword_when_dissimilar_late_other_session_or_marked(self):
        a = self.search(qvec=E1)
        self.search(qvec=vec_at(E1, E2, 0.3), minutes=1)                  # below 0.60
        c = self.search(qvec=E3, minutes=30)                              # outside 15 min of the previous one
        self.search(qvec=E3, minutes=31, session=SESSION_A)               # another session
        searchlog.mark(c, "not-it", by="test")
        self.search(qvec=E3, minutes=32)                                  # c has an explicit mark
        self.assertEqual([o for o in self.outcomes() if o[3] == 1], [])

    def test_threshold_comes_from_the_calibration_file(self):
        C.P.state.mkdir(parents=True, exist_ok=True)
        (C.P.state / "reword-calibration.json").write_text(json.dumps({"threshold": 0.9}))
        self.assertEqual(searchlog.reword_sim(), 0.9)
        self.search(qvec=E1)
        self.search(qvec=vec_at(E1, E2, 0.8), minutes=1)
        self.assertEqual(self.outcomes(), [])

    def test_exact_searches_use_token_overlap(self):
        a = self.search(query="QT-2718 churn manual", qvec=None, mode="exact")
        self.search(query="QT-2718 churn manual pdf", qvec=None, mode="exact", minutes=2)
        self.assertEqual([o[:2] for o in self.outcomes()], [(a, "reworded")])

    def test_without_a_session_the_asker_chains(self):
        a = self.search(session=None, asker="search-agent")
        self.search(session=None, asker="search-agent", qvec=vec_at(E1, E2, 0.9), minutes=1)
        self.assertEqual([o[0] for o in self.outcomes()], [a])

    def test_mark_used_positions_and_documents(self):
        s = self.search()
        r = searchlog.mark(s, "used", ["1", "row:%s#123456789-1" % ROW_REL], by="t")
        self.assertEqual(r["doc_ids"], ["convo:" + SESSION_A, "row:%s#123456789-1" % ROW_REL])
        self.assertEqual(r["ranks"], [1, None])
        with self.assertRaises(searchlog.MarkError):
            searchlog.mark(s, "used", ["9"], by="t")
        with self.assertRaises(searchlog.MarkError):
            searchlog.mark(s, "used", [], by="t")
        with self.assertRaises(searchlog.MarkError):
            searchlog.mark(s, "not-it", ["1"], by="t")

    def test_found_resolves_path_url_session_prefix_and_nfd(self):
        s = self.search()
        nfd = unicodedata.normalize("NFD", str(first_root() / FILE_REL))
        self.assertEqual(searchlog.mark(s, "not-it", found=nfd, by="t")["doc_ids"], ["file:" + FILE_REL])
        self.assertEqual(searchlog.mark(s, "kept-prompting", found="https://EXAMPLE.com/churn-review#x", by="t")["doc_ids"],
                         ["page:https://example.com/churn-review"])
        self.assertEqual(searchlog.mark(s, "reworded", found=SESSION_A[:8], by="t")["doc_ids"], ["convo:" + SESSION_A])
        with self.assertRaises(searchlog.MarkError) as cm:
            searchlog.mark(s, "not-it", found="nothing/like/this.md", by="t")
        self.assertIn("tried", str(cm.exception))
        o = self.outcomes()
        self.assertEqual([x[1] for x in o], ["not_it", "kept_prompting", "reworded"])

    def test_mark_last_by_session_then_asker(self):
        a = self.search(session=SESSION_A)
        b = self.search(session=None, asker="search-agent", minutes=1)
        self.assertEqual(searchlog.mark("last", "not-it", session_id=SESSION_A, asker="cli", by="t")["search_id"], a)
        self.assertEqual(searchlog.mark("last", "not-it", session_id="ffffffff-0000-0186-047e-557b93e6a903",
                                     asker="search-agent", by="t")["search_id"], b)
        with self.assertRaises(searchlog.MarkError):
            searchlog.mark("last", "not-it", session_id=None, asker="nobody", by="t")

    def test_cli_mark(self):
        from _inproc_server import inproc_server
        s = self.search()
        with inproc_server():                       # mark goes through the server: one in this process answers
            rc, out, _ = run_cli(["mark", str(s), "used", "2"], clean_env())
            self.assertEqual(rc, 0)
            self.assertIn("marked used", out)
            rc, out, err = run_cli(["mark", str(s), "not-it", "--found", "zzz/none.md"], clean_env())
            self.assertEqual(rc, 5)
            self.assertIn("resolves to no document", err)
            rc, out, _ = run_cli(["mark", "last", "kept-prompting", "--json"],
                                 clean_env(CLAUDE_CODE_SESSION_ID=SESSION_B))
        self.assertEqual(json.loads(out)["search_id"], s)

    def test_found_searches_lists_explicit_answers_by_mode(self):
        a = self.search(mode="exact", qvec=None)
        b = self.search(minutes=20)
        searchlog.mark(a, "used", ["1"], by="t")
        searchlog.mark(b, "not-it", by="t")                                  # no answer: not a found search
        self.assertEqual(searchlog.found_searches(), [])
        self.assertEqual([f["search_id"] for f in searchlog.found_searches(modes=("exact",))], [a])

    def test_readers_open_a_wal_log_without_its_shm(self):
        """log.db as the venv's SQLite leaves it after the server's last close, or as a `.backup` copy arrives
        from restore or cutover: WAL mode, no -wal, no -shm. Apple's SQLite refuses that read-only ("unable to
        open database file"), which crashed `status`; every reader must still read it."""
        a = self.search()
        searchlog.mark(a, "used", ["1"], by="t")
        for suf in ("-wal", "-shm"):
            try:
                os.unlink(str(C.P.log_db) + suf)
            except FileNotFoundError:
                pass
        with open(str(C.P.log_db), "rb") as fh:
            self.assertEqual(fh.read(20)[18:20], b"\x02\x02")              # still WAL mode in the header
        self.assertEqual([r["search_id"] for r in self.log_rows()], [a])
        self.assertEqual([f["search_id"] for f in searchlog.found_searches()], [a])
        rc, out, _ = run_cli(["status", "--json", "--no-scan"], clean_env())
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["log"]["searches"], 1)

    def test_no_log_yet_means_no_found_searches(self):
        self.assertFalse(C.P.log_db.exists())
        self.assertEqual(searchlog.found_searches(), [])
        self.assertFalse(C.P.log_db.exists())


class TestCalibrate(Base):
    def files(self, pair_cos, near_duplicates=False):
        rnd = random.Random(1)
        dim = 256
        queries, reword, vecs = [], {}, {}

        def rand_unit():
            return unit([rnd.gauss(0, 1) for _ in range(dim)])
        base = rand_unit()
        for i, c in enumerate(pair_cos):
            q = "question %d" % i
            # near duplicates: every question within ~0.9 of every other, so random pairs pass any low bar
            v = unit([b + rnd.gauss(0, 1) * 0.02 for b in base]) if near_duplicates else rand_unit()
            other = rand_unit()
            dot = sum(a * b for a, b in zip(v, other))
            ortho = unit([o - dot * a for o, a in zip(other, v)])
            w = vec_at(v, ortho, c)
            reword[q] = {"rewrite": "rewrite %d" % i}
            vecs[hashlib.sha1(("query: \x00" + q).encode()).hexdigest()] = v
            vecs[hashlib.sha1(("query: \x00" + "rewrite %d" % i).encode()).hexdigest()] = w
        d = Path(tempfile.mkdtemp(prefix="ls-e-cal-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(d), True)
        (d / "queries.json").write_text(json.dumps(vecs))
        (d / "reword.json").write_text(json.dumps(reword))
        return d / "queries.json", d / "reword.json"

    def test_threshold_is_the_80_percent_point(self):
        q, r = self.files([0.50 + 0.01 * i for i in range(30)])
        res = searchlog.calibrate(q, r)
        self.assertEqual(res["threshold"], 0.56)
        self.assertGreaterEqual(res["rewrite_pass"], 0.8)
        self.assertLessEqual(res["random_pass"], 0.005)

    def test_raised_until_random_pairs_pass_rarely(self):
        q, r = self.files([0.50 + 0.01 * i for i in range(30)], near_duplicates=True)
        res = searchlog.calibrate(q, r)
        self.assertGreater(res["threshold"], 0.56)
        self.assertLessEqual(res["random_pass"], 0.005)

    def test_cli_writes_only_with_write(self):
        q, r = self.files([0.50 + 0.01 * i for i in range(30)])
        rc, out, _ = run_cli(["calibrate-reword", "--queries", str(q), "--reword", str(r)])
        self.assertEqual(rc, 0)
        self.assertFalse((C.P.state / "reword-calibration.json").exists())
        rc, out, _ = run_cli(["calibrate-reword", "--queries", str(q), "--reword", str(r), "--write"])
        self.assertEqual(json.loads((C.P.state / "reword-calibration.json").read_text())["threshold"], 0.56)
        self.assertEqual(searchlog.reword_sim(), 0.56)

# ------------------------------------------------------------------ report

class TestReport(Base):
    def fill(self, n, a_better=True):
        db = searchlog.open_log()
        names = report.method_names()
        with db:
            for i in range(n):
                db.execute("INSERT INTO searches(search_id, ts, asker, initiator, query, mode, mode_used, scope, k, "
                           "vec_top, shown) VALUES (?, ?, 'cli', ?, 'q', 'full', 'full', '{}', 8, "
                           "'[]', '[]')", (i + 1, zoned("2026-11-01T10:00:00"), OWNER if i % 2 else "claude"))
                db.execute("INSERT INTO outcomes(search_id, ts, outcome, doc_ids, inferred) VALUES (?, 'x', 'used', ?, 0)",
                           (i + 1, json.dumps(["file:x%d.md" % i])))
                rr = {names["vec_main"]: 0.5, names["rr_main"]: 1.0 if a_better else 0.5,
                      names["vec_ch"]: 0.5, names["rr_ch"]: 1.0 if a_better else 0.5}
                for m, v in rr.items():
                    db.execute("INSERT INTO replays VALUES (?, ?, '[]', 1, ?, 10, 'x', '1', '[]')", (i + 1, m, v))
        db.close()

    def test_compare_basics(self):
        c = report.compare([1.0] * 40, [0.5] * 40)
        self.assertEqual((c["wins"], c["losses"], c["verdict"]), (40, 0, "A better"))
        self.assertEqual((c["d_r1"], c["d_r5"]), (40, 0))
        c = report.compare([0.5, 1.0], [0.5, 1.0])
        self.assertEqual((c["p"], c["verdict"]), (1.0, "no measurable difference"))
        self.assertEqual(report.compare([], [])["verdict"], "no data")
        with self.assertRaises(ValueError):
            report.compare([1.0], [])

    def test_below_min_found_says_how_many_more(self):
        self.fill(10)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(report.main([]), 0)
        self.assertIn("40 more replayed found searches needed", out.getvalue())
        self.assertIn("verdicts: not yet", out.getvalue())

    def test_verdicts_pairs_and_mail_once(self):
        self.fill(60)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(report.main(["--mail-once", "--json"]), 0)
            self.assertEqual(report.main(["--mail-once"]), 0)
        rep = json.loads(out.getvalue().split("\nhayfind · real-use report")[0])
        self.assertTrue(rep["ready"])
        groups = {g["group"]: g for g in rep["pairs"][0]["groups"]}
        self.assertEqual(groups["all"]["n"], 60)
        self.assertEqual(groups[OWNER]["n"], 30)
        self.assertEqual(groups["file"]["n"], 60)
        self.assertEqual(groups["all"]["verdict"], "no measurable difference")   # rr20 f2llm == rr20 nemotron
        keep = {g["group"]: g for g in rep["pairs"][2]["groups"]}["all"]
        self.assertEqual(keep["verdict"], "A better")
        self.assertIn("keep the reranker: yes", "\n".join(rep["verdicts"]))
        mails = [json.loads(l) for l in (C.P.state / "alerts-dry.jsonl").read_text().splitlines()]
        self.assertEqual(len(mails), 1)                                     # --mail-once: only the first time
        self.assertNotIn("q", mails[0]["body"].split())                     # no query text in the mail
        db = searchlog.open_log(readonly=True)
        self.assertEqual(db.execute("SELECT COUNT(*), SUM(mailed) FROM reports").fetchone(), (2, 1))
        db.close()
        name, size, mime = mails[0]["attachments"][0]                       # the charts ride along as a PDF
        self.assertTrue(name.startswith("report-") and name.endswith(".pdf"), name)
        self.assertEqual(mime, "application/pdf")
        self.assertGreater(size, 2000)
        self.assertIn("attached PDF", mails[0]["body"])
        self.assertIn("Keep the reranker", mails[0]["body"])                # the plain verdict is in the body too

    @staticmethod
    def pdf_text(path):
        """The text a PDF draws: its Tj strings, decompressed (enough to check the words, no poppler needed)."""
        import re
        import zlib
        raw = Path(path).read_bytes()
        out = []
        unesc = lambda s: re.sub(r"\\([0-7]{3}|.)",                         # noqa: E731
                                 lambda e: chr(int(e.group(1), 8)) if len(e.group(1)) == 3 else e.group(1), s)
        for m in re.finditer(rb"stream\n(.*?)\nendstream", raw, re.S):
            out += [unesc(s) for s in re.findall(r"\(((?:\\.|[^\\)])*)\) Tj", zlib.decompress(m.group(1)).decode("latin-1"))]
        return raw, "\n".join(out)

    def test_pdf_preview_below_min_found(self):
        self.fill(10)
        path = C.HOME / "preview.pdf"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(report.main(["--pdf", str(path)]), 0)
        raw, text = self.pdf_text(path)
        self.assertTrue(raw.startswith(b"%PDF-1.4") and raw.rstrip().endswith(b"%%EOF"))
        self.assertEqual(raw.count(b"/Type /Page "), 2)
        self.assertIn("Preview: 10 of 50", text)
        self.assertIn("Not enough searches yet", text)
        self.assertIn("Main model + reranker (what you use now)", text)
        self.assertNotIn("(q)", text)                                       # no query text, ever

    def test_a_pdf_that_fails_still_mails(self):
        self.fill(60)
        from hayfind import report_pdf
        with mock.patch.object(report_pdf, "render", side_effect=RuntimeError("boom")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(report.main(["--mail-once"]), 0)
        mail = json.loads((C.P.state / "alerts-dry.jsonl").read_text().splitlines()[-1])
        self.assertEqual(mail["attachments"], [])
        self.assertIn("failed to build (RuntimeError: boom)", mail["body"])

# ------------------------------------------------------------------ notify

MAIL = _owner.plugin("owner_hooks").MAIL_NAME if _owner.HAVE else "macos"   # the owner's mailer, by name
# The subjects' prefix: the owner's mailer's own, or the built-in backends' default without the private folder.
PREFIX = _owner.plugin("owner_hooks").MAIL_PREFIX if _owner.HAVE else notify.DEFAULT_PREFIX
OWNER_PATHS = [str(_owner.PLUGINS)] if _owner.HAVE else []


class TestNotify(_owner.cases("Notify"), Base):
    """The notifier, with the owner's mailer when it is here; its real-send test is private (_owner.cases)."""

    def setUp(self):
        super().setUp()
        # The subjects below are the owner's mailer's, which a profile picks by name, when the private folder is here;
        # else the built-in macos backend's (the default).
        d = Path(tempfile.mkdtemp(prefix="ls-e-np-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(d), True)
        (d / "profile.json").write_text(json.dumps({"contract": "profile", "contract_version": 1,
                                                    "notify": {"backend": MAIL},
                                                    "plugin_paths": OWNER_PATHS}))
        p = mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(d / "profile.json")})
        p.start()
        self.addCleanup(p.stop)

    def dry(self):
        p = C.P.state / "alerts-dry.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def test_dry_run_and_24h_debounce(self):
        self.assertEqual(notify.alert("job", "index job failed", "step collect exit 1"), "dry run")
        self.assertEqual(notify.alert("job", "index job failed", "other counts"), "debounced")
        self.assertEqual(notify.alert("job", "deploy failed", "x"), "dry run")
        self.assertEqual(notify.alert("job", "deploy failed", "x", debounce_s=0), "dry run")
        subs = [m["subject"] for m in self.dry()]
        self.assertEqual(subs, [PREFIX + "index job failed", PREFIX + "deploy failed", PREFIX + "deploy failed"])
        self.assertIn("Logs:", self.dry()[0]["body"])
        st = json.loads((C.P.state / "alerts.json").read_text())
        self.assertEqual(len(st), 2)

    def test_without_the_state_folder_it_debounces_in_library_logs(self):
        fake_home = Path(tempfile.mkdtemp(prefix="ls-e-nh-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(fake_home), True)
        with mock.patch.dict(os.environ, {"HAYFIND_HOME": str(fake_home / "gone")}), \
                mock.patch.object(Path, "home", return_value=fake_home):
            self.assertEqual(notify.alert("freshness", "state folder gone", "x"), "dry run")
        self.assertTrue((fake_home / "Library" / "Logs" / "hayfind" / "alerts.json").exists())
        self.assertFalse((fake_home / "gone").exists())

# ------------------------------------------------------------------ the client

STUB_SERVER = r'''
import json, os, socket, sys
path = sys.argv[sys.argv.index("--bind") + 1]
mode = os.environ.get("_HAYFIND_STUB_MODE", "ok")   # a test hook: TestClient hands it to the stub
if mode == "die":
    sys.exit(3)
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind(path)
s.listen(4)
s.settimeout(60)                      # a stub a failed test left behind exits on its own
with open(os.path.join(os.environ["HAYFIND_HOME"], "stub-env.json"), "w") as f:
    json.dump({k: v for k, v in os.environ.items() if k.startswith(("HAYFIND_", "HF_", "TRANSFORMERS_", "PATH"))}, f)
while True:
    try:
        c, _ = s.accept()
    except socket.timeout:
        sys.exit(0)
    c.settimeout(10)
    req = json.loads(c.makefile("r").readline())
    if mode == "protocol":
        resp = {"ok": False, "error": "protocol"}
    elif req["op"] == "search":
        resp = {"ok": True, "search_id": 7, "mode_used": req["mode"], "notes": [], "timings": {"total_ms": 5},
                "results": []}
    else:
        resp = {"ok": True, "op": req["op"]}
    c.sendall((json.dumps(resp) + "\n").encode())
    c.close()
    if req["op"] == "shutdown":
        os.unlink(path)
        sys.exit(0)
'''


class TestClient(Base):
    def setUp(self):
        Base.setUp(self)
        code = C.HOME / "code-1"
        (code / "hayfind" / "libexec").mkdir(parents=True)
        os.symlink("code-1", str(C.P.code))
        (code / "hayfind" / "libexec" / "hayfind-run").write_text(STUB_SERVER)
        os.environ["HAYFIND_VENV_PYTHON"] = "/usr/bin/python3"
        client._LAUNCHD = None
        # The stub's mode is a hook (_HAYFIND_*), which spawn_env never passes to a server: hand it on here.
        real_spawn_env = client.spawn_env

        def spawn_env():
            env = real_spawn_env()
            if "_HAYFIND_STUB_MODE" in os.environ:
                env["_HAYFIND_STUB_MODE"] = os.environ["_HAYFIND_STUB_MODE"]
            return env
        patcher = mock.patch.object(client, "spawn_env", spawn_env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        try:
            client.request("shutdown", timeout_s=5, spawn=False)
        except client.ServerError:
            pass
        os.environ.pop("HAYFIND_VENV_PYTHON", None)
        os.environ.pop("_HAYFIND_STUB_MODE", None)

    def test_direct_spawn_answers_and_says_so(self):
        self.assertFalse(client.use_launchd())                      # a test home never uses launchd's socket
        r = client.request("ping", timeout_s=20)
        self.assertEqual((r["ok"], r["via"]), (True, "direct"))
        r = client.request("search", query="q", mode="fast", scope={}, k=8)
        self.assertIn(client.NOTE_DIRECT, r["notes"])
        env = json.loads((C.HOME / "stub-env.json").read_text())
        self.assertEqual(env["HF_HUB_OFFLINE"], "1")
        self.assertEqual(env["HAYFIND_HOME"], str(C.HOME))
        self.assertTrue((C.P.logs / "server.log").exists())
        self.assertEqual(client.request("shutdown", spawn=False)["op"], "shutdown")
        with self.assertRaises(client.ServerError):
            client.request("ping", timeout_s=2, spawn=False)

    def test_protocol_mismatch_says_deploy(self):
        os.environ["_HAYFIND_STUB_MODE"] = "protocol"
        with self.assertRaises(client.ProtocolError) as cm:
            client.request("ping", timeout_s=20)
        self.assertIn("deploy", str(cm.exception))
        os.environ["_HAYFIND_STUB_MODE"] = "ok"

    def test_a_server_that_dies_is_reported(self):
        os.environ["_HAYFIND_STUB_MODE"] = "die"
        with self.assertRaises(client.ServerError) as cm:
            client.request("ping", timeout_s=20)
        self.assertIn("exited", str(cm.exception))

    def test_launchd_only_for_the_real_home(self):
        client._LAUNCHD = None
        with mock.patch.dict(os.environ, {"HAYFIND_NO_LAUNCHD": ""}):
            self.assertFalse(client.use_launchd())

# ------------------------------------------------------------------ the shell scripts under a fake $HOME

STUB_LS = r'''
import json, os, sys
H = os.environ["HAYFIND_HOME"]
a = sys.argv[1:]
with open(os.path.join(H, "calls.jsonl"), "a") as f:
    f.write(json.dumps({"prog": "hayfind", "argv": a, "raw": os.environ.get("HAYFIND_APPLE_RAW"),
                        "job_run": os.environ.get("_HAYFIND_JOB_RUN")}) + "\n")
if a[:1] == ["jobmeta"]:
    p = os.path.join(H, "jobmeta.json")
    d = json.load(open(p)) if os.path.exists(p) else {}
    if a[1] == "get":
        if a[2] in d:
            print(d[a[2]])
        sys.exit(0)
    d[a[2]] = a[3] if len(a) > 3 else ""
    json.dump(d, open(p, "w"))
    sys.exit(0)
if a[:1] == ["record-run"]:
    with open(os.path.join(H, "runs.jsonl"), "a") as f:
        f.write(json.dumps(a) + "\n")
    sys.exit(0)
name = a[0].upper().replace("-", "_") if a else "NONE"
if a[:1] == ["collect"] and "--source" in a:
    name = "COLLECT_PAGE"
sys.exit(int(os.environ.get("STUB_%s_RC" % name, "0")))
'''

STUB_VENV = r'''#!/bin/bash
echo "$*" >> "$HAYFIND_HOME/venv-calls.txt"
while [ "${1#-}" != "${1:-}" ]; do shift; done      # the interpreter's own flags (-I -B) before the module
case "$1 ${2:-}" in
  *hayfind-run" embed")
    seq="$HAYFIND_HOME/embed-seq.txt"
    if [ -s "$seq" ]; then rc=$(/usr/bin/head -1 "$seq"); /usr/bin/sed -i '' '1d' "$seq"; exit "$rc"; fi
    case " $* " in *" challenger "*) exit "${STUB_CHALLENGER_RC:-0}" ;; esac
    exit "${STUB_EMBED_RC:-0}" ;;
  *hayfind-run" replay") exit "${STUB_REPLAY_RC:-0}" ;;
esac
exit 0
'''

PINS = (("nvidia/Nemotron-3-Embed-8B-BF16", "d1f2f25730bbd775b99b29185134bc86653bf2d1"),
        ("codefuse-ai/F2LLM-v2-4B", "3e5652543fb453386a9bba24d82702da4f3a0427"),
        ("nvidia/Nemotron-3.5-Rerank-8B-BF16", "f88f8d9104726747791283ab156d2fcdb29e90a7"))


def write_exec(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    p.chmod(0o755)


class World(object):
    """A fake $HOME holding a files root and a work tree of copies of the real scripts, notify and the hayfind-run
    shim, a stub CLI (libexec/hayfind), stubs of the owner's helpers where the private folder is (the plug-in's
    DEPLOY_FILES, at their ~/ places), a stub venv and a stub launchctl."""

    def __init__(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="ls-e-w-", dir="/tmp")))
        self.home = self.root / "h"
        self.ls = self.home / ".hayfind-test"           # the state home, not the default one
        self.files_root = self.home / "Documents" / "Files"
        self.eng = self.home / "src" / "hayfind"
        self.pkg = self.eng / "src" / "hayfind"
        self.libexec = self.pkg / "libexec"
        self.libexec.mkdir(parents=True)
        for f in ENG_FILES + ("hayfind-run",):
            shutil.copy2(str(LIBEXEC / f), str(self.libexec / f))
        if _owner.HAVE:                                  # the owner's earlier installer, private since the split
            shutil.copy2(str(_owner.LEGACY / "install.sh"), str(self.libexec / "install.sh"))
        for f in PKG_FILES:
            shutil.copy2(str(PKG / f), str(self.pkg / f))
        (self.libexec / "hayfind").write_text(STUB_LS)
        (self.pkg / "dummy.py").write_text("# v1\n")
        self.files_root.mkdir(parents=True)
        self.ls.mkdir(mode=0o700, parents=True)
        # the world's own zone, the tests' invented one: never the run's profile's or this Mac's, which its
        # children (no TZ in env()) would otherwise take, so a job's day doesn't follow the machine
        self.zone = _legacy_zone.zone_of(_legacy_zone.TEST_OVERLAY)
        if self.zone is None:
            raise AssertionError("%s names no zone" % _legacy_zone.TEST_OVERLAY.name)
        prof = self.home / ".config" / "hayfind" / "profile.json"      # the in-place mailer, by the profile's choice
        prof.parent.mkdir(parents=True)
        prof.write_text(json.dumps({"contract": "profile", "contract_version": 1, "tier": "large",   # the PINS
                                    "timezone": self.zone,
                                    "models": {"embedder": "nemotron3-8b", "challenger": "f2llm-v2-4b",
                                               "reranker": "nemotron35-rerank-8b"},
                                    "notify": {"backend": MAIL},
                                    "plugin_paths": [str(_owner.PLUGINS)] if _owner.HAVE else []}))
        for dest, src in sorted(_owner.deploy_sources().items() if _owner.HAVE else ()):   # the owner's helpers,
            p = Path(src.replace("~", str(self.home), 1))                              # stubs at their ~/ places
            if src.startswith("~/") and not p.exists():
                write_exec(p, "# %s\n" % p.name)
        write_exec(self.ls / "venv" / "bin" / "python", STUB_VENV)
        self.launchctl = self.root / "launchctl"
        write_exec(self.launchctl, '#!/bin/bash\necho "$*" >> "%s/launchctl-calls.txt"\nexit "${STUB_LAUNCHCTL_RC:-0}"\n'
                   % self.root)
        self.hf = self.home / ".cache" / "huggingface" / "hub"
        for repo, rev in PINS:
            d = self.hf / ("models--%s--%s" % tuple(repo.split("/"))) / "snapshots" / rev
            d.mkdir(parents=True)
            (d / "config.json").write_text("{}")
            (d / "model.safetensors").write_text("weights")

    def env(self, **kw):
        e = {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "HAYFIND_HOME": str(self.ls), FIRST_ROOT_VAR: str(self.files_root),
             "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1", "HAYFIND_FAKE_NOW": "10:00",
             "HAYFIND_FAKE_BATTERY": "0", "_HAYFIND_LAUNCHCTL": str(self.launchctl), "_HAYFIND_SELFHEAL_TRIES": "1",
             # the scheduler's readings: idle, cool, no pressure, memory to spare, no search, so a tick goes heavy;
             # and `models challenger-ready` answers 1 (nothing to build), as no challenger index exists here
             "HAYFIND_FAKE_IDLE": "3600", "HAYFIND_FAKE_THERMAL": "nominal", "HAYFIND_FAKE_PRESSURE": "normal",
             "HAYFIND_FAKE_FREE_GIB": "48", "HAYFIND_FAKE_PEAK_GIB": "4", "HAYFIND_FAKE_SEARCH": "0",
             "STUB_MODELS_RC": "1"}
        e.update({k: str(v) for k, v in kw.items()})
        return e

    def run(self, script, *args, **env):
        return subprocess.run(["/bin/bash", str(self.libexec / script)] + list(args), env=self.env(**env),
                              capture_output=True, text=True, timeout=120)

    def calls(self):
        p = self.ls / "calls.jsonl"
        return [json.loads(l)["argv"] for l in p.read_text().splitlines()] if p.exists() else []

    def venv_calls(self):
        p = self.ls / "venv-calls.txt"
        return p.read_text().splitlines() if p.exists() else []

    def runs(self):
        p = self.ls / "runs.jsonl"
        out = []
        for l in (p.read_text().splitlines() if p.exists() else []):
            a = json.loads(l)
            out.append({"ok": int(a[a.index("--ok") + 1]), "stats": json.loads(a[a.index("--stats") + 1])})
        return out

    def alerts(self):
        p = self.ls / "state" / "alerts-dry.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def job_log(self):
        return "\n".join(p.read_text() for p in sorted((self.ls / "logs").glob("job-*.log")))

    def code_dirs(self):
        return sorted(p.name for p in self.ls.glob("code-*"))

    def reset_calls(self):
        for n in ("calls.jsonl", "venv-calls.txt", "runs.jsonl"):
            p = self.ls / n
            if p.exists():
                p.unlink()

    def close(self):
        shutil.rmtree(str(self.root), ignore_errors=True)


class TestRunJob(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def test_runs_around_the_clock_with_no_deadline(self):
        """Hourly around the clock since 2026-11-17: no 02–17 gate in run_job.sh and no --deadline 17:55 on
        any step, so a scheduled run at 00:33, 17:56 or 20:33 does every hourly step. The daily steps still wait
        for the first run after 03:00, so 00:33 runs none of them and 17:56 (today's first) runs them."""
        for now in ("00:33", "17:56", "20:33"):
            self.w.reset_calls()
            r = self.w.run("run_job.sh", HAYFIND_FAKE_NOW=now)
            self.assertEqual(r.returncode, 0, now + r.stderr + self.w.job_log())
            self.assertNotIn("outside", r.stderr)
            calls, v = self.w.calls(), self.w.venv_calls()
            self.assertIn(["collect", "--incremental"], calls, now)
            self.assertIn(["collect", "--source", "page"], calls, now)
            self.assertTrue(any("hayfind-run embed run --model main --incremental --wait-gpu 20 --max-minutes 60" in l
                                for l in v), (now, v))
            self.assertFalse(any("--deadline" in c for c in calls), (now, calls))
            self.assertFalse(any("--deadline" in l for l in v), (now, v))
            s = self.w.runs()[-1]
            self.assertEqual((s["ok"], s["stats"]["steps_failed"]), (1, 0), now)
            self.assertNotIn("deferred_deadline", s["stats"])
            if now == "00:33":
                self.assertNotIn(["gc"], calls)
                self.assertFalse(any("hayfind-run replay" in l for l in v), v)
            if now == "17:56":
                self.assertIn(["gc"], calls)
                self.assertTrue(any(l.endswith("hayfind-run replay run") for l in v), v)

    def test_first_run_deploys_and_runs_every_step(self):
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(self.w.zone)                  # the job's day is in the world's profile's zone
        days = {datetime.now(zone).strftime("%Y-%m-%d")}
        r = self.w.run("run_job.sh")
        days.add(datetime.now(zone).strftime("%Y-%m-%d"))     # and after: a run across midnight there passes too
        self.assertEqual(r.returncode, 0, r.stderr + self.w.job_log())
        code = self.w.ls / "code"
        self.assertTrue(code.is_symlink())
        dep = json.loads((code / "DEPLOYED.json").read_text())
        self.assertIn("hayfind/libexec/hayfind", dep["sources"])
        self.assertIn("hayfind/notify.py", dep["sources"])
        self.assertEqual(len(dep["tree_hash"]), 64)
        owners = _owner.deploy_sources() if _owner.HAVE else {}
        self.assertEqual([s for s in dep["sources"] if s.startswith("vendor/") and s not in owners], [],
                         "vendor/ holds only the plug-in's helpers: nothing reads a vendored list any more")
        for dest in owners:                                      # every helper of the owner's plug-in, when it's here
            self.assertIn(dest, dep["sources"])
            self.assertTrue((code / dest).is_file(), dest)
        calls = self.w.calls()
        self.assertIn(["collect", "--incremental"], calls)
        self.assertIn(["pages", "fetch", "--new", "--max", "60", "--retry"], calls)
        self.assertIn(["collect", "--source", "page"], calls)
        self.assertIn(["gc"], calls)
        self.assertIn(["report", "--min-found", "50", "--mail-once"], calls)
        v = self.w.venv_calls()
        self.assertTrue(any(l.endswith("hayfind-run embed run --model main --incremental --wait-gpu 20 --max-minutes 60")
                            for l in v), v)
        self.assertTrue(any(l.endswith("hayfind-run replay run") for l in v), v)
        self.assertFalse(any("challenger" in l for l in v))          # no challenger index yet
        run = self.w.runs()[-1]
        self.assertEqual(run["ok"], 1)
        self.assertEqual(run["stats"]["deployed"], 1)
        self.assertEqual(run["stats"]["steps_failed"], 0)
        self.assertIn(json.loads((self.w.ls / "jobmeta.json").read_text())["daily_day"], days)

    def test_unchanged_sources_deploy_nothing_and_a_change_swaps_the_symlink(self):
        self.assertEqual(self.w.run("run_job.sh").returncode, 0)
        first = os.readlink(str(self.w.ls / "code"))
        r = self.w.run("run_job.sh")
        self.assertIn("deploy: up to date", r.stderr)
        self.assertEqual(os.readlink(str(self.w.ls / "code")), first)
        self.assertEqual(self.w.code_dirs(), [first])
        self.assertEqual(self.w.runs()[-1]["stats"]["deployed"], 0)
        self.w.reset_calls()
        self.w.run("run_job.sh")
        self.assertNotIn(["gc"], self.w.calls())                     # the daily steps ran once today
        for i in range(2, 6):
            (self.w.pkg / "dummy.py").write_text("# v%d\n" % i)
            r = self.w.run("deploy.sh")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("deployed code-", r.stdout)
            self.assertEqual((self.w.ls / "code" / "hayfind" / "dummy.py").read_text(), "# v%d\n" % i)
        self.assertEqual(len(self.w.code_dirs()), 3)                 # the current one and two previous
        self.assertIn(os.readlink(str(self.w.ls / "code")), self.w.code_dirs())
        self.assertNotIn(first, self.w.code_dirs())

    def test_a_running_jobs_code_folder_is_never_pruned(self):
        """job_steps.sh runs from its own code-<stamp> for up to ~80 min; deploys made meanwhile keep that folder
        while its marker's pid lives. A finished job leaves no marker."""
        self.assertEqual(self.w.run("run_job.sh").returncode, 0)
        first = os.readlink(str(self.w.ls / "code"))
        inuse = self.w.ls / "run" / "code-inuse"
        self.assertEqual(list(inuse.iterdir()), [])                  # the job removed its own marker
        live = subprocess.Popen(["/bin/sleep", "60"])
        self.addCleanup(live.wait)
        self.addCleanup(live.kill)
        (inuse / ("%s.%d" % (first, live.pid))).write_text("")
        for i in range(2, 6):
            (self.w.pkg / "dummy.py").write_text("# v%d\n" % i)
            r = self.w.run("deploy.sh")
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(first, self.w.code_dirs())
        self.assertIn("kept %s: a running job still uses it" % first, r.stdout)
        live.kill()
        live.wait()
        (self.w.pkg / "dummy.py").write_text("# v6\n")
        self.assertEqual(self.w.run("deploy.sh").returncode, 0)
        self.assertNotIn(first, self.w.code_dirs())                  # its job is gone: pruned, marker cleared
        self.assertEqual(list(inuse.iterdir()), [])
        self.assertEqual(len(self.w.code_dirs()), 3)

    def test_a_dataless_source_keeps_the_old_code(self):
        self.assertEqual(self.w.run("run_job.sh").returncode, 0)
        before = os.readlink(str(self.w.ls / "code"))
        (self.w.pkg / "dummy.py").write_text("# changed\n")
        self.w.reset_calls()
        # one of the owner's helpers when the private folder is here (as before the split), else one of the package's files
        evicted = Path(sorted(_owner.deploy_sources())[-1]).name if _owner.HAVE else "registry.py"
        r = self.w.run("run_job.sh", _HAYFIND_FAKE_DATALESS=evicted)
        self.assertIn("still dataless", r.stderr)
        self.assertEqual(os.readlink(str(self.w.ls / "code")), before)
        self.assertEqual((self.w.ls / "code" / "hayfind" / "dummy.py").read_text(), "# v1\n")
        self.assertTrue(any(c[:2] == ["collect", "--incremental"] for c in self.w.calls()))     # the job ran anyway
        self.assertTrue(any(a["subject"] == PREFIX + "deploy failed" for a in self.w.alerts()))

    def test_manual_run_is_consumed_and_verify_passes_verify_access(self):
        (self.w.ls / "run").mkdir(mode=0o700)
        (self.w.ls / "run" / "manual-run").write_text("verify\n")
        r = self.w.run("run_job.sh", HAYFIND_FAKE_NOW="20:00")
        self.assertEqual(r.returncode, 0, r.stderr + self.w.job_log())
        self.assertFalse((self.w.ls / "run" / "manual-run").exists())
        self.assertIn(["collect", "--incremental", "--verify-access"], self.w.calls())

    def test_battery_and_gpu_are_deferred_not_failed(self):
        r = self.w.run("run_job.sh", STUB_EMBED_RC=76)
        self.assertEqual(r.returncode, 0)
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["deferred_battery"], s["stats"]["embed_exit"]), (1, 1, 76))
        self.assertIn("deferred: battery", self.w.job_log())
        r = self.w.run("run_job.sh", STUB_EMBED_RC=5)
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["deferred_gpu"]), (1, 1))

    def test_daily_steps_wait_for_ac(self):
        r = self.w.run("run_job.sh", HAYFIND_FAKE_BATTERY=1)
        s = self.w.runs()[-1]
        self.assertEqual(s["stats"]["deferred_battery"], 1)
        self.assertFalse(any("hayfind-run replay" in l for l in self.w.venv_calls()))
        self.assertFalse((self.w.ls / "jobmeta.json").exists() and
                         "daily_day" in json.loads((self.w.ls / "jobmeta.json").read_text()))

    def test_a_collect_failure_stops_the_run_and_alerts(self):
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=1)
        self.assertEqual(r.returncode, 1)
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["steps_failed"]), (0, 1))
        self.assertEqual(self.w.venv_calls(), [])
        self.assertTrue(any(a["subject"] == PREFIX + "index job failed" and "collect(exit 1)" in a["body"]
                            for a in self.w.alerts()))

    def test_collects_6_goes_on_to_pages_embed_and_the_later_steps(self):
        """collect exits 6 when its only failure is a source it skipped (denied, or missing where that fails the
        run) and it alerted itself: the job counts the step done and runs every later step of the tick; the run is
        ok and "index job failed" isn't sent."""
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=6)
        self.assertEqual(r.returncode, 0, r.stderr + self.w.job_log())
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["steps_failed"]), (1, 0))
        calls, v = self.w.calls(), self.w.venv_calls()
        self.assertIn(["pages", "fetch", "--new", "--max", "60", "--retry"], calls)
        self.assertIn(["collect", "--source", "page"], calls)
        self.assertIn(["gc"], calls)
        self.assertTrue(any(l.endswith("hayfind-run embed run --model main --incremental --wait-gpu 20 --max-minutes 60")
                            for l in v), v)
        log = self.w.job_log()
        self.assertIn("step collect: exit 6\n", log)
        self.assertIn("] collect: skipped the sources it couldn't read (alerted); the run goes on\n", log)
        self.assertLess(log.index("step collect: exit 6"), log.index("collect: skipped the sources"))
        self.assertNotIn("FAILED: collect", log)
        self.assertNotIn("collect failed: the run stops here", log)
        self.assertFalse(any(a["subject"] == PREFIX + "index job failed" for a in self.w.alerts()), self.w.alerts())

    def test_a_6_from_the_page_collect_is_a_failed_step(self):
        """Only step 2's collect maps 6: from `collect --source page` (or any other step) it is a failed step,
        and the run goes on to the embed and alerts."""
        r = self.w.run("run_job.sh", STUB_COLLECT_PAGE_RC=6)
        self.assertEqual(r.returncode, 1, r.stderr + self.w.job_log())
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["steps_failed"]), (0, 1))
        log = self.w.job_log()
        self.assertIn("FAILED: collect-pages exit 6", log)
        self.assertNotIn("collect: skipped the sources", log)
        self.assertTrue(any(l.endswith("hayfind-run embed run --model main --incremental --wait-gpu 20 --max-minutes 60")
                            for l in self.w.venv_calls()), self.w.venv_calls())
        self.assertTrue(any(a["subject"] == PREFIX + "index job failed" and "collect-pages(exit 6)" in a["body"]
                            for a in self.w.alerts()), self.w.alerts())

    def test_the_jobs_collect_names_the_jobs_run(self):
        """The job exports its run id as _HAYFIND_JOB_RUN once it has one, so the collect it starts carries the
        same id the job's runs row has."""
        r = self.w.run("run_job.sh")
        self.assertEqual(r.returncode, 0, r.stderr + self.w.job_log())
        rows = [json.loads(l) for l in (self.w.ls / "runs.jsonl").read_text().splitlines()]
        run_id = rows[-1][rows[-1].index("--run-id") + 1]
        self.assertRegex(run_id, r"^job-[0-9]{8}-[0-9]{6}$")
        calls = [json.loads(l) for l in (self.w.ls / "calls.jsonl").read_text().splitlines()]
        step2 = [c for c in calls if c["argv"][:2] == ["collect", "--incremental"]]
        self.assertEqual(len(step2), 1, calls)
        self.assertEqual(step2[0]["job_run"], run_id)

    def test_the_page_collect_carries_the_jobs_run_too(self):
        """The job exports its run id once, before any step, over whatever the caller's environment held, so
        step 2's collect and step 3's `collect --source page` both carry the id the job's runs row has."""
        r = self.w.run("run_job.sh", _HAYFIND_JOB_RUN="job-20000101-000000")
        self.assertEqual(r.returncode, 0, r.stderr + self.w.job_log())
        rows = [json.loads(l) for l in (self.w.ls / "runs.jsonl").read_text().splitlines()]
        run_id = rows[-1][rows[-1].index("--run-id") + 1]
        self.assertNotEqual(run_id, "job-20000101-000000")
        calls = [json.loads(l) for l in (self.w.ls / "calls.jsonl").read_text().splitlines()]
        page = [c for c in calls if c["argv"] == ["collect", "--source", "page"]]
        self.assertEqual(len(page), 1, calls)
        self.assertEqual({c["job_run"] for c in calls if c["argv"][:1] == ["collect"]}, {run_id})

    def test_collects_6_on_a_tick_with_no_scheduler_answer_goes_on(self):
        """With no usable answer from the scheduler the tick runs collect and pages only, and fails for the
        scheduler. A 6 from collect there still lets pages and the page collect run, and the alert names the
        scheduler, not collect."""
        (self.w.pkg / "scheduler.py").unlink()                           # a deploy from before the scheduler
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=6)
        log = self.w.job_log()
        self.assertEqual(r.returncode, 1, r.stderr + log)
        self.assertIn("step collect: exit 6\n", log)
        self.assertIn("] collect: skipped the sources it couldn't read (alerted); the run goes on\n", log)
        self.assertNotIn("collect failed: the run stops here", log)
        calls = self.w.calls()
        self.assertIn(["pages", "fetch", "--new", "--max", "60", "--retry"], calls)
        self.assertIn(["collect", "--source", "page"], calls)
        self.assertEqual(self.w.venv_calls(), [])
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["reason"], s["stats"]["steps_failed"]), (0, "scheduler_error", 1))
        failed = [a["body"] for a in self.w.alerts() if a["subject"] == PREFIX + "index job failed"]
        self.assertTrue(failed and "scheduler(exit" in failed[-1] and "collect(exit" not in failed[-1], failed)

    def test_collects_6_on_a_yield_tick_goes_on(self):
        """On a tick that yields the GPU to a search, a 6 from collect still lets the steps without the GPU run;
        the embed is deferred, and the run is ok."""
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=6, HAYFIND_FAKE_SEARCH="1")
        log = self.w.job_log()
        self.assertEqual(r.returncode, 0, r.stderr + log)
        self.assertIn("] collect: skipped the sources it couldn't read (alerted); the run goes on\n", log)
        self.assertIn(["collect", "--source", "page"], self.w.calls())
        self.assertEqual(self.w.venv_calls(), [])
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["mode"], s["stats"]["steps_failed"], s["stats"]["deferred_gpu"]),
                         (1, "yield", 0, 1))
        self.assertFalse(any(a["subject"] == PREFIX + "index job failed" for a in self.w.alerts()), self.w.alerts())

    def test_collects_6_on_a_verify_run_goes_on(self):
        """A `verify` manual run passes --verify-access to collect; a 6 from that collect goes on as a
        scheduled tick's does."""
        (self.w.ls / "run").mkdir(mode=0o700)
        (self.w.ls / "run" / "manual-run").write_text("verify\n")
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=6, HAYFIND_FAKE_NOW="20:00")
        log = self.w.job_log()
        self.assertEqual(r.returncode, 0, r.stderr + log)
        calls = self.w.calls()
        self.assertIn(["collect", "--incremental", "--verify-access"], calls)
        self.assertIn("] collect: skipped the sources it couldn't read (alerted); the run goes on\n", log)
        self.assertIn(["collect", "--source", "page"], calls)
        v = self.w.venv_calls()
        self.assertTrue(any("hayfind-run embed run --model main " in l for l in v), v)
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["steps_failed"]), (1, 0))

    def test_a_refused_root_is_a_failure_not_gpu_busy(self):
        """collect exits 5 when the guard refuses a root (a browser-profile marker or credential store under a
        source). That is no GPU wait: the run fails and alerts. So does a page-only
        collect or a pages step that exits 5."""
        r = self.w.run("run_job.sh", STUB_COLLECT_RC=5)
        self.assertEqual(r.returncode, 1)
        s = self.w.runs()[-1]
        self.assertEqual((s["ok"], s["stats"]["steps_failed"], s["stats"]["deferred_gpu"]), (0, 1, 0))
        self.assertNotIn("deferred: GPU busy (collect)", self.w.job_log())
        self.assertEqual(self.w.venv_calls(), [])
        self.assertTrue(any("collect(exit 5)" in a["body"] for a in self.w.alerts()))
        for var, step in (("STUB_COLLECT_PAGE_RC", "collect-pages"), ("STUB_PAGES_RC", "pages")):
            self.w.reset_calls()
            r = self.w.run("run_job.sh", **{var: "5"})
            s = self.w.runs()[-1]
            self.assertEqual((r.returncode, s["ok"], s["stats"]["deferred_gpu"]), (1, 0, 0), step)
            self.assertIn("FAILED: %s exit 5" % step, self.w.job_log())

    def test_one_instance_at_a_time(self):
        (self.w.ls / "run").mkdir(mode=0o700)
        holder = subprocess.Popen(["/usr/bin/lockf", "-k", str(self.w.ls / "run" / "job.lock"), "/bin/sleep", "10"])
        try:
            time.sleep(0.5)
            r = self.w.run("run_job.sh")
            self.assertEqual(r.returncode, 0)
            self.assertIn("another run holds", r.stderr)
            self.assertEqual(self.w.calls(), [])
        finally:
            holder.kill()
            holder.wait()

    def test_apple_raw_flag_copies_the_stores_in_bash(self):
        """The /bin/cp fallback: with state/apple-raw present, bash copies the stores (and -wal/-shm)
        into stores/raw/ and collect runs with HAYFIND_APPLE_RAW=1; without it, nothing is copied."""
        notes = self.w.root / "gc" / "notes" / "NoteStore.sqlite"
        rem = self.w.root / "gc" / "rem"
        for p, data in ((notes, "notes"), (Path(str(notes) + "-wal"), "wal"), (rem / "Data-A.sqlite", "rem"),
                        (rem / "Other.sqlite", "not a store")):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(data)
        env = {"HAYFIND_NOTES_DB": str(notes), "HAYFIND_REM_DIR": str(rem)}
        self.assertEqual(self.w.run("run_job.sh", **env).returncode, 0)
        raw = self.w.ls / "stores" / "raw"
        self.assertFalse(raw.exists())
        first = [json.loads(l) for l in (self.w.ls / "calls.jsonl").read_text().splitlines()]
        self.assertTrue(all(c["raw"] is None for c in first if c["argv"][:1] == ["collect"]))
        self.w.reset_calls()
        (self.w.ls / "state").mkdir(mode=0o700, exist_ok=True)
        (self.w.ls / "state" / "apple-raw").write_text("on\n")
        r = self.w.run("run_job.sh", **env)
        self.assertEqual(r.returncode, 0, r.stderr + self.w.job_log())
        self.assertEqual(sorted(os.listdir(str(raw))), ["Data-A.sqlite", "NoteStore.sqlite", "NoteStore.sqlite-wal"])
        self.assertEqual((raw / "NoteStore.sqlite-wal").read_text(), "wal")
        calls = [json.loads(l) for l in (self.w.ls / "calls.jsonl").read_text().splitlines()]
        self.assertTrue(any(c["argv"][:2] == ["collect", "--incremental"] and c["raw"] == "1" for c in calls), calls)
        self.assertIn("apple-raw: stores copied by bash", self.w.job_log())

    def test_deploy_refuses_without_the_state_folder(self):
        shutil.rmtree(str(self.w.ls))
        r = self.w.run("deploy.sh")
        self.assertEqual(r.returncode, 1)
        self.assertIn("hayfind setup", r.stderr)
        self.assertFalse(self.w.ls.exists())


class TestBuildFull(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        self.assertEqual(self.w.run("deploy.sh").returncode, 0)

    def test_loops_on_75_76_5_and_ends_on_0(self):
        (self.w.ls / "embed-seq.txt").write_text("75\n76\n5\n0\n")
        r = subprocess.run(["/bin/bash", str(self.w.ls / "code" / "hayfind" / "libexec" / "build_full.sh"), "main"],
                           env=self.w.env(),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.w.venv_calls()), 4)
        self.assertTrue(all("--model main --full --wait-gpu 0" in l for l in self.w.venv_calls()))
        self.assertEqual([c for c in self.w.calls()], [["gpu", "wait-free"], ["wait-ac"], ["gpu", "wait-free"]])

    def test_other_exits_end_the_job(self):
        (self.w.ls / "embed-seq.txt").write_text("3\n")
        r = subprocess.run(["/bin/bash", str(self.w.ls / "code" / "hayfind" / "libexec" / "build_full.sh"),
                            "challenger"], env=self.w.env(),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 3)


class TestFreshness(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def index_with_run(self, hours_ago):
        db = sqlite3.connect(str(self.w.ls / "index.db"))
        db.execute("CREATE TABLE runs(run_id TEXT PRIMARY KEY, kind TEXT NOT NULL, started TEXT NOT NULL, ended TEXT, "
                   "ok INTEGER, stats TEXT)")
        t = datetime.now(zone()) - timedelta(hours=hours_ago)
        db.execute("INSERT INTO runs VALUES ('j', 'job', ?, NULL, 1, '{}')", (t.isoformat(timespec="seconds"),))
        db.commit()
        db.close()

    def subjects(self):
        return [a["subject"] for a in self.w.alerts()]

    def test_fresh(self):
        self.index_with_run(2)
        r = self.w.run("freshness_check.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "fresh")
        self.assertEqual(self.w.alerts(), [])

    def test_stale_run_unloaded_agent_and_missing_weights_alert(self):
        self.index_with_run(31)
        snap = self.w.hf / "models--codefuse-ai--F2LLM-v2-4B" / "snapshots" / PINS[1][1]
        (snap / "model.safetensors").write_text("")                       # an empty weight file
        r = self.w.run("freshness_check.sh", STUB_LAUNCHCTL_RC=1)
        self.assertEqual(r.returncode, 1)
        subs = self.subjects()
        self.assertIn(PREFIX + "index job stale", subs)
        self.assertIn(PREFIX + "index agent not loaded", subs)
        self.assertIn(PREFIX + "model weights missing", subs)
        body = [a["body"] for a in self.w.alerts() if a["subject"].endswith("weights missing")][0]
        self.assertIn("F2LLM-v2-4B", body)
        self.assertNotIn("Nemotron-3-Embed-8B", body)

    def test_state_folder_gone(self):
        shutil.rmtree(str(self.w.ls))
        r = self.w.run("freshness_check.sh")
        self.assertEqual(r.returncode, 1)
        p = self.w.home / "Library" / "Logs" / "hayfind" / "alerts-dry.jsonl"
        self.assertIn("state folder gone", p.read_text())
        self.assertFalse(self.w.ls.exists())

    def test_job_mode_checks_the_other_agents_and_never_fails(self):
        r = self.w.run("freshness_check.sh", "--job", STUB_LAUNCHCTL_RC=1)
        self.assertEqual(r.returncode, 0)
        subs = self.subjects()
        self.assertIn(PREFIX + "freshness agent not loaded", subs)
        self.assertIn(PREFIX + "server agent not loaded", subs)

    def test_pins_match_the_models_module(self):
        text = (LIBEXEC / "freshness_check.sh").read_text()
        for repo, rev in PINS:
            self.assertIn("%s %s" % (repo, rev), text)
        try:
            from hayfind import models as M
        except Exception:                               # noqa: BLE001
            self.skipTest("models isn't importable here")
        rows = [M.MODELS[M.MAIN], M.MODELS[M.CHALLENGER], M.RERANKERS[M.RERANK]]
        self.assertEqual([(r["id"], r["rev"]) for r in rows], list(PINS))


@_owner.needs_owner
class TestInstall(_owner.cases("Install"), unittest.TestCase):
    """The earlier installer of the private folder (legacy/install.sh), in the world's libexec. Its tests come from
    that folder too (_owner.cases)."""


@_owner.needs_owner
class TestPlists(_owner.cases("Plists"), unittest.TestCase):
    """The old engine's launchd jobs in the owner's private folder, checked against the owner's paths (_owner.cases)."""

# ------------------------------------------------------------------ the selftest runner

class TestSelftest(unittest.TestCase):
    def engine(self, files):
        """A code root as deploy makes it: test files in tests/, the rest in hayfind/."""
        d = Path(tempfile.mkdtemp(prefix="ls-e-eng-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(d), True)
        for sub in ("hayfind", "tests"):
            (d / sub).mkdir()
        for n, t in files.items():
            (d / ("tests" if n.startswith("test_") else "hayfind") / n).write_text(textwrap.dedent(t))
        return d

    OK = '''
        import os, unittest
        class T(unittest.TestCase):
            def test_env(self):
                self.assertTrue(os.environ["HAYFIND_HOME"].startswith("/tmp/ls-st-"))
                self.assertEqual(os.environ["HAYFIND_FAKE_MODELS"], "1")
                self.assertEqual(os.environ["HAYFIND_DRY_MAIL"], "1")
                self.assertTrue(os.path.isdir(os.environ["HAYFIND_HOME"]))
        '''

    def test_passes_and_fails(self):
        d = self.engine({"test_s_ok.py": self.OK, "mod.py": "x = 1\n"})
        rc, out, _ = run_cli(["selftest", "--quick", "--engine", str(d)])
        self.assertEqual(rc, 0, out)
        self.assertIn("selftest: PASSED", out)
        self.assertFalse(list(d.rglob("__pycache__")))                # nothing written beside the modules
        d = self.engine({"test_s_ok.py": self.OK, "test_s_bad.py": "import unittest\nclass T(unittest.TestCase):\n"
                         "    def test_x(self):\n        self.fail('boom')\n"})
        rc, out, _ = run_cli(["selftest", "--quick", "--engine", str(d)])
        self.assertEqual(rc, 1)
        self.assertIn("✗ test_s_bad.py", out)

    def test_py_compile_catches_3_10_syntax(self):
        d = self.engine({"newer.py": "match 1:\n    case 1:\n        pass\n"})
        rc, out, _ = run_cli(["selftest", "--quick", "--engine", str(d)])
        self.assertEqual(rc, 1)
        self.assertIn("✗ py_compile", out)

    def test_venv_tests_need_the_venv(self):
        d = self.engine({"test_v_x.py": self.OK})
        with mock.patch.dict(os.environ, {"HAYFIND_VENV_PYTHON": "/nonexistent/python"}):
            rc, out, _ = run_cli(["selftest", "--engine", str(d)])
        self.assertEqual(rc, 1)
        self.assertIn("no venv", out)


if __name__ == "__main__":
    unittest.main()
