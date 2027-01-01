"""_query_api_checks.py: the query API checks (docs/contracts.md 3) that test_s_query_api (/usr/bin/python3) and
test_v_query_api (the venv) both run, each on its own interpreter.

Most checks call Server.dispatch in this process, with the peer's uid given (the owner, or a fake other uid);
one class goes through real sockets, to a server spawned on this interpreter. What they hold the code to:
  * every request carries "v": 1, and a missing or other v answers `protocol`, whoever asks;
  * forget, shutdown, replay and report are the owner's: `forbidden` answers them, and only them, for a peer whose
    uid isn't the server's (getpeereid; HAYFIND_FAKE_PEER_UID stands in under fake models only), and a peer
    whose uid can't be read is not the owner; anyone else gets ping and status without detail and searches
    without timings or the index block;
  * search answers exact, fast and full; exact is answered here the way the command line answered it before (the
    same results, notes, index block and log row), and fallback_exact answers in exact mode when a search by
    meaning can't run; a scope naming a source nothing answers to is refused, one the index holds is kept;
  * show gives the document's row, tags, chunks, flags and source object; a hidden document reads as missing;
  * mark records an outcome, and anyone else's mark is answered as one for a search the log doesn't hold; the
    owner's status carries what `status --json` shows, without ever asking the server for itself;
  * forget gives the owner {ok}, removes the document and its rows, and the next collect skips it: by path for
    a file, a page or a conversation, by doc id for anything else (a purchase row: the other rows of its file,
    and new ones, are still collected); a forgotten page is never fetched again and its snapshots go; the
    index stays readable on /usr/bin/python3 after a forget on the venv;
  * a server that can't search by meaning (no venv) answers no-vectors without loading anything; on a profile
    that runs no embedder a search by meaning is answered in exact mode, logged as exact, with a note only for
    the owner and only when the profile is exact only by mistake; with no venv, or such a profile, the command
    line starts the server on /usr/bin/python3;
  * the command line opens neither the index nor the log for search --exact, show, mark or forget;
  * results carry `flags`, the document's quality flags, and every key they had before.
Every document here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import contextlib
import fcntl
import io
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
import unicodedata
from pathlib import Path
from unittest import mock

from _harness import LIBEXEC, SRC, is_temp, require_temp_home  # noqa: E402

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-qa-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):          # by hand there is no files root: that check skips
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
os.environ.pop("HAYFIND_FAKE_PEER_UID", None)
require_temp_home("_query_api_checks")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)
import _owner                              # noqa: E402
_owner.use_owner_plugins()                 # a purchase row's object in `show` needs the owner's purchase reader

from hayfind import cli                    # noqa: E402
from hayfind import cmd_search             # noqa: E402
from hayfind import client    # noqa: E402
from hayfind import collect as L           # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import exact      # noqa: E402
from hayfind import file_links as FL       # noqa: E402
from hayfind import models as M            # noqa: E402
from hayfind import results as RS          # noqa: E402
from hayfind import searchlog    # noqa: E402
from hayfind import server                 # noqa: E402
from hayfind import sources as S           # noqa: E402
from hayfind.records import KeyOnly        # noqa: E402
from _inproc_server import inproc_server   # noqa: E402

OWNER = os.geteuid()
OTHER = OWNER + 4242
SESSION = "cccccccc-1111-4111-8111-111111111111"
OTHER_SESSION = "dddddddd-2222-4222-8222-222222222222"
PLAN = "file:garden/plan.md"
NOTES_MD = "file:garden/notes.md"
ROW_A = "row:shop/orders.csv#1001-1"
ROW_B = "row:shop/orders.csv#1002-1"
NOTE = "note:N1"
CONVO = "convo:" + SESSION
PAGE = "page:https://example.com/quokka"
SOLO = "row:shop/solo.csv#7-1"
PROTOCOL = {"ok": False, "error": "protocol", "v": 1}
OLD_KEYS = ("rank", "doc_id", "source", "title", "date", "path", "locations", "snippet", "chunk_seq", "chunk_date",
            "score_vec", "score_rr", "state")
OWNER_ONLY = ("forget", "shutdown", "replay", "report")
BENCH_NOTE = cmd_search.gpu_busy_why({"role": "bench"}) + "; answered in exact mode"


def wipe_home():
    for p in C.HOME.iterdir():
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(str(p))
        else:
            p.unlink()


def add_doc(db, doc_id, source, title, texts, path=None, date="2026-05-10", extra=None, ws=(), sessions=()):
    now = C.now_iso()
    db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key, "
               "state, first_seen, last_seen, n_chunks, extra) VALUES (?,?,?,?,?,?,?,?,?,'live',?,?,?,?)",
               (doc_id, source, title, date, date + "T10:00:00+00:00", date, path, C.sha256_text(doc_id), "k", now,
                now, len(texts), json.dumps(extra or {}, ensure_ascii=False)))
    for t in ws:
        db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?, 'ws', ?)", (doc_id, t))
    for s in sessions:
        db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?, 'session', ?)", (doc_id, s))
    for i, text in enumerate(texts):
        cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,?,?,?,?,?)",
                         (doc_id, i, date, None, text, C.sha256_text(text)))
        db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(text)))


def build_index():
    db = C.open_index()
    add_doc(db, PLAN, "file", "plan.md",
            ["File: garden/plan.md › Plan\nThe quokka lantern hangs behind the violet shed.",
             "File: garden/plan.md › Later\nMarmalade jars line the second shelf."],
            path="garden/plan.md", extra={"ext": "md"}, ws=["garden"])
    add_doc(db, NOTES_MD, "file", "notes.md", ["File: garden/notes.md › Notes\nA zebra kite flew over the pond."],
            path="garden/notes.md",
            extra={"ext": "md", "quality": {"flags": ["garbled_text", "underread", "garbled_text", 7, ""]}})
    for key, item in (("1001-1", "copper kettle"), ("1002-1", "cast iron pan")):
        add_doc(db, "row:shop/orders.csv#" + key, "purchase", item,
                ["Purchase: Kettleworks · 2026-05-10 · shop/orders.csv\norder_number: %s\nname: %s" % (key, item)],
                path="shop/orders.csv", extra={"store": "Kettleworks", "file": "shop/orders.csv", "row_key": key})
    add_doc(db, NOTE, "note", "Pond", ["Note: Pond · Notes · 2026-05-10\nfeed the koi every saturday morning"],
            extra={"folder": "Notes"})
    add_doc(db, CONVO, "convo", "Lanterns", ["Session: Lanterns · 2026-05-10\nwhich quokka lantern is brightest?"],
            path="-proj/%s.jsonl" % SESSION, extra={"project": "-proj"}, sessions=[SESSION])
    add_doc(db, "convo:" + OTHER_SESSION, "convo", "Kites", ["Session: Kites · 2026-05-11\nthe zebra kite again"],
            path="-proj/%s.jsonl" % OTHER_SESSION, extra={"project": "-proj"}, sessions=[OTHER_SESSION])
    add_doc(db, PAGE, "page", "Quokka care", ["Page: Quokka care · https://example.com/quokka › \nquokka lantern care"],
            path="https://example.com/quokka", extra={"url": "https://example.com/quokka"}, sessions=[SESSION])
    for sid in (SESSION, OTHER_SESSION):
        db.execute("INSERT INTO links(url_norm, session_id, kind, first_ts) VALUES (?, ?, 'pasted', NULL)",
                   ("example.com/" + sid[:4], sid))
        db.execute("INSERT INTO session_files(session_id, path, op, first_ts, n) VALUES (?, ?, 'read', NULL, 1)",
                   (sid, "garden/plan.md"))
    C.meta_set(db, "index_gen", "7")
    db.commit()
    db.close()


def index_rows(sql, *args):
    db = sqlite3.connect("file:%s?mode=ro" % C.P.index_db, uri=True)
    try:
        return db.execute(sql, args).fetchall()
    finally:
        db.close()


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


def system_python(code):
    """Runs `code` on /usr/bin/python3 with the package on its path, in this state home."""
    env = dict(client.spawn_env(), PYTHONPATH=str(SRC))
    return subprocess.run(["/usr/bin/python3", "-B", "-c", code], env=env, cwd=str(C.HOME), capture_output=True,
                          text=True, timeout=120)


def written_as_in_production():
    """The index as its writers (collect, fetch: /usr/bin/python3) leave it: with -wal and -shm beside it. Apple's
    SQLite can't open it read-only without them, and the venv's deletes them on its last close (build_index under
    test_v)."""
    return system_python("from hayfind import common as C\ndb = C.open_index()\nC.meta_set(db, 'qa_probe', '1')\n"
                         "db.commit()\ndb.close()")


def busy_embedder(role="bench"):
    return lambda: {"ok": False, "error": "busy", "owner": {"role": role, "pid": 1}, "detail": "GPU held by " + role}


class _Base(object):
    def setUp(self):
        wipe_home()
        for v in ("CLAUDE_CODE_SESSION_ID", "HAYFIND_ASKER", "HAYFIND_FAKE_PEER_UID"):
            os.environ.pop(v, None)
        build_index()
        self.srv = server.Server("bind", None, None, 600, 5, 0, 0)

    def ask(self, req, peer=OWNER):
        """One request through dispatch, as JSON both ways (what the socket carries)."""
        return json.loads(json.dumps(self.srv.dispatch(json.loads(json.dumps(req)), peer), ensure_ascii=False))

    def exact(self, query, peer=OWNER, **kw):
        req = {"v": 1, "op": "search", "query": query, "mode": "exact", "k": kw.pop("k", 8),
               "scope": kw.pop("scope", {}), "asker": "qa", "initiator": "claude", "session_id": None}
        req.update(kw)
        return self.ask(req, peer)

    def logged(self):
        db = searchlog.open_log(readonly=True)
        try:
            return [dict(zip(searchlog.COLUMNS, r)) for r in
                    db.execute("SELECT %s FROM searches ORDER BY search_id" % ",".join(searchlog.COLUMNS))]
        finally:
            db.close()


class ProtocolAndOwnerChecks(_Base):
    def test_a_missing_or_other_version_is_protocol_for_everyone(self):
        for v in ("missing", 2, 0, "1", 1.0, True, None, [1]):
            req = {"op": "ping"} if v == "missing" else {"v": v, "op": "ping"}
            for peer in (OWNER, OTHER, None):
                self.assertEqual(self.ask(req, peer), PROTOCOL, (v, peer))
            self.assertEqual(self.ask(dict(req, op="forget", doc_id=PLAN), OTHER), PROTOCOL, "the version comes first")
        self.assertEqual(self.ask({"v": 1, "op": "ping"})["pong"], True)

    def test_forbidden_answers_only_the_owner_only_ops_and_only_for_another_uid(self):
        for op in OWNER_ONLY:
            for peer in (OTHER, None):
                self.assertEqual(self.ask({"v": 1, "op": op, "doc_id": PLAN}, peer),
                                 {"ok": False, "error": "forbidden", "op": op}, (op, peer))
        self.assertIsNone(self.srv.stop, "a refused shutdown doesn't stop the server")
        self.assertEqual(index_rows("SELECT COUNT(*) FROM documents WHERE doc_id=?", PLAN), [(1,)])
        for req in ({"op": "ping"}, {"op": "status"}, {"op": "show", "doc_id": PLAN},
                    {"op": "search", "query": "quokka", "mode": "exact"}, {"op": "dance"},
                    {"op": "mark", "search_id": 99, "outcome": "not-it"}, {"op": "search", "query": " "}):
            r = self.ask(dict(req, v=1), OTHER)
            self.assertNotEqual(r.get("error"), "forbidden", req)
        self.assertEqual(self.ask({"v": 1, "op": "dance"}, OTHER), {"ok": False, "error": "unknown-op", "op": "dance"})
        for op in ("replay", "report"):           # the owner's, but still the command line's to run
            r = self.ask({"v": 1, "op": op})
            self.assertEqual((r["ok"], r["error"], r["op"]), (False, "unknown-op", op))
            self.assertIn("command line", r["detail"])
        self.assertEqual(self.ask({"v": 1, "op": "shutdown"}), {"ok": True, "bye": True})
        self.assertEqual(self.srv.stop, "shutdown requested")

    def test_anyone_else_gets_less(self):
        self.assertEqual(self.ask({"v": 1, "op": "ping"}, OTHER), {"ok": True, "pong": True, "v": 1})
        self.assertEqual(self.ask({"v": 1, "op": "status"}, OTHER), {"ok": True, "v": 1, "up": True})
        mine = self.ask({"v": 1, "op": "ping"})
        self.assertEqual((mine["pid"], mine["mode"]), (os.getpid(), "bind"), "the owner's ping keeps its keys")
        st = self.ask({"v": 1, "op": "status"})
        for k in ("pid", "mode", "v", "started", "uptime_s", "loaded", "matrix", "gpu_owner", "tree_hash"):
            self.assertIn(k, st)
        theirs, mine = self.exact('"quokka lantern"', OTHER), self.exact('"quokka lantern"')
        self.assertTrue(theirs["ok"] and theirs["results"], theirs)
        self.assertNotIn("timings", theirs)
        self.assertNotIn("index", theirs)
        self.assertEqual(mine["index"], {"index_gen": "7"})
        self.assertEqual(set(mine["timings"]), {"total_ms"})
        self.assertEqual([r["doc_id"] for r in theirs["results"]], [r["doc_id"] for r in mine["results"]])
        with mock.patch.object(server.Server, "op_show", side_effect=RuntimeError("a secret detail")):
            self.assertEqual(self.ask({"v": 1, "op": "show", "doc_id": PLAN}, OTHER), {"ok": False, "error": "internal"})
            self.assertIn("a secret detail", self.ask({"v": 1, "op": "show", "doc_id": PLAN})["detail"])
        with mock.patch.object(server.Server, "ensure_embedder", lambda s: busy_embedder()()):
            r = self.ask({"v": 1, "op": "search", "query": "quokka", "mode": "fast"}, OTHER)
        self.assertEqual(r["error"], "busy")
        self.assertNotIn("owner", r, "no GPU owner record for anyone else")

    def test_the_peer_uid_comes_from_the_socket(self):
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.assertEqual(server.peer_uid(b), OWNER)
            with mock.patch.dict(os.environ, {"HAYFIND_FAKE_PEER_UID": str(OTHER)}):
                self.assertEqual(server.peer_uid(b), OTHER, "fake models: the stand-in")
                with mock.patch.object(M, "fake_models", return_value=False):
                    self.assertEqual(server.peer_uid(b), OWNER, "anywhere else it is ignored")
            with mock.patch.dict(os.environ, {"HAYFIND_FAKE_PEER_UID": "nobody"}):
                self.assertIsNone(server.peer_uid(b))
        finally:
            a.close()
            b.close()
        self.assertIsNone(server.peer_uid(b), "a closed socket has no peer")
        self.assertFalse(server.is_owner(None))
        self.assertFalse(server.is_owner(OTHER))
        self.assertTrue(server.is_owner(OWNER))


class SearchChecks(_Base):
    def test_exact_through_the_server_answers_as_the_command_line_did(self):
        scope = C.Scope()
        r = self.exact('"quokka lantern"', k=2, session_id=SESSION)
        db = C.open_index(readonly=True)
        try:
            groups, strings, how = exact.exact_groups(db, '"quokka lantern"', scope, n=max(2, C.TOP_LOGGED))
            want = exact.results(db, groups, strings, 2)
        finally:
            db.close()
        self.assertEqual(r["results"], json.loads(json.dumps(want, ensure_ascii=False)))
        self.assertEqual((r["mode_used"], r["notes"], r["index"]), ("exact", [], {"index_gen": "7"}))
        self.assertIsInstance(r["search_id"], int)
        row = self.logged()[-1]
        self.assertEqual((row["mode"], row["mode_used"], row["qvec"], row["rr_top"], row["asker"], row["initiator"],
                          row["session_id"], row["k"], row["index_gen"]),
                         ("exact", "exact", None, None, "qa", "claude", SESSION, 2, "7"))
        self.assertEqual(json.loads(row["shown"]), [x["doc_id"] for x in want])
        self.assertEqual(json.loads(row["vec_top"]), [[g["rep"], g["best_chunk"], g.get("bm25")]
                                                      for g in groups[:C.TOP_LOGGED]])
        self.assertEqual(row["scope"], scope.to_json())
        r = self.exact("which lantern hangs behind the shed please")
        self.assertEqual(r["notes"], ["exact: no phrase matched; ranked by the query's words (bm25)"])
        n = len(self.logged())
        self.assertIsNone(self.exact('"quokka"', log=False)["search_id"])
        self.assertEqual(len(self.logged()), n, "log false: nothing logged")
        self.assertEqual(self.exact("x", initiator="nobody-knows")["ok"], True)
        self.assertEqual(self.logged()[-1]["initiator"], "unknown")
        self.assertEqual(self.exact("  ")["error"], "empty-query")
        self.assertEqual(self.exact("x", k="many")["error"], "bad-request")
        self.assertEqual(len(self.exact('"quokka"', k=500)["results"]), 3, "k is capped, never refused")

    def test_fallback_exact_answers_when_a_search_by_meaning_cant_run(self):
        req = {"v": 1, "op": "search", "query": '"zebra kite"', "mode": "full", "asker": "qa", "initiator": "claude"}
        with mock.patch.object(server.Server, "ensure_embedder", lambda s: busy_embedder()()):
            self.assertEqual(self.ask(req)["error"], "busy", "no fallback unless asked")
            r = self.ask(dict(req, fallback_exact=True))
        self.assertEqual(r["mode_used"], "exact")
        self.assertEqual(r["notes"], [BENCH_NOTE])
        self.assertEqual(set(r["results"][0]) >= {"doc_id", "flags"}, True)
        row = self.logged()[-1]
        self.assertEqual((row["mode"], row["mode_used"]), ("full", "exact"))
        self.assertEqual(json.loads(row["notes"]), r["notes"])
        with mock.patch.object(server.Server, "ensure_embedder", lambda s: busy_embedder("server")()):
            r = self.ask(dict(req, mode="fast", fallback_exact=True))
            theirs = self.ask(dict(req, mode="fast", fallback_exact=True), OTHER)
        self.assertEqual(r["notes"], [cmd_search.gpu_busy_why({"role": "server"}) + "; answered in exact mode"])
        self.assertEqual(theirs["notes"], ["GPU busy; answered in exact mode"], "anyone else isn't told who holds it")
        self.assertEqual(self.logged()[-1]["mode"], "fast")
        with mock.patch.object(server.Server, "op_search", side_effect=RuntimeError("boom")):
            r = self.ask(dict(req, fallback_exact=True))
        self.assertEqual((r["mode_used"], r["notes"]), ("exact", ["internal; answered in exact mode"]))
        with mock.patch.object(server.Server, "op_search", return_value={"ok": False, "error": "bad-request"}):
            self.assertEqual(self.ask(dict(req, fallback_exact=True))["error"], "bad-request", "a bad request isn't")

    def test_a_source_nothing_answers_to_is_refused_and_a_gone_one_kept(self):
        r = self.exact("quokka", scope={"sources": ["mail"]})
        self.assertEqual(r["error"], "bad-request")
        self.assertIn("unknown source 'mail'", r["detail"])
        r = self.exact("quokka", scope={"sources": ["file", "mail"]}, mode="fast")
        self.assertEqual(r["error"], "bad-request", "checked in every mode, before any model loads")
        db = C.open_index()
        add_doc(db, "dial:1", "dial", "Sundial", ["Dial: Sundial\nthe quokka sundial at noon"], path="dial/1")
        db.execute("INSERT INTO sources(name, first_seen, spec_hash) VALUES ('dial', ?, NULL)", (C.now_iso(),))
        db.commit()
        db.close()
        r = self.exact('"quokka sundial"', scope={"sources": ["dial"]})
        self.assertTrue(r["ok"], r)
        self.assertEqual([x["doc_id"] for x in r["results"]], ["dial:1"])
        r = self.exact('"zebra kite"', scope={"sources": ["NOTES", "files"]})
        self.assertTrue(r["ok"], r)
        self.assertEqual(json.loads(self.logged()[-1]["scope"])["sources"], ["note", "file"], "aliases as names")
        self.assertEqual(self.exact("x", scope={"sources": "file"})["error"], "bad-request")

    def test_scope_tags_narrow_as_ws_does(self):
        ws = self.exact('"quokka lantern"', scope={"ws": ["garden"]})
        tags = self.exact('"quokka lantern"', scope={"tags": ["garden"]})
        self.assertEqual([x["doc_id"] for x in ws["results"]], [PLAN])
        self.assertEqual([x["doc_id"] for x in tags["results"]], [PLAN], "tags narrow the search as ws does")
        self.assertEqual(json.loads(self.logged()[-1]["scope"])["ws"], ["garden"])
        self.assertTrue(self.exact('"quokka lantern"', scope={"tags": ["garden"], "ws": ["garden"]})["ok"])
        for scope in ({"tags": ["garden"], "ws": ["shed"]}, {"tags": "garden"}, {"tags": [3]}):
            r = self.exact('"quokka lantern"', scope=scope)
            self.assertEqual(r["error"], "bad-request", scope)
        self.assertEqual(len(self.exact('"quokka lantern"', scope={"tags": []})["results"]), 3, "no tags: no narrowing")

    def test_a_server_that_cant_search_by_meaning_answers_no_vectors_and_loads_nothing(self):
        gpu = Path(os.environ["HAYFIND_GPU_DIR"])
        before = sorted((p.name, p.stat().st_mtime_ns) for p in gpu.iterdir()) if gpu.is_dir() else []
        req = {"v": 1, "op": "search", "query": '"zebra kite"', "mode": "full", "asker": "qa", "initiator": "claude"}
        missing = str(C.HOME / "no-venv" / "bin" / "python")

        def no_model():
            return mock.patch.object(server.Server, "ensure_embedder", side_effect=AssertionError("loaded a model"))
        with mock.patch.dict(os.environ, {client.STDLIB_SERVER: "1", "HAYFIND_VENV_PYTHON": missing}), no_model():
            self.assertEqual(self.ask(req), {"ok": False, "error": "no-vectors",
                                             "detail": "no venv at %s: `hayfind setup --venv` makes it" % missing})
            r = self.ask(dict(req, fallback_exact=True))
            self.assertEqual((r["mode_used"], r["notes"]),
                             ("exact", ["no venv at %s: `hayfind setup --venv` makes it; answered in exact mode"
                                        % missing]))
            self.assertIn(NOTES_MD, [x["doc_id"] for x in r["results"]])
            self.assertEqual((self.logged()[-1]["mode"], self.logged()[-1]["mode_used"]), ("full", "exact"))
            theirs = self.ask(dict(req, mode="fast", fallback_exact=True), OTHER)
            self.assertEqual(theirs["notes"], ["no-vectors; answered in exact mode"], "no path for anyone else")
            self.assertEqual(self.ask(dict(req, mode="sideways"))["error"], "bad-request")
            self.assertEqual(self.ask(dict(req, query=" "))["error"], "empty-query")
            self.assertTrue(self.exact('"zebra kite"')["ok"])
            self.assertTrue(self.ask({"v": 1, "op": "show", "doc_id": PLAN})["doc"])
        self.assertIsNone(self.srv.gpu)
        self.assertIsNone(self.srv.stop, "it stays up for everything else")
        with mock.patch.dict(os.environ, {client.STDLIB_SERVER: "1", "HAYFIND_VENV_PYTHON": sys.executable}), no_model():
            r = self.ask(req)
        self.assertEqual((r["error"], r["retry"]), ("restarting", True), "the client asks again, of a venv server")
        self.assertIn("the next one starts on the venv", r["detail"])
        self.assertEqual(self.srv.stop, "a venv exists now", "the next search starts a server on the venv")
        self.srv.stop = None
        mistaken = "models.embedder 'sundial' is no embedder this install knows: exact search only"
        with mock.patch.object(server, "exact_only_profile", return_value=True), no_model():
            r = self.ask(req)                             # tier 0: exact is the profile's choice, nothing to explain
            self.assertEqual((r["ok"], r["mode_used"], r["notes"]), (True, "exact", []))
            self.assertIn(NOTES_MD, [x["doc_id"] for x in r["results"]])
            self.assertEqual((self.logged()[-1]["mode"], self.logged()[-1]["mode_used"]), ("exact", "exact"))
            self.assertEqual(self.ask(dict(req, mode="fast", fallback_exact=True))["notes"], [])
            with mock.patch.object(M, "SELECTION", dict(M.SELECTION, exact_why=mistaken)):
                self.assertEqual(self.ask(req)["notes"], [mistaken], "exact only by mistake: the owner is told why")
                theirs = self.ask(req, OTHER)
                self.assertEqual((theirs["mode_used"], theirs["notes"]), ("exact", []), "anyone else: no profile detail")
        self.assertIsNone(self.srv.stop)
        with mock.patch.object(server.Server, "ensure_embedder", lambda s: busy_embedder()()):
            self.assertEqual(self.ask(req)["error"], "busy", "otherwise a search by meaning goes on as before")
        for models, want in ((types.SimpleNamespace(exact_only=lambda: True), True),
                             (types.SimpleNamespace(exact_only=lambda: {}["exact_only"]), False),
                             (types.SimpleNamespace(), False)):
            self.assertEqual(server.exact_only_profile(models), want, models)
        self.assertEqual(sorted((p.name, p.stat().st_mtime_ns) for p in gpu.iterdir()) if gpu.is_dir() else [], before,
                         "the GPU lock was never taken")
        self.assertFalse(C.P.vec_dir.exists())

    def test_the_client_says_direct_only_for_searches_by_meaning(self):
        with inproc_server():
            r = client.request("search", query='"quokka lantern"', mode="exact", scope={}, k=8, log=False)
            self.assertEqual((r["via"], r["notes"]), ("direct", []))
            fast = {"ok": True, "search_id": None, "mode_used": "fast", "notes": [], "results": []}
            with mock.patch.object(server.Server, "op_search", return_value=fast):
                r = client.request("search", query="quokka", mode="fast", scope={}, k=8, log=False)
            self.assertEqual(r["notes"], [client.NOTE_DIRECT])

    def test_results_carry_flags_and_every_key_they_had(self):
        db = C.open_index(readonly=True)
        try:
            for doc in (PLAN, NOTES_MD, ROW_A, NOTE, CONVO, PAGE):
                best = db.execute("SELECT MIN(chunk_id) FROM chunks WHERE doc_id=?", (doc,)).fetchone()[0]
                res = RS.result_for(db, {"rep": doc, "docs": [doc], "best_chunk": best, "score": 0.5}, 1)
                fields = [f for f in res if f not in OLD_KEYS and f != "flags"]
                self.assertEqual(list(res)[:len(OLD_KEYS) + 1], list(OLD_KEYS) + ["flags"], doc)
                self.assertEqual(fields, list(FL.FIELDS) + ["mentions", "place", "inside"] + list(S.result_fields()), doc)
                self.assertEqual(res["flags"], ["garbled_text", "underread"] if doc == NOTES_MD else [], doc)
                src = res["source"]
                field, obj = RS.source_object(db, doc, src, json.loads(
                    db.execute("SELECT extra FROM documents WHERE doc_id=?", (doc,)).fetchone()[0]))
                if field:
                    self.assertEqual(res[field], obj, doc)
        finally:
            db.close()
        self.assertEqual(RS.doc_flags({}), [])
        self.assertEqual(RS.doc_flags({"quality": {"flags": "garbled_text"}}), [])
        self.assertEqual(RS.doc_flags({"quality": ["x"]}), [])
        self.assertEqual(RS.doc_flags([]), [])
        out = client.format_results({"query": "q", "mode_used": "exact", "search_id": None, "results": [
            {"rank": 1, "doc_id": NOTES_MD, "source": "file", "title": "notes.md", "date": "2026-05-10",
             "path": "garden/notes.md", "locations": ["garden/notes.md"], "snippet": "A zebra kite",
             "state": "live", "flags": ["garbled_text", "underread"]},
            {"rank": 2, "doc_id": PLAN, "source": "file", "title": "plan.md", "date": "2026-05-10",
             "path": "garden/plan.md", "locations": ["garden/plan.md"], "snippet": "The quokka", "state": "live",
             "flags": []}]})
        self.assertEqual([l for l in out.splitlines() if "flags" in l], ["   flags: garbled_text, underread"])


class ShowAndMarkChecks(_Base):
    def test_show_gives_the_row_tags_chunks_flags_and_source_object(self):
        d = self.ask({"v": 1, "op": "show", "doc_id": PLAN})["doc"]
        self.assertEqual(list(d), list(server.SHOW_KEYS) + ["tags", "chunks", "flags"] + list(FL.FIELDS) + ["mentions", "inside"])
        self.assertEqual((d["doc_id"], d["source"], d["path"], d["n_chunks"], d["extra"], d["tags"]),
                         (PLAN, "file", "garden/plan.md", 2, {"ext": "md"}, [["ws", "garden"]]))
        self.assertEqual([c["seq"] for c in d["chunks"]], [0, 1])
        self.assertEqual(set(d["chunks"][0]), {"seq", "date", "text", "redactions", "place"})
        one = self.ask({"v": 1, "op": "show", "doc_id": PLAN, "chunk": 1})["doc"]
        self.assertEqual([c["seq"] for c in one["chunks"]], [1])
        self.assertEqual(self.ask({"v": 1, "op": "show", "doc_id": PLAN, "chunk": 9})["doc"]["chunks"], [])
        self.assertEqual(self.ask({"v": 1, "op": "show", "doc_id": NOTES_MD})["doc"]["flags"],
                         ["garbled_text", "underread"])
        note = self.ask({"v": 1, "op": "show", "doc_id": NOTE})["doc"]
        self.assertEqual(note["note"], {"folder": "Notes"})
        row = self.ask({"v": 1, "op": "show", "doc_id": ROW_A})["doc"]
        if _owner.HAVE:                    # a purchase row's object comes from a purchase reader plug-in
            self.assertEqual(row["row"]["key"], "1001-1")
        else:                              # without it the document still shows, with no row object
            self.assertEqual((row["doc_id"], row["source"]), (ROW_A, "purchase"))
            self.assertNotIn("row", row)
        by_path = self.ask({"v": 1, "op": "show", "doc_id": unicodedata.normalize("NFD", "garden/plan.md")})["doc"]
        self.assertEqual(by_path["doc_id"], PLAN)
        self.assertEqual(self.ask({"v": 1, "op": "show", "doc_id": SESSION[:8]})["doc"]["doc_id"], CONVO)
        missing = self.ask({"v": 1, "op": "show", "doc_id": "file:nope.md"})
        self.assertEqual(missing, {"ok": True, "doc": None})
        for bad in ({}, {"doc_id": ""}, {"doc_id": 3}, {"doc_id": PLAN, "chunk": "1"}, {"doc_id": PLAN, "chunk": True}):
            self.assertEqual(self.ask(dict(bad, v=1, op="show"))["error"], "bad-request", bad)

    def test_half_a_surrogate_pair_is_a_bad_request(self):
        half = "\\ud83d"                                # as JSON writes it: Python's own text can't be sent
        with inproc_server() as srv:
            for req in ('{"v": 1, "op": "search", "mode": "exact", "query": "a%s"}', '{"v": 1, "op": "a%s"}',
                        '{"v": 1, "op": "show", "doc_id": "file:a%s"}', '{"v": 1, "op": "ping", "a%s": 1}'):
                for text, error in ((half, "bad-request"), (half + "\\ude00", None)):
                    a, b = socket.socketpair()
                    with a, b:
                        a.sendall((req % text + "\n").encode("ascii"))
                        srv.handle(b)
                        got = json.loads(a.recv(1 << 16).decode("utf-8"))
                    self.assertIn(got.get("error"), (error, "unknown-op") if error is None else (error,), req)

    def test_a_hidden_document_reads_as_missing(self):
        with mock.patch.object(server.Server, "visible", staticmethod(lambda row, owner: row[0] != NOTE)):
            for peer in (OWNER, OTHER):
                hidden = self.ask({"v": 1, "op": "show", "doc_id": NOTE}, peer)
                self.assertEqual(hidden, self.ask({"v": 1, "op": "show", "doc_id": "note:NOPE"}, peer))
                self.assertEqual(hidden, {"ok": True, "doc": None})
            self.assertEqual(self.ask({"v": 1, "op": "show", "doc_id": PLAN}, OTHER)["doc"]["doc_id"], PLAN)

    def test_anyone_else_gets_named_fields_and_no_folder_of_the_owners(self):
        folder, slug = "/Volumes/Made up/Garden plans", "-Volumes-Made-up-Garden-plans"
        sid = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
        convo, page = "convo:" + sid, "page:https://example.com/thimble"
        db = C.open_index()
        add_doc(db, convo, "convo", "Thimbles", ["Session: Thimbles\nthe walnut thimble"], path="%s/%s.jsonl" % (slug, sid),
                extra={"project": slug, "cwd": folder}, ws=[slug], sessions=[sid])
        add_doc(db, page, "page", "Thimble care", ["Page: Thimble care\nwalnut thimble care"],
                path="https://example.com/thimble", sessions=[sid],
                extra={"url": "https://example.com/thimble", "origin": folder, "snapshot": folder + "/t.html"})
        db.commit()
        db.close()
        for ref, keys in ((convo, {"id", "short"}), (page, {"url", "fetched_at", "sessions"})):
            mine, theirs = (self.ask({"v": 1, "op": "show", "doc_id": ref}, peer)["doc"] for peer in (OWNER, OTHER))
            self.assertIn(folder, json.dumps(mine))
            self.assertNotIn(folder, json.dumps(theirs))
            self.assertNotIn(slug, json.dumps(theirs))
            self.assertEqual((theirs["chunks"], theirs["extra"], theirs["tags"]), (mine["chunks"], {}, []))
            field = "session" if ref == convo else "page"
            self.assertEqual(set(theirs[field]), keys)
            self.assertEqual(set(theirs), set(server.DOC_FOR_OTHERS) | {"extra", "tags", field})
        mine, theirs = (self.exact("walnut thimble", peer) for peer in (OWNER, OTHER))
        self.assertEqual([r["doc_id"] for r in theirs["results"]], [r["doc_id"] for r in mine["results"]])
        self.assertEqual({r["doc_id"] for r in theirs["results"]}, {convo, page})
        self.assertIn(slug, json.dumps(mine))
        for hidden in (folder, slug):
            self.assertNotIn(hidden, json.dumps(theirs))
        self.assertIn("Thimbles", client.format_results(theirs), "the command line reads what is left")
        for r in theirs["results"]:
            self.assertEqual(set(r), set(server.RESULT_FOR_OTHERS) | set(server.SOURCE_FOR_OTHERS))

    def test_a_key_nobody_named_stays_with_the_owner(self):
        r = {"doc_id": "x:1", "source": "x", "title": "t", "new_key": 1, "x": {"folder": "f"}, "note": {"folder": "n", "at": 1}}
        want = {"doc_id": "x:1", "source": "x", "title": "t", "note": {"folder": "n"}}
        self.assertEqual(server._for_others("search", {"ok": True, "results": [r]})["results"], [want])
        self.assertEqual(server._for_others("show", {"ok": True, "doc": r})["doc"], dict(want, extra={}, tags=[]))

    def test_why_there_are_no_vectors_is_told_to_the_owner_only(self):
        req = {"v": 1, "op": "search", "query": "quokka", "mode": "fast"}
        with mock.patch.object(server, "exact_only_profile", return_value=False), \
                mock.patch.object(server.Server, "no_vectors_why", return_value="no venv at /Volumes/Made up/venv"):
            self.assertIn("/Volumes/Made up", self.ask(req)["detail"])
            self.assertEqual(self.ask(req, OTHER), {"ok": False, "error": "no-vectors"})

    def test_mark_records_an_outcome(self):
        sid = self.exact('"quokka lantern"', session_id=SESSION)["search_id"]
        r = self.ask({"v": 1, "op": "mark", "search_id": sid, "outcome": "used", "docs": ["1"], "asker": "qa"})
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["search_id"], r["outcome"], r["ranks"]), (sid, "used", [1]))
        db = searchlog.open_log(readonly=True)
        try:
            self.assertEqual(db.execute("SELECT outcome, inferred, by FROM outcomes WHERE search_id=?", (sid,)).fetchall(),
                             [("used", 0, "qa")])
        finally:
            db.close()
        r = self.ask({"v": 1, "op": "mark", "search_id": "last", "outcome": "not-it", "found": SESSION[:8],
                      "asker": "qa", "session_id": SESSION})
        self.assertEqual((r["search_id"], r["doc_ids"]), (sid, [CONVO]))
        r = self.ask({"v": 1, "op": "mark", "search_id": "last", "outcome": "not-it", "asker": "nobody", "session_id": ""})
        self.assertEqual(r["error"], "bad-request")
        self.assertIn("no earlier search", r["detail"])
        r = self.ask({"v": 1, "op": "mark", "search_id": sid, "outcome": "used", "docs": ["9"], "asker": "qa"})
        self.assertIn("there is no #9", r["detail"])
        for bad in ({"outcome": "used"}, {"search_id": True, "outcome": "used"}, {"search_id": sid, "outcome": "liked"},
                    {"search_id": sid, "outcome": "used", "docs": "1"}):
            self.assertEqual(self.ask(dict(bad, v=1, op="mark"))["error"], "bad-request", bad)
        r = self.ask({"v": 1, "op": "mark", "search_id": sid, "outcome": "reworded"}, OTHER)
        self.assertEqual(r, {"ok": False, "error": "bad-request", "detail": "no search %d in the log" % sid},
                         "anyone else's mark: as for a search the log doesn't hold")


class StatusChecks(_Base):
    def test_the_owners_status_carries_what_status_shows(self):
        from hayfind import cmd_status
        st = self.ask({"v": 1, "op": "status"})
        for k in ("pid", "mode", "loaded", "matrix", "gpu_owner", "tree_hash"):
            self.assertIn(k, st)
        want = json.loads(json.dumps(cmd_status.gather_status(scan=False), ensure_ascii=False, default=str))
        got = st["status"]
        self.assertEqual(got["index"]["documents"], want["index"]["documents"])
        self.assertEqual((got["index"]["chunks"], got["index"]["index_gen"]), (want["index"]["chunks"], "7"))
        self.assertEqual(got["index"]["documents"]["purchase"], {"live": 2})
        for k in ("readers", "vectors", "runs", "log", "pages", "redactions"):
            self.assertEqual(got[k], want[k], k)
        self.assertEqual(got["server"], {}, "its own state is the rest of the answer")
        more = {"installed": [], "refused": [], "off": ["note"], "missing": ["sundial"]}
        with mock.patch.object(cmd_status, "_readers", return_value=more):
            self.assertEqual(self.ask({"v": 1, "op": "status"})["status"]["readers"], more,
                             "the readers block passes through as status has it (the switched-off sources too)")
        self.assertEqual(self.ask({"v": 1, "op": "status"}, OTHER), {"ok": True, "v": 1, "up": True})
        with mock.patch.object(cmd_status, "gather_status", side_effect=RuntimeError("an unreadable index")):
            r = self.ask({"v": 1, "op": "status"})
        self.assertEqual((r["ok"], r["status"], r["status_error"]), (True, None, "RuntimeError: an unreadable index"))

    def test_status_never_waits_for_the_server_itself(self):
        """The server answers one connection at a time, so status must not ask its own socket for its status:
        here a socket at the direct path that never answers, which a request would wait 5 s on."""
        from hayfind import cmd_status
        C.P.run.mkdir(mode=0o700, parents=True, exist_ok=True)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(C.P.sock_direct))
        sock.listen(4)
        real = client.request
        try:
            t0 = time.monotonic()
            r = self.ask({"v": 1, "op": "status"})
            self.assertLess(time.monotonic() - t0, 3)
            t0 = time.monotonic()
            self.assertEqual(cmd_status.gather_status(scan=False, server=False)["server"], {},
                             "status's own server=False leaves its server block out")
            self.assertLess(time.monotonic() - t0, 3)
        finally:
            sock.close()
            os.unlink(str(C.P.sock_direct))
        self.assertIs(client.request, real, "the client is as it was")
        self.assertEqual(r["status"]["server"], {})
        self.assertEqual(r["status"]["index"]["index_gen"], "7")
        calls = []

        def gather(scan=True, server=True):          # a gather_status that can leave its server block out
            calls.append((scan, server, client.request is real))
            return {"index": None, "server": {"direct": "asked"}}
        with mock.patch.object(cmd_status, "gather_status", gather):
            r = self.ask({"v": 1, "op": "status"})
        self.assertEqual(calls, [(False, False, True)])
        self.assertEqual(r["status"], {"index": None, "server": {}})


class ForgetChecks(_Base):
    def forget(self, ref, peer=OWNER):
        return self.ask({"v": 1, "op": "forget", "doc_id": ref}, peer)

    def test_forget_gives_the_owner_ok_and_removes_the_document(self):
        before = index_rows("SELECT COUNT(*) FROM fts WHERE fts MATCH ?", "marmalade")[0][0]
        self.assertEqual(before, 1)
        r = self.forget(PLAN)
        self.assertEqual(r, {"ok": True, "doc_id": PLAN, "source": "file", "path": "garden/plan.md",
                             "skipped_by": "path", "chunks_deleted": 2})
        for table in ("documents", "chunks", "doc_tags", "doc_producer"):
            self.assertEqual(index_rows("SELECT COUNT(*) FROM %s WHERE doc_id=?" % table, PLAN), [(0,)], table)
        self.assertEqual(index_rows("SELECT COUNT(*) FROM fts WHERE fts MATCH ?", "marmalade"), [(0,)])
        self.assertEqual(index_rows("SELECT path, doc_id FROM forgotten"), [("garden/plan.md", PLAN)])
        self.assertEqual(index_rows("SELECT value FROM meta WHERE key='index_gen'"), [("8",)])
        self.assertEqual(self.forget(PLAN), {"ok": True, "doc_id": None}, "gone: nothing matches")
        self.assertEqual(self.ask({"v": 1, "op": "show", "doc_id": PLAN}), {"ok": True, "doc": None})
        self.assertNotIn(PLAN, [x["doc_id"] for x in self.exact('"marmalade jars"')["results"]])
        self.assertEqual(index_rows("SELECT COUNT(*) FROM documents"), [(7,)], "nothing else went")

    def test_rows_and_pathless_documents_are_forgotten_by_doc_id_whatever_shares_the_path(self):
        db = C.open_index()
        add_doc(db, SOLO, "purchase", "brass hinge",
                ["Purchase: Kettleworks · 2026-05-10 · shop/solo.csv\norder_number: 7-1\nname: brass hinge"],
                path="shop/solo.csv", extra={"store": "Kettleworks", "file": "shop/solo.csv", "row_key": "7-1"})
        db.commit()
        db.close()
        r = self.forget(ROW_A)
        self.assertEqual((r["skipped_by"], r["path"]), ("doc_id", "shop/orders.csv"))
        self.assertEqual(index_rows("SELECT COUNT(*) FROM documents WHERE doc_id=?", ROW_B), [(1,)])
        self.assertEqual(self.forget(ROW_B)["skipped_by"], "doc_id", "the last row left in its file too")
        self.assertEqual(self.forget(SOLO)["skipped_by"], "doc_id", "the only row of its file too")
        self.assertEqual(self.forget(NOTE)["skipped_by"], "doc_id")
        self.assertEqual(sorted(index_rows("SELECT path, doc_id FROM forgotten"), key=lambda x: x[1]),
                         [(None, NOTE), (None, ROW_A), (None, ROW_B), (None, SOLO)])
        r = self.forget(CONVO)
        self.assertEqual(r["skipped_by"], "path")
        self.assertEqual(index_rows("SELECT session_id FROM links"), [(OTHER_SESSION,)])
        self.assertEqual(index_rows("SELECT session_id FROM session_files"), [(OTHER_SESSION,)])
        db = C.open_index()
        try:
            ids, paths = L._forgotten(db)
        finally:
            db.close()
        self.assertEqual((ids, paths), (frozenset({ROW_A, ROW_B, SOLO, NOTE, CONVO}),
                                        frozenset({"-proj/%s.jsonl" % SESSION})))
        stats = __import__("collections").Counter()

        def scan(ctx):                          # what the rows reader yields for both files the next time
            for doc_id, rel in ((ROW_A, "shop/orders.csv"), (ROW_B, "shop/orders.csv"), (SOLO, "shop/solo.csv"),
                                ("row:shop/orders.csv#1003-1", "shop/orders.csv"), ("row:shop/solo.csv#8-1", "shop/solo.csv")):
                yield C.Doc(doc_id=doc_id, source="purchase", title="t", date=None, date_last=None, path=rel,
                            content_hash="h", source_key="k", chunks=[])
        f = L._Unforgotten(types.SimpleNamespace(__name__="qa.rows", scan=scan), ids, paths, stats)
        self.assertEqual([x.doc_id for x in f.scan(None)], ["row:shop/orders.csv#1003-1", "row:shop/solo.csv#8-1"],
                         "a new row in either file is still collected")
        self.assertEqual(stats["forgotten_skipped"], 3)

    def test_a_forgotten_page_is_never_fetched_again_and_its_snapshots_go(self):
        url_norm, other = PAGE.split(":", 1)[1], "https://example.com/kites"
        names = {"old": "example.com-quokka-aaaa1111.md", "now": "example.com-quokka-aaaa1111-20260501T100000.md",
                 "theirs": "example.com-kites-bbbb2222.md"}
        C.P.snap.mkdir(parents=True, exist_ok=True)
        for name in names.values():
            (C.P.snap / name).write_text("---\ntitle: t\n---\nquokka lantern care\n", encoding="utf-8")
        outside = C.HOME / "outside.md"
        outside.write_text("not a snapshot\n", encoding="utf-8")
        with open(str(C.P.manifest), "w", encoding="utf-8") as fh:
            for u, name in ((url_norm, names["old"]), (url_norm, names["now"]), (other, names["theirs"]),
                            (url_norm, names["theirs"]), (url_norm, "../outside.md")):
                fh.write(json.dumps({"url_norm": u, "url": u, "status": "ok", "snapshot": name}) + "\n")
            fh.write("not json\n")
        db = C.open_index()
        for u, status, name in ((url_norm, "error", names["now"]), (other, "ok", names["theirs"])):
            db.execute("INSERT INTO pages(url_norm, url, status, snapshot, fetched_at, attempts, next_try) "
                       "VALUES (?, ?, ?, ?, ?, 1, ?)", (u, u, status, name, C.now_iso(), "2026-01-01T00:00:00+00:00"))
        db.commit()
        db.close()
        from hayfind import fetch

        def picked():
            db = C.open_index(readonly=True)
            try:
                return [x["url_norm"] for x in fetch._select(db, True, True)]
            finally:
                db.close()
        self.assertIn(url_norm, picked(), "a failed fetch is tried again")
        C.P.run.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(str(C.P.run / "pages.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            r = self.forget(PAGE)
            self.assertEqual((r["error"], r["detail"]), ("busy", "a page fetch is running: forget once it has ended"))
            self.assertTrue(self.forget(NOTE)["ok"], "a page fetch holds back only a page's forget")
        finally:
            os.close(fd)
        self.assertEqual(index_rows("SELECT COUNT(*) FROM documents WHERE doc_id=?", PAGE), [(1,)])
        r = self.forget(PAGE)
        self.assertEqual((r["skipped_by"], r["path"], r["snapshots_deleted"]), ("path", "https://example.com/quokka", 2))
        self.assertEqual(index_rows("SELECT status, reason, snapshot, next_try FROM pages WHERE url_norm=?", url_norm),
                         [("skipped", "forgotten", None, None)])
        self.assertEqual(index_rows("SELECT status, snapshot FROM pages WHERE url_norm=?", other), [("ok", names["theirs"])])
        self.assertEqual(sorted(p.name for p in C.P.snap.iterdir()), [names["theirs"]])
        self.assertTrue(outside.exists(), "only a snapshot name under pages/snap/ is ever removed")
        self.assertNotIn(url_norm, picked(), "no fetch selects it again")

    def test_a_forget_leaves_the_index_readable_on_the_system_python(self):
        """The writers of the index (collect, fetch) run on /usr/bin/python3, whose SQLite leaves -wal and -shm
        beside it; Apple's SQLite can't open it read-only without them, and the venv's deletes them on its last
        close. A forget in the server (the venv, under test_v) keeps them."""
        def files():
            return sorted(p.name for p in C.P.index_db.parent.iterdir() if p.name.startswith("index.db"))
        w = written_as_in_production()
        self.assertEqual(w.returncode, 0, w.stderr[-1500:])
        self.assertEqual(files(), ["index.db", "index.db-shm", "index.db-wal"], "as the system Python leaves it")
        self.assertTrue(self.forget(PLAN)["ok"])
        self.assertEqual(files(), ["index.db", "index.db-shm", "index.db-wal"])
        r = system_python("from hayfind import common as C\ndb = C.open_index(readonly=True)\n"
                          "print(db.execute('SELECT COUNT(*) FROM documents').fetchone()[0])\ndb.close()")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "7"), r.stderr[-1500:])
        st = subprocess.run(["/usr/bin/python3", "-I", "-B", str(LIBEXEC / "hayfind"), "status", "--json", "--no-scan"],
                            env=client.spawn_env(), cwd=str(C.HOME), capture_output=True, text=True, timeout=120)
        self.assertEqual(st.returncode, 0, st.stderr[-1500:])
        self.assertEqual(json.loads(st.stdout)["index"]["index_gen"], "8")

    def test_forget_waits_for_a_running_collect_and_refuses_bad_requests(self):
        C.P.run.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(str(C.P.collect_lock), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            r = self.forget(PLAN)
        finally:
            os.close(fd)
        self.assertEqual(r["error"], "busy")
        self.assertEqual(index_rows("SELECT COUNT(*) FROM documents WHERE doc_id=?", PLAN), [(1,)])
        for bad in ({}, {"doc_id": ""}, {"doc_id": ["x"]}):
            self.assertEqual(self.ask(dict(bad, v=1, op="forget"))["error"], "bad-request", bad)
        self.assertTrue(self.forget(PLAN)["ok"], "and once the collect has ended")

    def test_the_forgotten_never_get_past_a_reader(self):
        stats = __import__("collections").Counter()

        def doc(doc_id, path):
            return C.Doc(doc_id=doc_id, source="x", title="t", date=None, date_last=None, path=path,
                         content_hash="h", source_key="k", chunks=[])

        def scan(ctx):
            yield doc(ROW_A, "shop/orders.csv")
            yield doc(ROW_B, "shop/orders.csv")
            yield doc("file:again.md", unicodedata.normalize("NFD", "gärden/plan.md"))
            yield C.Seen(NOTE)
            yield C.Seen("note:N2")
            yield KeyOnly(PLAN, "k2")
            yield C.EvictedDoc("file:moved.md", "gärden/plan.md")
        reader = types.SimpleNamespace(__name__="qa.reader", scan=scan)
        f = L._Unforgotten(reader, frozenset({ROW_A, NOTE, PLAN}), frozenset({"gärden/plan.md"}), stats)
        self.assertEqual(f.__name__, "qa.reader")
        kept = list(f.scan(None))
        self.assertEqual([getattr(x, "doc_id") for x in kept], [ROW_B, "note:N2"])
        self.assertEqual(stats["forgotten_skipped"], 5)


class CollectAfterForgetChecks(_Base):
    def setUp(self):
        _Base.setUp(self)
        wipe_home()                                       # collect builds its own index here
        roots = C.ROOTS.get("file") or []
        if not roots or not is_temp(roots[0]):           # it writes files there: only ever into a temp folder
            self.skipTest("no files root in a temp folder (the runner gives one)")
        self.root = Path(roots[0])
        self.made = []
        for rel, text in (("CLAUDE.md", "# Root\n\nThe root file the access probe reads in this invented tree.\n"),
                          ("qa-forget/one.md", "# One\n\nThe quokka lantern hangs behind the violet shed.\n"),
                          ("qa-forget/two.md", "# Two\n\nMarmalade jars line the second shelf of the pantry.\n")):
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if not p.exists():
                p.write_text(text, encoding="utf-8")
                self.made.append(p)

    def tearDown(self):
        for p in self.made:
            try:
                p.unlink()
            except OSError:
                pass
        shutil.rmtree(str(self.root / "qa-forget"), ignore_errors=True)

    def docs(self):
        return {r[0] for r in index_rows("SELECT doc_id FROM documents WHERE source='file'")}

    def test_the_next_collect_skips_what_was_forgotten(self):
        C.workstations(refresh=True)
        first = L.run(["file"])
        self.assertTrue(first["ok"], first)
        one, two = "file:qa-forget/one.md", "file:qa-forget/two.md"
        self.assertTrue({one, two} <= self.docs(), self.docs())
        r = self.ask({"v": 1, "op": "forget", "doc_id": one})
        self.assertEqual((r["ok"], r["doc_id"], r["skipped_by"]), (True, one, "path"))
        (self.root / "qa-forget" / "one.md").write_text("# One\n\nNow about a zebra kite instead.\n", encoding="utf-8")
        again = L.run(["file"])
        self.assertTrue(again["ok"], again)
        self.assertNotIn(one, self.docs())
        self.assertIn(two, self.docs())
        self.assertEqual(again["forgotten_skipped"], 1)
        self.assertEqual(again.get("docs_deleted", 0), 0)
        runs = index_rows("SELECT stats FROM runs WHERE kind='collect' ORDER BY rowid")
        self.assertEqual(json.loads(runs[-1][0])["forgotten_skipped"], 1)
        self.assertNotIn("forgotten_skipped", json.loads(runs[0][0]), "nothing forgotten: no count")


class CommandLineChecks(_Base):
    """The command line, in this process; its requests go to a server: one in this process over a socket pair,
    or one it spawned itself on this interpreter (the last test)."""

    def tearDown(self):
        info = C.P.run / "server.json"
        pid = None
        try:
            pid = int(json.loads(info.read_text())["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            client.request("shutdown", timeout_s=10, spawn=False)
        except client.ServerError:
            pass
        if pid is not None:
            t0 = time.monotonic()
            while time.monotonic() - t0 < 15:
                try:
                    os.kill(pid, 0)
                except OSError:
                    break
                time.sleep(0.1)
            else:
                os.kill(pid, signal.SIGKILL)
        os.environ.pop("HAYFIND_VENV_PYTHON", None)

    def test_search_show_mark_and_forget_through_the_server(self):
        with inproc_server():
            rc, out, err = run_cli(["search", '"violet shed"', "--exact", "--json", "--initiator", "claude"],
                                   clean_env())
            self.assertEqual(rc, 0, err)
            resp = json.loads(out)
            self.assertEqual((resp["mode_used"], resp["query"], resp["notes"]), ("exact", '"violet shed"', []))
            sid = resp["search_id"]
            rc, out, err = run_cli(["show", NOTE, "--json"], clean_env())
            self.assertEqual(rc, 0, err)
            d = json.loads(out)
            self.assertEqual(list(d)[:len(server.SHOW_KEYS) + 2], list(server.SHOW_KEYS) + ["tags", "chunks"])
            rc, out, err = run_cli(["show", PLAN], clean_env())
            self.assertEqual(rc, 0, err)
            self.assertIn("Marmalade jars", out)
            self.assertIn("folder tags: garden", out)
            rc, out, err = run_cli(["show", NOTES_MD], clean_env())
            self.assertIn("flags: garbled_text, underread", out)
            self.assertEqual(run_cli(["show", PLAN, "--chunk", "9"], clean_env())[0], 1)
            self.assertEqual(run_cli(["show", "file:nope.md"], clean_env())[0], 1)
            rc, out, err = run_cli(["mark", str(sid), "used", "1", "--json"], clean_env())
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out), {"search_id": sid, "outcome": "used", "doc_ids": [PLAN], "ranks": [1]})
            rc, _, err = run_cli(["mark", str(sid), "not-it", "--found", "zzz/none.md"], clean_env())
            self.assertEqual(rc, 5)
            self.assertIn("resolves to no document", err)
            self.assertEqual(run_cli(["search", "quokka", "--exact", "--source", "mail"], clean_env())[0], 2)
            rc, out, err = run_cli(["forget", PLAN, "--json"], clean_env())
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["skipped_by"], "path")
            self.assertEqual(run_cli(["forget", PLAN], clean_env())[0], 1, "nothing matches any more")
            rc, out, err = run_cli(["forget", PAGE], clean_env())
            self.assertEqual(rc, 0, err)
            self.assertIn("(1 chunk, 0 snapshots); collect skips it by its path", out)
            with mock.patch.dict(os.environ, {"HAYFIND_FAKE_PEER_UID": str(OTHER)}):
                rc, _, err = run_cli(["forget", NOTE], clean_env())
            self.assertEqual(rc, 5)
            self.assertIn("forbidden", err)
            with mock.patch.object(server.Server, "ensure_embedder", lambda s: busy_embedder()()):
                rc, out, err = run_cli(["search", '"zebra kite"', "--fallback-exact", "--json"], clean_env())
                self.assertEqual(rc, 0, err)
                self.assertEqual(json.loads(out)["notes"], [BENCH_NOTE])
                with mock.patch("hayfind.cmd_search.gpu_holder", return_value={"role": "bench", "pid": 1}):
                    rc, _, err = run_cli(["search", '"zebra kite"'], clean_env())
                self.assertEqual(rc, cli.EXIT_SERVER)
                self.assertIn("--fallback-exact", err)
        wipe_home()
        self.assertEqual(run_cli(["show", NOTE], clean_env())[0], 3)
        self.assertEqual(run_cli(["forget", NOTE], clean_env())[0], 3)
        self.assertEqual(run_cli(["search", "x", "--exact"], clean_env())[0], 3)

    def test_with_no_venv_the_server_runs_on_the_system_python(self):
        """search --exact, show, mark, forget and status with no venv: the command line starts the server on
        /usr/bin/python3, which answers them, and answers a search by meaning no-vectors (exit 4, or exact mode
        with --fallback-exact) without taking the GPU lock or making a vector folder."""
        missing = str(C.HOME / "no-venv" / "bin" / "python")
        os.environ["HAYFIND_VENV_PYTHON"] = missing          # tearDown stops the server and takes it out again
        w = written_as_in_production()                      # the server's SQLite is Apple's here
        self.assertEqual(w.returncode, 0, w.stderr[-1500:])
        gpu = Path(os.environ["HAYFIND_GPU_DIR"])
        before = sorted((p.name, p.stat().st_mtime_ns) for p in gpu.iterdir()) if gpu.is_dir() else []
        rc, out, err = run_cli(["search", '"violet shed"', "--exact", "--json", "--initiator", "claude"], clean_env())
        self.assertEqual(rc, 0, err)
        resp = json.loads(out)
        self.assertEqual((resp["via"], resp["mode_used"], resp["results"][0]["doc_id"]), ("direct", "exact", PLAN))
        rc, out, err = run_cli(["show", NOTE, "--json"], clean_env())
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["note"], {"folder": "Notes"})
        rc, out, err = run_cli(["mark", str(resp["search_id"]), "used", "1", "--json"], clean_env())
        self.assertEqual(rc, 0, err)
        rc, out, err = run_cli(["forget", ROW_A, "--json"], clean_env())
        self.assertEqual(rc, 0, err)
        rc, out, err = run_cli(["status", "--json", "--no-scan"], clean_env())
        self.assertEqual(rc, 0, err)
        direct = json.loads(out)["server"]["direct"]
        self.assertEqual((direct["ok"], direct["status"]["index"]["documents"]["purchase"]), (True, {"live": 1}))
        rc, _, err = run_cli(["search", "zebra", "kite"], clean_env())
        self.assertEqual(rc, cli.EXIT_SERVER)
        self.assertIn("no venv at %s: `hayfind setup --venv` makes it" % missing, err)
        rc, out, err = run_cli(["search", "zebra", "kite", "--fast", "--fallback-exact", "--json"], clean_env())
        self.assertEqual(rc, 0, err)
        resp = json.loads(out)
        self.assertEqual((resp["mode_used"], resp["notes"]),
                         ("exact", ["no venv at %s: `hayfind setup --venv` makes it; answered in exact mode"
                                    % missing]))
        self.assertEqual(run_cli(["search", "quokka", "--exact", "--source", "mail"], clean_env())[0], 2,
                         "a source nothing answers to is a usage error again")
        self.assertEqual(sorted((p.name, p.stat().st_mtime_ns) for p in gpu.iterdir()) if gpu.is_dir() else [], before,
                         "the GPU lock was never taken")
        self.assertFalse(C.P.vec_dir.exists())

    def test_a_profile_that_runs_no_embedder_gets_the_system_pythons_server(self):
        system = (Path(client.SYSTEM_PYTHON), True)
        with mock.patch.dict(os.environ, {"HAYFIND_VENV_PYTHON": sys.executable}):
            with mock.patch.object(client, "_exact_only_profile", return_value=True):
                self.assertEqual(client.server_python(), system)
            with mock.patch.object(client, "_exact_only_profile", return_value=False):
                self.assertEqual(client.server_python(), (Path(sys.executable), False))
        with mock.patch.dict(os.environ, {"HAYFIND_VENV_PYTHON": str(C.HOME / "no-venv" / "bin" / "python")}), \
                mock.patch.object(client, "_exact_only_profile", return_value=False):
            self.assertEqual(client.server_python(), system)
        fake = types.ModuleType("hayfind.tiers")          # the tiers' current(), as _exact_only_profile reads it
        with mock.patch.dict(sys.modules, {"hayfind.tiers": fake}):
            for current, want in ((lambda: {"exact_only": True}, True), (lambda: {"exact_only": False}, False),
                                  (lambda: {}, False)):
                fake.current = current
                self.assertEqual(client._exact_only_profile(), want)

    def test_the_command_line_never_opens_the_index_for_them(self):
        """search --exact, show, mark and forget, against a server the command line spawns itself on this
        interpreter: in this process neither sqlite3.connect nor open_index may run."""
        os.environ["HAYFIND_VENV_PYTHON"] = sys.executable
        opened = []

        def refuse(*a, **kw):
            opened.append(a[:1])
            raise AssertionError("the command line opened a database: %r" % (a[:1],))
        with mock.patch.object(sqlite3, "connect", refuse), mock.patch.object(C, "open_index", refuse), \
                mock.patch.object(searchlog, "open_log", refuse):
            rc, out, err = run_cli(["search", '"violet shed"', "--exact", "--json", "--initiator", "claude"],
                                   clean_env())
            self.assertEqual(rc, 0, err)
            resp = json.loads(out)
            self.assertEqual((resp["via"], resp["mode_used"]), ("direct", "exact"))
            self.assertNotIn(client.NOTE_DIRECT, resp["notes"])
            self.assertEqual(resp["results"][0]["doc_id"], PLAN)
            self.assertIn("flags", resp["results"][0])
            rc, out, err = run_cli(["show", NOTE, "--json"], clean_env())
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["note"], {"folder": "Notes"})
            rc, out, err = run_cli(["mark", str(resp["search_id"]), "used", "1", "--json"], clean_env())
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["doc_ids"], [PLAN])
            rc, out, err = run_cli(["forget", ROW_A, "--json"], clean_env())
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["skipped_by"], "doc_id")
            self.assertEqual(run_cli(["search", "quokka", "--exact", "--source", "mail"], clean_env())[0], 2)
        self.assertEqual(opened, [])
        self.assertEqual(index_rows("SELECT COUNT(*) FROM documents WHERE doc_id=?", ROW_A), [(0,)])


class SocketChecks(_Base):
    """A server spawned on this interpreter, asked over its own socket."""

    def setUp(self):
        _Base.setUp(self)
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait(10)

    def spawn(self, **extra):
        sock = str(C.P.run / "qa.sock")
        C.P.run.mkdir(mode=0o700, parents=True, exist_ok=True)
        C.P.logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        env = client.spawn_env()
        env.update(extra)
        log = open(str(C.P.logs / "qa-server.log"), "a")
        try:
            p = subprocess.Popen([sys.executable, str(LIBEXEC / "hayfind-run"), "server", "serve", "--bind", sock],
                                 env=env, stdout=log, stderr=subprocess.STDOUT, cwd=str(C.HOME))
        finally:
            log.close()
        self.procs.append(p)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 30:
            if p.poll() is not None:
                self.fail("the server exited (%s): %s" % (p.returncode, (C.P.logs / "qa-server.log").read_text()))
            if os.path.exists(sock):
                try:
                    if self.raw(sock, {"v": 1, "op": "ping"}).get("ok"):
                        return p, sock
                except OSError:
                    pass
            time.sleep(0.05)
        self.fail("the server never answered")

    @staticmethod
    def raw(sock, req):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(30)
        try:
            s.connect(sock)
            s.sendall((json.dumps(req) + "\n").encode())
            buf = b""
            while b"\n" not in buf:
                part = s.recv(65536)
                if not part:
                    break
                buf += part
        finally:
            s.close()
        return json.loads(buf.split(b"\n", 1)[0].decode())

    def test_over_a_real_socket(self):
        p, sock = self.spawn(HAYFIND_FAKE_PEER_UID=str(OTHER))
        self.assertEqual(self.raw(sock, {"op": "ping"}), PROTOCOL)
        self.assertEqual(self.raw(sock, {"v": "1", "op": "ping"}), PROTOCOL)
        self.assertEqual(self.raw(sock, {"v": 1, "op": "ping"}), {"ok": True, "pong": True, "v": 1})
        for op in OWNER_ONLY:
            self.assertEqual(self.raw(sock, {"v": 1, "op": op, "doc_id": PLAN}),
                             {"ok": False, "error": "forbidden", "op": op})
        self.assertIsNone(p.poll(), "a shutdown from someone else is refused")
        self.assertEqual(self.raw(sock, {"v": 1, "op": "status"}), {"ok": True, "v": 1, "up": True})
        r = self.raw(sock, {"v": 1, "op": "search", "query": '"violet shed"', "mode": "exact", "log": False})
        self.assertEqual((r["ok"], "timings" in r, r["results"][0]["doc_id"]), (True, False, PLAN))
        os.kill(p.pid, signal.SIGTERM)
        self.assertEqual(p.wait(15), 0)
        p, sock = self.spawn()                            # the owner, by the real getpeereid
        self.assertEqual(self.raw(sock, {"v": 1, "op": "ping"})["pid"], p.pid)
        self.assertEqual(self.raw(sock, {"v": 1, "op": "forget", "doc_id": NOTE})["doc_id"], NOTE)
        self.assertEqual(self.raw(sock, {"v": 1, "op": "shutdown"}), {"ok": True, "bye": True})
        self.assertEqual(p.wait(15), 0)
