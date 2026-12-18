"""_history_checks.py: search history, the owner's initiator and the search log's initiator check, which
test_s_history (/usr/bin/python3) and test_v_history (the venv) both run, each on its own interpreter.

What they hold the code to:
  * `history` lists the newest searches in the log, newest first, `--limit N` of them (20 by default, 1 to 1000),
    each with what it showed and its outcomes; the text form is one line per search; an empty log says so (exit
    1), and --json carries the owner's initiator even then;
  * the command line asks the server and never opens log.db itself; the server answers `history` to the owner
    alone (`forbidden` for any other uid, or one it can't read) and refuses a limit out of range;
  * the owner's initiator is the profile's log.owner_initiator, "owner" when the profile names none (or names one
    of the other two initiators): a stranger's searches are logged under the neutral name, and its report
    groups them under it;
  * a log.db made now has no CHECK on the initiator; record_search checks it in code and writes nothing for an
    initiator it refuses;
  * a log.db made before (schema 1, with the CHECK listing the owner's name, "claude" and "unknown") keeps its
    CHECK and takes the new code's inserts: the owner's, through record_search and through the server's search;
    a log whose CHECK lists another owner than the profile's refuses the owner's insert with the profile key to
    change, and still takes the others;
  * `--initiator owner` is always the profile's owner, logged under the owner's name, while --initiator's choices
    (what help and the golden show) stay the owner's name and "claude"; a search naming no initiator is the owner's
    when one of the profile's log.owner_askers asked (["cli"] by default), else "unknown";
  * the report's caveat names the profile's own models and the pair sides that method favours, and its mailed
    verdicts say a pair the profile can't run is off;
  * the report PDF names the profile's models, shows only the setups it runs and says an off pair is off, and its
    caveat follows the same rule as the text report's; the mail names commands that exist and no install's paths.
Every search and document here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

from _harness import HERE, SRC, require_temp_home  # noqa: E402

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-hi-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
os.environ.pop("HAYFIND_FAKE_PEER_UID", None)
require_temp_home("_history_checks")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

import argparse                            # noqa: E402
import zlib                                # noqa: E402

from hayfind import cli                    # noqa: E402
from hayfind import cmd_history            # noqa: E402
from hayfind import cmd_search             # noqa: E402
from hayfind import config                 # noqa: E402
from hayfind import client    # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import report                 # noqa: E402
from hayfind import report_pdf             # noqa: E402
from hayfind import searchlog    # noqa: E402
from hayfind import server                 # noqa: E402
from _inproc_server import inproc_server   # noqa: E402

OWNER = os.geteuid()
OTHER = OWNER + 4242
SESSION = "eeeeeeee-3333-4333-8333-333333333333"
PLAN = "file:yard/shed.md"
T0 = "2026-06-01T09:00:00+00:00"
OWNER_INIT = searchlog.OWNER_INITIATOR


def wipe_home():
    for p in C.HOME.iterdir():
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(str(p))
        else:
            p.unlink()


def add_doc(db, doc_id, title, text, path):
    now = C.now_iso()
    db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key, "
               "state, first_seen, last_seen, n_chunks, extra) VALUES (?,'file',?,'2026-05-10',?,'2026-05-10',?,?,"
               "'k','live',?,?,1,'{}')", (doc_id, title, "2026-05-10T10:00:00+00:00", path, C.sha256_text(doc_id),
                                         now, now))
    cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,0,'2026-05-10',NULL,?,?)",
                     (doc_id, text, C.sha256_text(text)))
    db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(text)))


def build_index():
    db = C.open_index()
    add_doc(db, PLAN, "shed.md", "File: yard/shed.md › Plan\nThe heron lantern hangs behind the violet shed.",
            "yard/shed.md")
    C.meta_set(db, "index_gen", "3")
    db.commit()
    db.close()


def log_search(i, initiator=None, session=None, asker="cli", query=None, shown=(PLAN,), mode="full", db=None):
    return searchlog.record_search({
        "ts": "2026-06-01T09:%02d:00+00:00" % i, "asker": asker, "initiator": initiator or OWNER_INIT,
        "session_id": session, "query": query or "invented question %d" % i, "mode": mode, "mode_used": mode,
        "scope": C.Scope(), "k": 8, "qvec": None, "vec_top": [[PLAN, 0, 0.5]], "shown": list(shown),
        "timings": {"total_ms": 5}, "notes": ["a note %d" % i]}, db=db)


def run_cli(args, env=None):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env or {}, clear=False):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = cli.main(list(args))
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 2
    return rc, out.getvalue(), err.getvalue()


def clean_env(**extra):
    e = {"CLAUDE_CODE_SESSION_ID": "", "HAYFIND_ASKER": ""}
    e.update(extra)
    return e


def log_ddl(path):
    db = sqlite3.connect(str(path))
    try:
        return db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='searches'").fetchone()[0]
    finally:
        db.close()


def schema_v1(owner):
    """The search log's schema as version 1 wrote it: the same tables, with the initiator CHECK listing the owner's
    name, "claude" and "unknown"."""
    plain = "initiator   TEXT NOT NULL,"
    if searchlog.SCHEMA.count(plain) != 1:
        raise AssertionError("the log schema's initiator column changed; this fixture needs the new text")
    return searchlog.SCHEMA.replace(plain, "initiator   TEXT NOT NULL CHECK(initiator IN (%s)),"
                                 % ",".join("'%s'" % i for i in (owner, "claude", "unknown")))


def make_v1_log(owner):
    """A log.db as version 1 made it, in the state home: its CHECK lists `owner`."""
    if C.P.log_db.exists():
        C.P.log_db.unlink()
    db = sqlite3.connect(str(C.P.log_db))
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("BEGIN IMMEDIATE;" + schema_v1(owner) +
                         "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', '1');COMMIT;")
    finally:
        db.close()


def logged_initiators():
    db = sqlite3.connect("file:%s?mode=ro" % C.P.log_db, uri=True)
    try:
        return [r[0] for r in db.execute("SELECT initiator FROM searches ORDER BY search_id")]
    finally:
        db.close()


class _Base(object):
    def setUp(self):
        wipe_home()
        for v in ("CLAUDE_CODE_SESSION_ID", "HAYFIND_ASKER", "HAYFIND_FAKE_PEER_UID"):
            os.environ.pop(v, None)
        self.srv = server.Server("bind", None, None, 600, 5, 0, 0)

    def ask(self, req, peer=OWNER):
        """One request through dispatch, as JSON both ways (what the socket carries)."""
        return json.loads(json.dumps(self.srv.dispatch(json.loads(json.dumps(req)), peer), ensure_ascii=False))

    def history(self, *args):
        with inproc_server():
            return run_cli(["history"] + list(args), clean_env())

# ------------------------------------------------------------------ history


class HistoryChecks(_Base):
    def test_history_lists_the_newest_n_newest_first(self):
        for i in range(1, 13):
            log_search(i)
        rc, out, err = self.history("--limit", "5", "--json")
        self.assertEqual(rc, 0, err)
        got = json.loads(out)
        self.assertEqual([s["search_id"] for s in got["searches"]], [12, 11, 10, 9, 8])
        self.assertEqual(got["owner_initiator"], OWNER_INIT)
        first = got["searches"][0]
        self.assertEqual((first["query"], first["initiator"], first["asker"], first["mode"], first["k"]),
                         ("invented question 12", OWNER_INIT, "cli", "full", 8))
        self.assertEqual((first["shown"], first["notes"], first["outcomes"]), ([PLAN], ["a note 12"], []))
        for hidden in ("qvec", "vec_top", "rr_top", "timings", "embed_model"):
            self.assertNotIn(hidden, first)
        self.assertEqual(first["scope"], {"paths": [], "first_root": None})   # of the scope, only the --in folders and the first root they were read against
        rc, out, err = self.history("--limit", "5")
        self.assertEqual(rc, 0, err)
        lines = out.splitlines()
        self.assertEqual(len(lines), 5)
        self.assertEqual([l.split()[0] for l in lines], ["#12", "#11", "#10", "#9", "#8"])
        self.assertTrue(lines[0].endswith("invented question 12"), lines[0])

    def test_the_in_folders_of_a_real_search_show_in_history_as_pasteable_folders(self):
        build_index()
        first = str(C.FIRST_ROOT)
        later = "/x/other root"
        folders = [first + "/yard", later, first]            # absolute, as the command line sends them
        with mock.patch.object(C, "ROOT_PATHS", (C.FIRST_ROOT, Path(later))):
            for sent in (folders, []):
                r = self.ask({"v": 1, "op": "search", "mode": "exact", "query": "heron lantern", "k": 3, "asker": "cli",
                              "initiator": OWNER_INIT, "scope": {"sources": ["file"], "paths": sent}})
                self.assertEqual((r["ok"], r["paths"]), (True, sent), r)
        rc, out, err = self.history("--json")
        self.assertEqual(rc, 0, err)
        rows = json.loads(out)["searches"]
        self.assertEqual([s["scope"]["paths"] for s in rows], [[], folders])
        rc, out, err = self.history()
        lines = {l.split()[0]: l for l in out.splitlines()}
        self.assertTrue(lines["#1"].endswith("heron lantern  --in %s/yard  --in '/x/other root'  --in %s"
                                             % (first, first)), lines["#1"])
        self.assertNotIn("--in", lines["#2"])

    def test_the_default_limit_is_twenty(self):
        for i in range(1, 26):
            log_search(i)
        rc, out, err = self.history("--json")
        self.assertEqual(rc, 0, err)
        ids = [s["search_id"] for s in json.loads(out)["searches"]]
        self.assertEqual(ids, list(range(25, 5, -1)))
        self.assertEqual((cmd_history.DEFAULT_LIMIT, cmd_history.MAX_LIMIT),
                         (searchlog.HISTORY_DEFAULT, searchlog.HISTORY_MAX))

    def test_outcomes_and_who_asked_show(self):
        a = log_search(1, initiator="claude", session=SESSION, asker="claude-session")
        log_search(2, session=SESSION, asker="claude-session")       # close enough to re-ask search 1: inferred
        c = log_search(3, query="the violet shed lantern", mode="fast")
        searchlog.mark(c, "used", ["1"], by="cli")
        searchlog.mark(c, "not-it", found=PLAN, by="cli")
        rc, out, err = self.history("--json")
        self.assertEqual(rc, 0, err)
        rows = {s["search_id"]: s for s in json.loads(out)["searches"]}
        self.assertEqual([o["outcome"] for o in rows[c]["outcomes"]], ["used", "not_it"])
        self.assertEqual(rows[c]["outcomes"][0]["ranks"], [1])
        self.assertEqual(rows[a]["initiator"], "claude")
        self.assertEqual([(o["outcome"], o["inferred"]) for o in rows[a]["outcomes"]], [("reworded", True)])
        rc, out, err = self.history()
        lines = {l.split()[0]: l for l in out.splitlines()}
        self.assertIn("not-it #1", lines["#%d" % c])
        self.assertIn("used #1", lines["#%d" % c])
        self.assertIn("claude via claude-session", lines["#%d" % a])
        self.assertIn("reworded (inferred)", lines["#%d" % a])
        self.assertIn(OWNER_INIT, lines["#%d" % c])

    def test_an_empty_log_says_so(self):
        rc, out, err = self.history()
        self.assertEqual((rc, out.strip()), (1, "no searches in the log yet"))
        self.assertFalse(C.P.log_db.exists(), "history makes no log")
        rc, out, err = self.history("--json")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out), {"owner_initiator": OWNER_INIT, "searches": []})

    def test_a_limit_out_of_range_is_refused(self):
        log_search(1)
        for bad in ("0", "1001", "-3"):
            rc, out, err = self.history("--limit", bad)
            self.assertEqual(rc, 2, bad)
            self.assertIn("--limit takes 1 to 1000", err)
        for bad in (0, 1001, "5", True, None, 2.0):
            r = self.ask({"v": 1, "op": "history", "limit": bad})
            self.assertEqual((r["ok"], r["error"]), (False, "bad-request"), bad)
        self.assertEqual(len(self.ask({"v": 1, "op": "history"})["searches"]), 1)

    def test_history_is_the_owners_alone(self):
        log_search(1)
        self.assertIn("history", server.OWNER_ONLY)
        for peer in (OTHER, None):
            self.assertEqual(self.ask({"v": 1, "op": "history", "limit": 5}, peer),
                             {"ok": False, "error": "forbidden", "op": "history"}, peer)
        r = self.ask({"v": 1, "op": "history", "limit": 5})
        self.assertEqual((r["ok"], [s["search_id"] for s in r["searches"]]), (True, [1]))

    def test_the_command_line_never_opens_the_log(self):
        log_search(1)
        answer = {"ok": True, "owner_initiator": OWNER_INIT, "searches": searchlog.recent(5)}
        calls = []

        def request(op, **kw):
            calls.append(dict(kw, op=op))
            return answer

        def refuse(*a, **k):
            raise AssertionError("the command line opened log.db")
        with mock.patch.object(client, "request", request), mock.patch.object(searchlog, "open_log", refuse):
            rc, out, err = run_cli(["history", "--limit", "7", "--json"], clean_env())
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls, [{"op": "history", "limit": 7}])
        self.assertEqual(json.loads(out)["searches"][0]["search_id"], 1)

    def test_without_a_state_folder_it_says_setup(self):
        with mock.patch.object(C, "HOME", C.HOME / "missing"):
            rc, out, err = run_cli(["history"], clean_env())
        self.assertEqual(rc, 3)
        self.assertIn("hayfind setup", err)

    def test_a_server_failure_is_exit_4(self):
        with mock.patch.object(client, "request", return_value={"ok": False, "error": "internal",
                                                                    "detail": "boom"}):
            rc, out, err = run_cli(["history"], clean_env())
        self.assertEqual(rc, 4)
        self.assertIn("internal: boom", err)

# ------------------------------------------------------------------ the owner's initiator and the log's check


class InitiatorChecks(_Base):
    def test_the_owner_initiator_comes_from_the_profile(self):
        self.assertEqual(OWNER_INIT, C.SETTINGS["log.owner_initiator"])
        self.assertEqual(searchlog.INITIATORS, (OWNER_INIT, "claude", "unknown"))
        self.assertEqual(searchlog.DEFAULT_OWNER_INITIATOR, "owner")
        self.assertEqual(searchlog._owner_initiator({}), "owner")
        self.assertEqual(searchlog._owner_initiator({"log.owner_initiator": "tester"}), "tester")
        for reserved in ("claude", "unknown", "", None, 7):
            self.assertEqual(searchlog._owner_initiator({"log.owner_initiator": reserved}), "owner", reserved)

    def test_a_new_log_has_no_initiator_check(self):
        log_search(1)
        self.assertNotIn("CHECK(initiator", log_ddl(C.P.log_db))
        db = searchlog.open_log()
        try:
            self.assertIsNone(searchlog.log_initiators(db))
        finally:
            db.close()
        for ini in searchlog.INITIATORS:
            log_search(2, initiator=ini)
        with self.assertRaises(searchlog.InitiatorError):
            log_search(3, initiator="someone-else")
        self.assertEqual(logged_initiators(), [OWNER_INIT] + list(searchlog.INITIATORS))
        # The column itself takes anything now: the code is the check.
        db = sqlite3.connect(str(C.P.log_db))
        try:
            with db:
                db.execute("INSERT INTO searches(ts, asker, initiator, query, mode, mode_used, scope, k, vec_top, "
                           "shown) VALUES ('x', 'cli', 'someone-else', 'q', 'full', 'full', '{}', 8, '[]', '[]')")
        finally:
            db.close()

    def test_a_v1_log_keeps_its_check_and_takes_the_owners_insert(self):
        make_v1_log(OWNER_INIT)
        before = log_ddl(C.P.log_db)
        self.assertIn("CHECK(initiator IN ('%s','claude','unknown'))" % OWNER_INIT, before)
        sid = log_search(1)
        log_search(2, initiator="claude", session=SESSION, asker="claude-session")
        self.assertEqual(logged_initiators(), [OWNER_INIT, "claude"])
        self.assertEqual(log_ddl(C.P.log_db), before, "the old log keeps its schema, CHECK and all")
        db = searchlog.open_log()
        try:
            self.assertEqual(searchlog.log_initiators(db), (OWNER_INIT, "claude", "unknown"))
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone(), ("2",))
            with self.assertRaises(sqlite3.IntegrityError):            # the CHECK still holds
                with db:
                    db.execute("INSERT INTO searches(ts, asker, initiator, query, mode, mode_used, scope, k, vec_top, "
                               "shown) VALUES ('x','cli','someone-else','q','full','full','{}',8,'[]','[]')")
        finally:
            db.close()
        self.assertEqual(searchlog.mark(sid, "used", ["1"], by="cli")["outcome"], "used")

    def test_a_v1_log_takes_the_owners_search_through_the_server(self):
        build_index()
        make_v1_log(OWNER_INIT)
        with inproc_server():
            rc, out, err = run_cli(["search", '"violet shed"', "--exact", "--json"], clean_env())
        self.assertEqual(rc, 0, err)
        resp = json.loads(out)
        self.assertIsNotNone(resp["search_id"], resp.get("notes"))
        self.assertEqual(logged_initiators(), [OWNER_INIT])
        self.assertIn("CHECK(initiator", log_ddl(C.P.log_db))

    def test_a_v1_log_of_another_owner_names_the_profile_key(self):
        make_v1_log("former")
        if OWNER_INIT == "former":
            self.skipTest("the profile's owner is the fixture's")
        with self.assertRaises(searchlog.InitiatorError) as cm:
            log_search(1)
        self.assertIn("log.owner_initiator", str(cm.exception))
        self.assertEqual(logged_initiators(), [])
        log_search(2, initiator="claude")
        log_search(3, initiator="unknown")
        self.assertEqual(logged_initiators(), ["claude", "unknown"])
        build_index()
        with inproc_server():                 # the server still answers, unlogged, and says why
            rc, out, err = run_cli(["search", '"violet shed"', "--exact", "--json"], clean_env())
        self.assertEqual(rc, 0, err)
        resp = json.loads(out)
        self.assertIsNone(resp["search_id"])
        self.assertIn("not logged: InitiatorError", resp["notes"])

    def test_owner_is_always_the_profiles_owner(self):
        build_index()
        with inproc_server():
            rc, out, err = run_cli(["search", '"violet shed"', "--exact", "--json", "--initiator", "owner"],
                                   clean_env(CLAUDE_CODE_SESSION_ID=SESSION))
            self.assertEqual(rc, 0, err)
            self.assertNotIn("logged as initiator 'unknown'", err)
            rc, out, err = run_cli(["search", '"violet shed"', "--exact", "--initiator", "nobody"], clean_env())
        self.assertEqual(rc, 2)
        self.assertIn("invalid choice", err)
        self.assertEqual(logged_initiators(), [OWNER_INIT])

    def test_the_help_shows_the_owner_word_and_the_owners_own_name_is_taken(self):
        word = cmd_search.OWNER_WORD
        choices = cmd_search.InitiatorChoices((word, "claude"))
        self.assertEqual((list(choices), tuple(choices), len(choices)), ([word, "claude"], (word, "claude"), 2))
        self.assertTrue(word in choices and "claude" in choices and OWNER_INIT in choices)
        self.assertNotIn("nobody", choices)

        def helptext(ch):
            p = argparse.ArgumentParser(prog="x")
            p.add_argument("--initiator", choices=ch)
            return p.format_help()
        self.assertEqual(helptext(choices), helptext((word, "claude")))   # no profile's name in the help
        sub = next(a for a in cli.parser({})._actions if isinstance(a, argparse._SubParsersAction))
        got = next(a.choices for a in sub.choices["search"]._actions if a.dest == "initiator")
        self.assertIsInstance(got, cmd_search.InitiatorChoices)
        self.assertEqual(list(got), [word, "claude"])

    def test_a_search_naming_no_initiator_is_the_owners_from_an_owner_asker(self):
        self.assertEqual(searchlog.DEFAULT_OWNER_ASKERS, ("cli",))
        self.assertEqual(searchlog._owner_askers({}), ("cli",))
        self.assertEqual(searchlog._owner_askers({"log.owner_askers": ["cli", "my-agent"]}), ("cli", "my-agent"))
        self.assertEqual(searchlog._owner_askers({"log.owner_askers": []}), ())
        for bad in ("cli", [""], [3], None, {"cli": 1}):
            self.assertEqual(searchlog._owner_askers({"log.owner_askers": bad}), ("cli",), bad)
        self.assertEqual(cmd_search.owner_askers(), searchlog.OWNER_ASKERS)
        with mock.patch.object(searchlog, "OWNER_ASKERS", ("cli", "my-agent")):
            self.assertEqual([cmd_search.default_initiator(a) for a in ("cli", "my-agent", "other", "claude-session")],
                             [OWNER_INIT, OWNER_INIT, "unknown", "unknown"])
        with mock.patch.object(searchlog, "OWNER_ASKERS", ()):
            self.assertEqual(cmd_search.default_initiator("cli"), "unknown")

    def test_the_session_hint_names_the_owner_word(self):
        build_index()
        with inproc_server():
            rc, out, err = run_cli(["search", '"violet shed"', "--exact"], clean_env(CLAUDE_CODE_SESSION_ID=SESSION))
        self.assertEqual(rc, 0, err)
        self.assertIn("pass --initiator %s (the owner asked)" % cmd_search.OWNER_WORD, err)   # never a profile's name


# A stranger's install: a profile that names no owner. Run in a child process, since the owner's name is read
# once, when searchlog is imported.
STRANGER = r'''
import argparse, contextlib, io, json, sqlite3
import _harness  # noqa: F401  (src on the path)
import _history_checks as H
from hayfind import cli, cmd_search, report, searchlog
from _inproc_server import inproc_server
H.wipe_home()
H.build_index()
o1, o2 = io.StringIO(), io.StringIO()
with inproc_server():
    with contextlib.redirect_stdout(o1):
        rc = cli.main(["search", '"violet shed"', "--exact", "--json"])
    with contextlib.redirect_stdout(o2):
        rc2 = cli.main(["history", "--json"])
db = sqlite3.connect(str(H.C.P.log_db))
rows = [r[0] for r in db.execute("SELECT initiator FROM searches")]
db.close()
sub = next(a for a in cli.parser({})._actions if isinstance(a, argparse._SubParsersAction))
choices = next(a.choices for a in sub.choices["search"]._actions if a.dest == "initiator")
db = searchlog.open_log()
counts, _ = report.gather(db)
db.close()
o3 = io.StringIO()
with inproc_server():
    with contextlib.redirect_stdout(o3):
        rc3 = cli.main(["search", '"violet shed"', "--exact", "--json", "--initiator", "owner"])
db = sqlite3.connect(str(H.C.P.log_db))
worded = [r[0] for r in db.execute("SELECT initiator FROM searches WHERE search_id > ?", (len(rows),))]
db.close()
print(json.dumps({"owner": searchlog.OWNER_INITIATOR, "default": cmd_search.default_initiator("cli"),
                  "choices": list(choices), "rows": rows, "check": "CHECK(initiator" in H.log_ddl(H.C.P.log_db),
                  "rc": [rc, rc2, rc3], "by_initiator": counts["by_initiator"],
                  "history_owner": json.loads(o2.getvalue())["owner_initiator"], "owner_word": worded,
                  "askers": list(searchlog.OWNER_ASKERS), "agent": cmd_search.default_initiator("my-agent"),
                  "settings_askers": H.C.SETTINGS.get("log.owner_askers")}))
'''


class StrangerChecks(object):
    def run_child(self, profile):
        tmp = Path(tempfile.mkdtemp(prefix="hf-hs-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(tmp), True)
        (tmp / "home").mkdir(mode=0o700)
        prof = tmp / "profile.json"
        prof.write_text(json.dumps(profile))
        env = dict(os.environ, HAYFIND_PROFILE=str(prof), HAYFIND_HOME=str(tmp / "home"), CLAUDE_CODE_SESSION_ID="",
                   HAYFIND_ASKER="", PYTHONPATH=os.pathsep.join([str(SRC), str(HERE)]))
        r = subprocess.run([sys.executable, "-B", "-c", STRANGER], env=env, cwd=str(tmp), capture_output=True,
                           text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_a_strangers_searches_carry_the_neutral_initiator(self):
        got = self.run_child({"contract": "profile", "contract_version": 1})
        self.assertEqual((got["owner"], got["default"], got["choices"]), ("owner", "owner", ["owner", "claude"]))
        self.assertEqual((got["rows"], got["check"], got["rc"]), (["owner"], False, [0, 0, 0]))
        self.assertEqual((got["by_initiator"], got["history_owner"]), ({"owner": 1}, "owner"))
        self.assertEqual((got["owner_word"], got["askers"], got["agent"]), (["owner"], ["cli"], "unknown"))

    def test_a_profile_names_its_owner(self):
        got = self.run_child({"contract": "profile", "contract_version": 1, "log": {"owner_initiator": "tester"}})
        self.assertEqual((got["owner"], got["default"], got["choices"], got["rows"]),
                         ("tester", "tester", ["owner", "claude"], ["tester"]))     # the help shows the word
        self.assertEqual(got["owner_word"], ["tester"], "--initiator owner is logged under the profile's name")

    def test_a_profile_names_its_owners_askers(self):
        if config.schema_entry("log.owner_askers")[1] is None:
            self.skipTest("the profile schema has no log.owner_askers yet")
        got = self.run_child({"contract": "profile", "contract_version": 1,
                              "log": {"owner_initiator": "tester", "owner_askers": ["cli", "my-agent"]}})
        self.assertEqual((got["settings_askers"], got["askers"], got["agent"]),
                         (["cli", "my-agent"], ["cli", "my-agent"], "tester"))

    def test_a_reserved_name_falls_back_to_the_neutral_one(self):
        got = self.run_child({"contract": "profile", "contract_version": 1, "log": {"owner_initiator": "claude"}})
        self.assertEqual((got["owner"], got["rows"]), ("owner", ["owner"]))

# ------------------------------------------------------------------ the report


class ReportChecks(_Base):
    def rep(self, main, challenger, rerank):
        return {"pairs": [{"pair": t, "A": a, "B": b, "groups": [], **({"off": off} if off else {})}
                          for t, a, b, off in report.pairs(main, challenger, rerank)],
                "ready": True, "counts": {"replayed": 60}, "min_found": 50}

    def test_the_caveat_follows_the_profiles_models(self):
        big = self.rep("m-large", "m-small", "m-rerank")
        self.assertEqual(report.caveat(big, "m-large", "m-rerank"),
                         "Caveat: answers found THROUGH the shown results (full mode, m-large reranked by m-rerank) "
                         "favour pair 1's B and pair 3's A. Answers marked with --found reduce that bias.")
        mid = self.rep("m-mid", "m-small", None)
        self.assertIn("(full mode, m-mid) favour pair 2's B.", report.caveat(mid, "m-mid", None))
        one = self.rep("m-one", None, None)
        self.assertIn("(full mode, m-one) favour no pair on this profile.", report.caveat(one, "m-one", None))
        self.assertIn("no model by meaning", report.caveat(self.rep(None, None, None), None, None))

    def test_the_rendered_report_names_this_profiles_models(self):
        db = searchlog.open_log()
        try:
            rep = report.build(db)
        finally:
            db.close()
        text = report.render(rep)
        self.assertIn(report.caveat(rep), text)
        if report.MAIN:
            self.assertIn("(full mode, %s" % report.MAIN, text)

    def test_the_owners_group_is_named_after_the_profile(self):
        db = searchlog.open_log()
        names = report.method_names()
        try:
            with db:
                for i in range(1, 5):
                    db.execute("INSERT INTO searches(search_id, ts, asker, initiator, query, mode, mode_used, scope, "
                               "k, vec_top, shown) VALUES (?, ?, 'cli', ?, 'q', 'full', 'full', '{}', 8, '[]', '[]')",
                               (i, T0, OWNER_INIT if i % 2 else "claude"))
                    db.execute("INSERT INTO outcomes(search_id, ts, outcome, doc_ids, inferred) VALUES (?, 'x', "
                               "'used', ?, 0)", (i, json.dumps([PLAN])))
                    for m in names.values():
                        db.execute("INSERT INTO replays VALUES (?, ?, '[]', 1, 1.0, 10, 'x', '1', '[]')", (i, m))
            rep = report.build(db)
        finally:
            db.close()
        on = [p for p in rep["pairs"] if not p.get("off")]
        for p in on:
            groups = {g["group"]: g["n"] for g in p["groups"]}
            self.assertEqual((groups.get("all"), groups.get(OWNER_INIT)), (4, 2), p["pair"])

    def mail(self, rep, fail=None):
        """report.mail_report's dry record: the body, and the attachments' names."""
        dry = C.P.state / "alerts-dry.jsonl"
        if dry.exists():
            dry.unlink()
        pdf = C.HOME / "report.pdf"

        def write(r, path=None):
            if fail:
                raise fail
            pdf.write_bytes(b"%PDF-1.4 test")
            return pdf
        with mock.patch.object(report, "write_pdf", write), mock.patch.dict(os.environ, {"HAYFIND_DRY_MAIL": "1"}):
            report.mail_report(rep)
        rec = json.loads(dry.read_text().splitlines()[-1])
        return rec["body"], [a[0] if isinstance(a, (list, tuple)) else a for a in rec["attachments"]]

    def test_the_mail_names_commands_that_exist_and_no_install_paths(self):
        big = self.rep(report.MAIN, report.CHALLENGER, report.RERANK)
        run = report_pdf.setups(report.MAIN, report.CHALLENGER, report.RERANK)
        body, att = self.mail(big)
        self.assertIn("60 searches where you confirmed the answer have now been replayed with %s."
                      % report_pdf.setups_phrase(len(run)), body)
        self.assertIn("The charts are in the attached PDF (also at %s)." % (C.HOME / "report.pdf"), body)
        self.assertIn("Nothing changes by itself: the models change only when you change the profile (hayfind profile "
                      "set-tier).", body)
        self.assertEqual(len(att), 1)
        body, att = self.mail(big, fail=RuntimeError("boom"))
        self.assertIn("The PDF with the charts failed to build (RuntimeError: boom); the numbers: hayfind report", body)
        self.assertEqual(att, [])
        own = body.split("\nLogs:")[0]                    # the report's own lines (notify adds where the logs are)
        for gone in ("python3", "~/", ".md"):
            self.assertNotIn(gone, own)
        sub = next(a for a in cli.parser({})._actions if isinstance(a, argparse._SubParsersAction))
        self.assertIn("report", sub.choices)
        prof = next(a for a in sub.choices["profile"]._actions if isinstance(a, argparse._SubParsersAction))
        self.assertIn("set-tier", prof.choices)

    def test_the_mail_counts_the_setups_the_profile_runs(self):
        with mock.patch.object(report, "MAIN", "f2llm-v2-0.6b"), mock.patch.object(report, "CHALLENGER", None), \
                mock.patch.object(report, "RERANK", None):
            body, _ = self.mail(self.rep("f2llm-v2-0.6b", None, None))
        self.assertIn("replayed with the one setup this profile runs.", body)
        self.assertNotIn("all four", body)
        self.assertEqual([report_pdf.setups_phrase(n) for n in (1, 2, 3, 4)],
                         ["the one setup this profile runs", "both setups this profile runs",
                          "all three setups this profile runs", "all four setups"])

    def test_mailed_verdicts_say_an_off_pair_is_off(self):
        one = self.rep("m-one", None, None)
        text = " ".join(report_pdf.plain_verdicts(one))
        self.assertIn("Switch: not compared on this profile (no challenger configured).", text)
        self.assertIn("The reranker: not compared on this profile (no reranker configured).", text)
        self.assertIn("Fast mode: not compared on this profile (no challenger configured).", text)
        for wrong in ("Keep the main model", "Drop the reranker", "did about the same"):
            self.assertNotIn(wrong, text)
        mid = self.rep("m-mid", "m-small", None)
        text = " ".join(report_pdf.plain_verdicts(mid))
        self.assertIn("The reranker: not compared on this profile (no reranker configured).", text)
        self.assertIn("In fast mode the two models did about the same.", text)
        big = self.rep("m-large", "m-small", "m-rerank")
        text = " ".join(report_pdf.plain_verdicts(big))
        self.assertNotIn("not compared", text)
        self.assertIn("Keep the main model", text)

    def test_verdicts_and_questions_state_no_tiers_memory_or_seconds(self):
        """The same sentences on a small tier's models as on a large one's: none says how much memory a model needs
        or how many seconds the reranker takes, which differ from tier to tier."""
        said = {}
        for main in ("f2llm-v2-0.6b", "nemotron3-8b"):
            for verdicts in (("A better", "A better", "A better"), ("B better", "B better", "B better"),
                             ("tie", "tie", "tie"), ("no data", "no data", "no data")):
                rep = self.rep(main, "m-small", "m-rerank")
                for pair, v in zip(rep["pairs"], verdicts):
                    pair["groups"] = [{"group": "all", "verdict": v}]
                text = " ".join(report_pdf.plain_verdicts(rep))
                for fact in ("memory", "second", "about 11", "~11", "half"):
                    self.assertNotIn(fact, text)
                said.setdefault(verdicts, set()).add(text)
        self.assertEqual([len(t) for t in said.values()], [1, 1, 1, 1])
        for fact in ("second", "~11"):
            self.assertNotIn(fact, " ".join(report_pdf.QUESTIONS))

# ------------------------------------------------------------------ the report PDF

def pdf_text(path):
    """The text the PDF draws, in drawing order (its Tj strings, unescaped)."""
    raw = Path(path).read_bytes()
    out = []
    unesc = lambda s: re.sub(r"\\([0-7]{3}|.)",                         # noqa: E731
                             lambda e: chr(int(e.group(1), 8)) if len(e.group(1)) == 3 else e.group(1), s)
    for m in re.finditer(rb"stream\n(.*?)\nendstream", raw, re.S):
        out += [unesc(s) for s in re.findall(r"\(((?:\\.|[^\\)])*)\) Tj",
                                             zlib.decompress(m.group(1)).decode("latin-1"))]
    return " ".join(out)


class ReportPdfChecks(_Base):
    rep = ReportChecks.rep

    def render(self, main, challenger, rerank):
        """The PDF a profile with these models renders, over 12 invented searches replayed with what it runs."""
        names = report.method_names(main, challenger, rerank)
        run = report_pdf.setups(main, challenger, rerank)
        rows = [{"search_id": i, "initiator": OWNER_INIT, "src": "file",
                 "m": {names[k]: (1.0 if (i + j) % 3 else 0.5) for j, (k, _, _) in enumerate(run)}}
                for i in range(1, 13)]
        rep = self.rep(main, challenger, rerank)
        rep.update(at="2026-06-01T09:00:00+00:00", min_found=10, counts={"searches": 12, "marked": 12, "found": 12,
                                                                          "replayed": 12})
        for p in rep["pairs"]:
            if not p.get("off"):
                both = [(r["m"][p["A"]], r["m"][p["B"]]) for r in rows]
                c = report.compare([a for a, _ in both], [b for _, b in both])
                c["group"] = "all"
                p["groups"].append(c)
        path = C.HOME / "r.pdf"
        with mock.patch.object(report, "MAIN", main), mock.patch.object(report, "CHALLENGER", challenger), \
                mock.patch.object(report, "RERANK", rerank):
            report_pdf.render(rep, rows, str(path))
        return rep, pdf_text(path)

    def test_the_setups_a_profile_runs(self):
        keys = lambda *m: [k for k, _, _ in report_pdf.setups(*m)]                        # noqa: E731
        self.assertEqual(keys("a", "b", "r"), ["rr_main", "vec_main", "rr_ch", "vec_ch"])
        self.assertEqual(keys("a", None, "r"), ["rr_main", "vec_main"])
        self.assertEqual(keys("a", "b", None), ["vec_main", "vec_ch"])
        self.assertEqual(keys("a", None, None), ["vec_main"])
        self.assertEqual(keys(None, "b", "r"), [])
        self.assertEqual(report_pdf.setups("a", "b", "r"), report_pdf.SETUPS)
        self.assertEqual(report_pdf.setups("a", None, None), [("vec_main", "Main model", "what you use now")])

    def test_model_names_come_from_the_pinned_repositories(self):
        self.assertEqual([report_pdf.model_name(k) for k in ("nemotron3-8b", "f2llm-v2-4b", "f2llm-v2-0.6b",
                                                              "nemotron35-rerank-8b", "voyage-4-nano")],
                         ["Nemotron-3-Embed-8B", "F2LLM-v2-4B", "F2LLM-v2-0.6B", "Nemotron-3.5-Rerank-8B",
                          "voyage-4-nano"])
        self.assertEqual((report_pdf.model_name("m-unknown"), report_pdf.model_name(None)), ("m-unknown", None))

    def test_a_large_profiles_pdf_reads_as_it_always_has(self):
        rep, text = self.render("nemotron3-8b", "f2llm-v2-4b", "nemotron35-rerank-8b")
        for want in ("each replayed with all four setups",
                     "Main model (Nemotron-3-Embed-8B), with the reranker", "Main model, alone",
                     "Smaller model (F2LLM-v2-4B), with the reranker", "Smaller model, alone",
                     "Main model + reranker (what you use now)", "Main model alone (fast mode)",
                     "Models: main Nemotron-3-Embed-8B; smaller F2LLM-v2-4B; reranker Nemotron-3.5-Rerank-8B, "
                     "re-sorting each search's top 20.",
                     "Caveat: you picked answers from the results you were shown, which came from the main model with "
                     "the reranker. That favours it a little; answers you marked with --found reduce the bias."):
            self.assertIn(want, text)
        self.assertNotIn("not compared", text)

    def test_a_small_profiles_pdf_names_only_its_own_model(self):
        rep, text = self.render("f2llm-v2-0.6b", None, None)
        for want in ("each replayed with the one setup this profile runs", "Main model (F2LLM-v2-0.6B)",
                     "Main model (what you use now)", "Models: main F2LLM-v2-0.6B.",
                     "not compared on this profile (no challenger configured)",
                     "not compared on this profile (no reranker configured)",
                     "which came from the main model; no comparison on this profile has it on one side, so none is "
                     "favoured."):
            self.assertIn(want, text)
        for wrong in ("Nemotron", "F2LLM-v2-4B", "reranker Nemotron", "with the reranker", "Smaller model",
                      "all four setups", "no searches replayed with both setups yet"):
            self.assertNotIn(wrong, text)
        self.assertEqual(report.favoured(rep, "f2llm-v2-0.6b", None), [])

    def test_a_medium_profiles_pdf_compares_fast_mode_only(self):
        rep, text = self.render("f2llm-v2-4b", "f2llm-v2-0.6b", None)
        for want in ("each replayed with both setups this profile runs", "Main model (F2LLM-v2-4B)",
                     "Smaller model (F2LLM-v2-0.6B)", "Models: main F2LLM-v2-4B; smaller F2LLM-v2-0.6B.",
                     "Smaller model higher:", "which came from the main model. That favours it a little"):
            self.assertIn(want, text)
        for wrong in ("Nemotron", "with the reranker", "+ reranker"):
            self.assertNotIn(wrong, text)
        self.assertEqual(report.favoured(rep, "f2llm-v2-4b", None), ["pair 2's B"])
