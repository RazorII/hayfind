"""_switched_off_checks.py: an app that's switched off is hidden from every way in, which test_s_switched_off
(/usr/bin/python3) and test_v_switched_off (the venv) both run, each on its own interpreter.

What they hold the code to:
  * with conversations off, no search finds one: exact, by its words, with a scope that names every source, its
    folder or the conversations themselves, over MCP, and (on the venv) by meaning; show, mark and read answer as for
    a document that isn't there; Notes, a plug-in's source and one whose reader isn't installed are hidden alike, and a
    source whose reader is gone and that nobody switched off is found as before;
  * the filter comes before the ranking: ten hidden conversations on top cost no place, in the exact mode and by
    meaning;
  * a page only hidden conversations link to is hidden with them, and one that a visible document links to stays,
    without the names of the conversations;
  * it goes by the profile as it is: an index no run has touched since, a server and an MCP process that keep running;
    switched on again, everything is back without a collect, a conversation whose transcript has expired too;
  * a search that names only apps that are off says so, and one that names one beside another is answered with a note;
  * the page queue: nothing queued, fetched, fetched again or listed that only hidden conversations link to;
  * status names the app and how many of its entries are kept, and nothing is deleted.
Every document here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import collections
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

import _query_api_checks as Q              # noqa: E402  (the temp home, the invented index, the servers)
from _harness import LIBEXEC, SRC          # noqa: E402

from hayfind import cmd_mcp as MCP         # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import config                 # noqa: E402
from hayfind import exact                  # noqa: E402
from hayfind import fetch                  # noqa: E402
from hayfind import overview               # noqa: E402
from hayfind import removal                # noqa: E402
from hayfind import searchlog              # noqa: E402
from hayfind import sources as S           # noqa: E402

CHATS_OFF = ("Claude Code chats is switched off in hayfind, so this search leaves it out. "
             "`hayfind apps on chats --apply` brings it back.")
NOTES_OFF = ("Apple Notes is switched off in hayfind, so this search leaves it out. "
             "`hayfind apps on notes --apply` brings it back.")
SHARED = "page:https://example.com/shared"          # a conversation links to it, and so does a note
LOOSE = "page:https://example.com/loose"            # nothing links to it
GHOST = "ghost:1"                                   # a source no installed reader serves
ON = {"claude_transcripts": True, "apple_notes": True, "apple_reminders": True}


def given():
    try:
        with open(os.environ[config.ENV_PROFILE], encoding="utf-8") as f:
            return json.load(f)
    except (KeyError, OSError, ValueError):
        return {"contract": "profile", "contract_version": 1}


class _Base(object):
    def setUp(self):
        Q.wipe_home()
        for v in ("CLAUDE_CODE_SESSION_ID", "HAYFIND_ASKER", "HAYFIND_FAKE_PEER_UID"):
            os.environ.pop(v, None)
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-off-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        self.data = given()
        p = mock.patch.dict(os.environ, {config.ENV_PROFILE: str(self.dir / "profile.json")})
        p.start()
        self.addCleanup(p.stop)
        self.switch()
        Q.build_index()
        db = C.open_index()
        link = "INSERT INTO links(url_norm, session_id, kind, first_ts) VALUES (?, ?, 'pasted', '2026-05-10T10:00:00+00:00')"
        Q.add_doc(db, SHARED, "page", "Shared", ["Page: Shared · https://example.com/shared › \nshared quokka hints"],
                  path="https://example.com/shared", extra={"url": "https://example.com/shared"}, sessions=[Q.SESSION])
        Q.add_doc(db, LOOSE, "page", "Loose", ["Page: Loose · https://example.com/loose › \nloose quokka hints"],
                  path="https://example.com/loose", extra={"url": "https://example.com/loose"})
        Q.add_doc(db, GHOST, "ghost", "Ghost", ["Ghost: quokka ghost entry"])
        db.executemany(link, [("https://example.com/quokka", Q.SESSION), ("https://example.com/shared", Q.SESSION),
                              ("https://example.com/shared", Q.NOTE)])
        db.commit()
        db.close()
        self.before = self.rows()
        self.srv = Q.server.Server("bind", None, None, 600, 5, 0, 0)
        self.addCleanup(lambda: self.srv.gpu is not None and self.srv.gpu.release())

    def switch(self, **sources):
        """The person's switches: a new profile file, renamed into place as every writer of it does."""
        data = dict(self.data, sources=dict(ON, **sources))
        tmp = self.dir / "profile.new"
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(str(tmp), str(self.dir / "profile.json"))

    @staticmethod
    def rows():
        return {t: Q.index_rows("SELECT * FROM %s ORDER BY 1, 2" % t)
                for t in ("documents", "chunks", "links", "doc_tags")}

    ask = Q._Base.ask

    def search(self, query, mode="exact", sources=(), k=10, **scope):
        return self.ask({"v": 1, "op": "search", "query": query, "mode": mode, "k": k, "asker": "qa",
                         "initiator": "claude", "session_id": None, "scope": dict(scope, sources=list(sources))})

    def ids(self, *a, **kw):
        r = self.search(*a, **kw)
        self.assertTrue(r["ok"], r)
        return [x["doc_id"] for x in r["results"]]

    def shown(self, ref):
        return self.ask({"v": 1, "op": "show", "doc_id": ref})["doc"]


class SearchChecks(_Base):
    def test_no_exact_search_finds_a_conversation_that_is_off(self):
        everything = sorted(self.ids("quokka", k=50))
        self.assertIn(Q.CONVO, everything)
        self.switch(claude_transcripts=False)
        want = sorted(set(everything) - {Q.CONVO, Q.PAGE, LOOSE})
        self.assertEqual(sorted(self.ids("quokka", k=50)), want)
        self.assertEqual(sorted(self.ids('"quokka lantern"', k=50)), [Q.PLAN], "a phrase")
        self.assertEqual(sorted(self.ids("which quokka is brightest", k=50)), want, "ranked by the words")
        self.assertEqual(sorted(self.ids("quokka", sources=S.names(), k=50)), want, "how the command line asks for all")
        self.assertEqual(self.ids("quokka", since="2026-05-01", ws=["garden"]), [Q.PLAN])

    def test_the_exact_module_hides_it_whoever_calls(self):
        self.switch(claude_transcripts=False)
        db = C.open_index(readonly=True)
        try:
            got = [r["doc_id"] for r in exact.exact_search(db, "quokka", C.Scope(), k=50)]
            folder = [r["doc_id"] for r in exact.exact_search(db, "quokka", C.Scope(paths=["-proj"]), k=50)]
        finally:
            db.close()
        self.assertIn(Q.PLAN, got)
        self.assertNotIn(Q.CONVO, got)
        self.assertEqual(folder, [], "a search in the conversations' own folder (a folder only ever holds files)")

    def test_a_search_that_names_it_says_that_it_is_off(self):
        self.switch(claude_transcripts=False, apple_notes=False)
        for mode in ("exact", "fast", "full"):
            for word in ("convo", "chats", "Chat"):
                self.assertEqual(self.search("quokka", mode=mode, sources=[word]),
                                 {"ok": False, "error": "bad-request", "detail": CHATS_OFF}, (mode, word))
        self.assertEqual(self.search("quokka", sources=["note", "convo"])["detail"], NOTES_OFF + " " + CHATS_OFF)
        r = self.search("quokka", sources=["convo", "file"])
        self.assertEqual([x["doc_id"] for x in r["results"]], [Q.PLAN])
        self.assertIn(CHATS_OFF, r["notes"])
        self.assertNotIn(CHATS_OFF, self.search("quokka")["notes"], "a plain search says nothing of it")
        self.assertIn("unknown source", self.search("quokka", sources=["nonsense"])["detail"])
        with Q.inproc_server():
            rc, _out, err = Q.run_cli(["search", "--exact", "--source", "chats", "quokka"], Q.clean_env())
        self.assertEqual(rc, 2)
        self.assertIn(CHATS_OFF, err)

    def test_ten_hidden_conversations_on_top_cost_no_place(self):
        db = C.open_index()
        for i in range(C.POOL + 10):
            Q.add_doc(db, "convo:%08d-1111-4111-8111-111111111111" % i, "convo", "T", ["wombat " * 30])
        for i in range(10):
            Q.add_doc(db, "file:w/%d.md" % i, "file", "%d.md" % i, ["the wombat and %d other words here" % i],
                      path="w/%d.md" % i)
        db.commit()
        db.close()
        self.assertTrue(all(d.startswith("convo:") for d in self.ids("wombat")), "they are on top")
        self.switch(claude_transcripts=False)
        self.assertEqual(sorted(self.ids("wombat")), ["file:w/%d.md" % i for i in range(10)])

    def test_notes_a_plug_in_and_a_source_without_a_reader(self):
        self.assertIn(GHOST, self.ids("quokka", k=50), "a reader that's gone hides nothing by itself")
        self.assertEqual(self.ids("koi"), [Q.NOTE])
        self.switch(apple_notes=False, ghost=False)
        self.assertEqual(self.ids("koi"), [])
        self.assertIsNone(self.shown(Q.NOTE))
        got = self.ids("quokka", k=50)
        self.assertNotIn(GHOST, got)
        self.assertIn(Q.CONVO, got)
        self.assertEqual({Q.PAGE, SHARED, LOOSE} - set(got), set(), "conversations are on: every page as before")
        self.assertIn("unknown source", self.search("quokka", sources=["ghost"])["detail"])
        self.assertEqual(self.shown(SHARED)["page"]["sessions"], [Q.SESSION])

    def test_the_profile_decides_before_any_collect_and_again_when_it_is_on(self):
        db = C.open_index()
        db.execute("UPDATE documents SET state='missing' WHERE doc_id=?", (Q.CONVO,))      # its transcript expired
        db.commit()
        db.close()
        self.before = self.rows()
        want = self.search("quokka", k=50)["results"]
        for off in (False, True):
            self.switch(claude_transcripts=not off)
            self.assertEqual(Q.CONVO in self.ids("quokka", k=50), not off)
        self.switch()
        self.assertEqual(self.search("quokka", k=50)["results"], want, "all of it is back, as it was")
        self.assertEqual(self.rows(), self.before, "and nothing in the index moved")

    def test_a_profile_that_cant_be_read_shows_nothing(self):
        (self.dir / "profile.json").write_text("{", encoding="utf-8")
        self.assertFalse(self.search("quokka")["ok"])
        self.assertFalse(self.ask({"v": 1, "op": "show", "doc_id": Q.CONVO})["ok"])


class ShowAndMarkChecks(_Base):
    def test_show_answers_as_for_a_document_that_isnt_there(self):
        refs = (Q.CONVO, Q.SESSION, Q.SESSION[:8], "/x/%s.jsonl" % Q.SESSION, Q.PAGE, "https://example.com/quokka", LOOSE)
        for ref in refs:
            self.assertIsNotNone(self.shown(ref), ref)
        self.switch(claude_transcripts=False)
        for ref in refs:
            self.assertEqual(self.ask({"v": 1, "op": "show", "doc_id": ref}), {"ok": True, "doc": None}, ref)
            self.assertEqual(self.ask({"v": 1, "op": "show", "doc_id": ref, "chunk": 0}), {"ok": True, "doc": None})
        self.assertIsNotNone(self.shown(Q.PLAN))

    def test_a_page_a_visible_document_links_to_stays_without_the_conversations(self):
        self.assertEqual(self.shown(SHARED)["page"]["sessions"], [Q.SESSION])
        self.switch(claude_transcripts=False)
        d = self.shown(SHARED)
        self.assertEqual(d["page"]["sessions"], [])
        self.assertNotIn(Q.SESSION, json.dumps(d))
        r = self.search("shared")
        self.assertEqual([x["doc_id"] for x in r["results"]], [SHARED])
        self.assertNotIn(Q.SESSION, json.dumps(r))
        self.switch(claude_transcripts=False, apple_notes=False)
        self.assertIsNone(self.shown(SHARED), "the note is hidden now too")

    def test_mark_knows_no_hidden_document(self):
        sid = self.search("quokka")["search_id"]
        self.switch(claude_transcripts=False)
        for ref in (Q.CONVO, Q.SESSION, "https://example.com/quokka"):
            for kw in ({"outcome": "used", "docs": [ref]}, {"outcome": "not-it", "found": ref}):
                r = self.ask(dict(kw, v=1, op="mark", search_id=sid))
                self.assertEqual((r["ok"], r["error"]), (False, "bad-request"), (ref, r))
                self.assertIn("resolves to no document", r["detail"])
        self.assertTrue(self.ask({"v": 1, "op": "mark", "search_id": sid, "outcome": "used", "docs": [Q.PLAN]})["ok"])

    def test_mark_by_place_names_no_hidden_document(self):
        r = self.search("quokka", k=50)
        place = {x["doc_id"]: str(x["rank"]) for x in r["results"]}

        def mark(doc):
            return self.ask({"v": 1, "op": "mark", "search_id": r["search_id"], "outcome": "used",
                             "docs": [place[doc]], "asker": "qa"})
        self.switch(claude_transcripts=False)
        for doc in (Q.CONVO, Q.PAGE):
            got = mark(doc)
            self.assertEqual((got["ok"], got["error"]), (False, "bad-request"), got)
            self.assertEqual(got["detail"], "result %s of search %d isn't shown any more" % (place[doc], r["search_id"]))
        self.assertEqual(mark(Q.PLAN)["doc_ids"], [Q.PLAN])
        db = searchlog.open_log(readonly=True)
        try:
            self.assertEqual([json.loads(d) for (d,) in db.execute("SELECT doc_ids FROM outcomes")], [[Q.PLAN]])
        finally:
            db.close()
        self.switch()
        self.assertEqual(mark(Q.CONVO)["doc_ids"], [Q.CONVO], "on again: as before")

    def late(self, owner, name):
        """Whatever `name` does takes long enough for chats to be switched off meanwhile."""
        real = getattr(owner, name)

        def slow(*a, **kw):
            out = real(*a, **kw)
            self.switch(claude_transcripts=False)
            return out
        return mock.patch.object(owner, name, slow)

    def refused(self, r):
        self.assertEqual((r["ok"], r.get("error"), r.get("retry")), (False, "restarting", True), r)
        self.assertNotIn(Q.SESSION, json.dumps(r))
        self.assertEqual(self.srv.stop, "the profile changed since this server started", "so a new one is asked")
        self.srv.stop = None

    def test_switched_off_while_an_exact_search_or_a_show_is_answered(self):
        ask = {"v": 1, "op": "search", "query": "quokka", "mode": "exact", "k": 50, "asker": "qa", "scope": {}}
        for owner, name in ((exact, "exact_groups"), (exact, "results")):
            self.switch()
            with self.late(owner, name):
                self.refused(self.ask(ask))
        self.assertFalse(C.P.log_db.exists() and searchlog.recent(5), "and no such answer is logged")
        for ref in (Q.CONVO, Q.PAGE):
            self.switch()
            with self.late(C, "resolve_doc"):
                self.refused(self.ask({"v": 1, "op": "show", "doc_id": ref}))
        self.switch(claude_transcripts=False)
        with self.late(exact, "results"):                 # chats were off all along: nothing to take back
            self.assertTrue(self.ask(ask)["ok"])
        self.assertIsNone(self.srv.stop)

    def test_a_search_logs_no_hidden_document(self):
        self.switch(claude_transcripts=False)
        self.search("quokka", k=50)
        db = searchlog.open_log(readonly=True)
        try:
            row = db.execute("SELECT vec_top, shown FROM searches").fetchone()
        finally:
            db.close()
        for hidden in (Q.SESSION, Q.PAGE, LOOSE):
            self.assertNotIn(hidden, "".join(row))


class McpChecks(_Base):
    def tool(self, srv, name, **args):
        r = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
        return r["result"]["isError"], r["result"]["content"][0]["text"]

    def test_search_and_read_in_a_process_that_keeps_running(self):
        srv = MCP.Server(asker="mcp", log=False, err=io.StringIO())
        with Q.inproc_server():
            self.assertIn(Q.CONVO, self.tool(srv, "search", query="quokka", mode="exact")[1])
            self.assertFalse(self.tool(srv, "read", id=Q.CONVO)[0])
            self.switch(claude_transcripts=False)
            bad, text = self.tool(srv, "search", query="quokka", mode="exact")
            self.assertFalse(bad)
            self.assertIn(Q.PLAN, text)
            self.assertNotIn(Q.SESSION, text)
            self.assertNotIn("example.com/quokka", text)
            for doc in (Q.CONVO, Q.PAGE):
                bad, text = self.tool(srv, "read", id=doc)
                self.assertTrue(bad)
                self.assertIn("No document has that id", text)
            bad, text = self.tool(srv, "search", query="quokka", mode="exact", sources=["convo"])
            self.assertTrue(bad)
            self.assertIn(CHATS_OFF, text)

    def test_a_profile_that_cant_be_read_is_named(self):
        """The server can't answer then, and none can start: the tool says why, not that a server isn't running."""
        srv = MCP.Server(asker="mcp", log=False, err=io.StringIO())
        want = "hayfind answers nothing while its settings file can't be read ("
        with Q.inproc_server():
            (self.dir / "profile.json").write_text("{", encoding="utf-8")
            for name, args in (("search", {"query": "quokka", "mode": "exact"}), ("read", {"id": Q.CONVO})):
                bad, text = self.tool(srv, name, **args)
                self.assertTrue(bad)
                self.assertIn(want, text)
                self.assertIn("Run `hayfind doctor` in Terminal.", text)
        unreachable = MCP._no_server(Q.client.ServerError("the server isn't running"))
        self.assertIn(want, str(unreachable))
        self.assertIn(want, str(MCP._refused({"ok": False, "error": "restarting"}, "search")))
        self.switch()
        self.assertNotIn(want, str(MCP._no_server(Q.client.ServerError("the server isn't running"))))
        self.assertIn("restarting with new settings", str(MCP._refused({"ok": False, "error": "restarting"}, "search")))

    def test_switched_off_while_a_server_and_an_mcp_process_run(self):
        """Two real processes. The server leaves when the profile moves (its next search is answered `restarting`)
        and is started again as launchd does; the MCP process is the same one throughout."""
        sock = str(C.P.sock_direct)
        C.P.run.mkdir(mode=0o700, parents=True, exist_ok=True)
        C.P.logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        env = dict(Q.client.spawn_env(), HAYFIND_PROFILE=os.environ[config.ENV_PROFILE], PYTHONPATH=str(SRC))
        procs = []

        def start():
            with contextlib.suppress(FileNotFoundError):
                os.unlink(sock)
            with open(str(C.P.logs / "off.log"), "a") as log:
                procs.append(subprocess.Popen([sys.executable, str(LIBEXEC / "hayfind-run"), "server", "serve", "--bind",
                                               sock], env=env, stdout=log, stderr=log, cwd=str(C.HOME)))
            end = time.monotonic() + 60
            while time.monotonic() < end and not os.path.exists(sock):
                self.assertIsNone(procs[-1].poll(), (C.P.logs / "off.log").read_text())
                time.sleep(0.05)

        start()
        mcp = subprocess.Popen([sys.executable, "-B", "-m", "hayfind.cli", "mcp", "--no-log"], env=env,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=str(C.HOME))
        n = [0]

        def search():
            n[0] += 1
            mcp.stdin.write((json.dumps({"jsonrpc": "2.0", "id": n[0], "method": "tools/call", "params": {
                "name": "search", "arguments": {"query": "quokka", "mode": "exact"}}}) + "\n").encode())
            mcp.stdin.flush()
            return json.loads(mcp.stdout.readline().decode())["result"]["content"][0]["text"]
        try:
            self.assertIn(Q.CONVO, search())
            pid = procs[0]
            self.switch(claude_transcripts=False)
            text = search()                                # whatever the old server says, it isn't a conversation
            self.assertNotIn(Q.SESSION, text)
            pid.wait(30)
            start()
            text = search()
            self.assertIn(Q.PLAN, text)
            self.assertNotIn(Q.SESSION, text)
            self.assertIsNone(mcp.poll())
        finally:
            for p in procs + [mcp]:
                if p.poll() is None:
                    p.kill()
                p.wait(10)
            mcp.stdin.close()
            mcp.stdout.close()


class PageQueueChecks(_Base):
    def setUp(self):
        super(PageQueueChecks, self).setUp()
        self.db = C.open_index()
        self.addCleanup(self.db.close)
        self.only, self.both = "https://example.com/quokka", "https://example.com/shared"
        self.off = frozenset(["convo"])

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(fetch, "RUNNER", side_effect=AssertionError("a command ran")):
            rc = fetch.main(list(args))
        return rc, out.getvalue(), err.getvalue()

    def queued(self):
        return {u for (u,) in self.db.execute("SELECT url_norm FROM pages")}

    def test_sync_queues_nothing_of_it_and_everything_once_it_is_on(self):
        self.switch(claude_transcripts=False)
        self.assertEqual(self.main("sync")[0], 0)
        self.assertEqual(self.queued(), {self.both})
        self.switch()
        self.assertEqual(self.main("sync")[0], 0)
        self.assertLessEqual({self.only, self.both}, self.queued())

    def test_what_stood_in_the_queue_isnt_requested(self):
        self.data["pages"] = dict(self.data.get("pages") or {}, fetch=True)
        self.switch()
        self.assertEqual(self.main("sync")[0], 0)
        self.db.execute("DELETE FROM pages WHERE url_norm NOT IN (?, ?)", (self.only, self.both))
        self.db.execute("DELETE FROM links WHERE url_norm NOT IN (?, ?)", (self.only, self.both))
        self.db.execute("UPDATE pages SET next_try='2020-01-01T00:00:00+00:00'")
        self.db.commit()
        asked = []

        class Fetcher(object):
            @staticmethod
            def live(run, rows):
                asked.extend(r["url_norm"] for r in rows)
        with mock.patch.object(fetch.Run, "online", lambda s: True), \
                mock.patch.object(fetch.Run, "fetcher", lambda s: Fetcher):
            for on, want in ((False, [self.both]), (True, [self.only, self.both])):
                self.switch(claude_transcripts=on)
                for how in (("fetch",), ("fetch", "--all"), ("fetch", "--retry"), ("fetch", "--new", "--max", "1")):
                    del asked[:]
                    self.assertEqual(self.main(*how)[0], 0)
                    self.assertEqual(sorted(asked), want if "--max" not in how or not on else asked[:1], (on, how))
                    self.assertTrue(asked, how)
            self.switch(claude_transcripts=False)
            del asked[:]
            rc, _out, err = self.main("refetch", self.only)
            self.assertEqual((rc, asked), (5, []))
            self.assertIn("no session linked %s, so it is never fetched" % self.only, err)
            self.main("refetch", self.both)
            self.assertEqual(asked, [self.both])

    def test_switched_off_before_a_run_has_the_lock(self):
        """What a run asks for goes by the switches as they are once it holds its lock, not as it found them before."""
        self.data["pages"] = dict(self.data.get("pages") or {}, fetch=True)
        self.switch()
        self.assertEqual(self.main("sync")[0], 0)
        self.db.execute("UPDATE pages SET next_try='2020-01-01T00:00:00+00:00'")
        self.db.commit()
        asked, lock = [], fetch._lock

        class Fetcher(object):
            @staticmethod
            def live(run, rows):
                asked.extend(r["url_norm"] for r in rows)

        def late():
            self.switch(claude_transcripts=False)
            return lock()
        with mock.patch.object(fetch.Run, "online", lambda s: True), \
                mock.patch.object(fetch.Run, "fetcher", lambda s: Fetcher), mock.patch.object(fetch, "_lock", late):
            for rc, how in ((0, ("fetch",)), (5, ("refetch", self.only))):
                self.switch()
                read = config.place()[0], config.load().data     # as in a process that has just read this profile
                with mock.patch.object(C, "_LOADED", read):
                    got = self.main(*how)
                self.assertEqual((got[0], asked), (rc, []), how)
                self.assertIn("pages: the profile changed meanwhile, so nothing was requested", got[2])
                self.switch()
                self.main(*how)                           # and the switches by themselves, read under the lock
                self.assertNotIn(self.only, asked, how)
                del asked[:]
            self.db.execute("DELETE FROM pages")
            self.db.commit()
            self.switch()
            self.assertEqual(self.main("sync")[0], 0)
            self.assertEqual(self.queued(), {self.both})

    def test_pages_list_leaves_it_out(self):
        self.main("sync")
        self.assertIn(self.only, self.main("list")[1])
        self.switch(claude_transcripts=False)
        self.assertNotIn(self.only, self.main("list")[1])
        self.assertIn(self.both, self.main("list", "--json", "--limit", "1")[1], "the limit counts what is shown")

    def test_links_of(self):
        self.assertEqual(fetch.links_of(self.db, self.both)[0], sorted([Q.SESSION, Q.NOTE]))
        self.assertEqual(fetch.links_of(self.db, self.both, self.off)[0], [Q.NOTE])
        self.assertEqual(fetch.links_of(self.db, self.only, self.off), ([], None))

    def test_the_hidden_pages_are_the_ones_only_linked_would_name(self):
        """removal.only_linked counts for a delete what a search hides; they differ in the pages nothing links to."""
        fetch.sync_queue(self.db, collections.Counter())
        sids = {d.split(":", 1)[1] for (d,) in self.db.execute("SELECT doc_id FROM documents WHERE source='convo'")}
        named = {"page:" + u for u, text in removal.only_linked(self.db, sids).items() if text}
        self.assertEqual(S.hidden_pages(self.db, self.off), named | {LOOSE})
        self.assertEqual(named, {Q.PAGE})
        self.assertEqual(S.hidden_pages(self.db, frozenset(["note"])), set())


class CountChecks(_Base):
    def test_status_and_the_overview_say_what_is_kept(self):
        self.switch(claude_transcripts=False, ghost=False)
        rc, text, _err = Q.run_cli(["status"], Q.clean_env())
        self.assertIn("off: searches leave it out; 2 entries stay in the index; `hayfind apps off chats`", text)
        ghost = [x for x in text.splitlines() if x.startswith("  ghost")]
        self.assertEqual(len(ghost), 1, text)
        self.assertIn("off: searches leave it out; 1 entry stays in the index", ghost[0])
        for x in text.splitlines():                      # a purchase's reader is a plug-in, which may not be here
            self.assertFalse("still searchable" in x and x.split()[0] in ("convo", "ghost"), x)
        db = C.open_index(readonly=True)
        try:
            self.assertEqual(S.off_apps(db), {"convo": 2, "ghost": 1})
            apps = {a["app"]: (a["state"], a["count"]) for a in overview._apps(config.load(), db)}
        finally:
            db.close()
        self.assertEqual(S.off_apps(None), {"convo": None, "ghost": None})
        self.assertEqual((apps["convo"], apps["ghost"], apps["note"]), (("off", 2), ("off", 1), ("on", 1)))
        self.assertEqual(self.rows(), self.before, "nothing was deleted")

    def test_a_switch_written_with_an_alias_hides(self):
        self.switch(chats=False)
        self.assertNotIn(Q.CONVO, self.ids("quokka", k=50))
        self.assertIsNone(self.shown(Q.CONVO))
        real = S.registry()

        class Without(object):                            # the conversations' reader wouldn't load
            def __getattr__(self, name):
                return getattr(real, name)

            def resolve(self, name):
                if real.resolve(name) == "convo":
                    raise KeyError(name)
                return real.resolve(name)
        with mock.patch.object(S, "registry", lambda: Without()):
            self.assertEqual(S.off_sources(), {"convo"})
            self.switch(ghost=False)
            self.assertEqual(S.off_sources(), {"ghost"})

    def test_status_says_how_many_pages_are_hidden(self):
        self.assertNotIn("hidden", Q.run_cli(["status"], Q.clean_env())[1])
        self.switch(claude_transcripts=False)
        rc, text, _err = Q.run_cli(["status"], Q.clean_env())
        self.assertIn("  page      live 3   (2 hidden while chats are off)", text.splitlines())
        self.assertEqual(json.loads(Q.run_cli(["status", "--json"], Q.clean_env())[1])["index"]["hidden_pages"], 2)
        self.assertIn(CHATS_OFF, self.search("quokka", sources=["page"])["notes"])
        self.assertNotIn(CHATS_OFF, self.search("quokka", sources=["file"])["notes"])
        self.switch(claude_transcripts=False, page=False)
        self.assertNotIn("while chats are off", Q.run_cli(["status"], Q.clean_env())[1])

    def test_status_names_a_misspelt_switch_as_doctor_does(self):
        said = "unknown key sources.CHATS (ignored)"
        self.assertNotIn(said, Q.run_cli(["status"], Q.clean_env())[1])
        self.switch(CHATS=False)
        self.assertIn("WARNING: " + said, Q.run_cli(["status"], Q.clean_env())[1].splitlines())
        self.assertIn(said, config.load().warnings, "doctor's row is the profile's own warning")

    def test_off_sources(self):
        def off(**sw):
            return S.off_sources(config.loads(json.dumps({"contract": "profile", "contract_version": 1, "sources": sw})))
        self.assertEqual(off(**ON), frozenset())
        self.assertEqual(off(claude_transcripts=False, notes=True, note=False, apple_reminders=True, ghost=False),
                         {"convo", "note", "ghost"})


class MeaningChecks(_Base):
    """By meaning, with the stand-in models: the venv's only, since /usr/bin/python3 has no numpy."""

    def embed(self):
        from hayfind import embed
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(embed.main(["run", "--model", "main", "--full"]), 0)

    def test_no_search_by_meaning_finds_it_and_it_takes_no_place(self):
        db = C.open_index()
        for i in range(C.POOL + 10):
            Q.add_doc(db, "convo:%08d-1111-4111-8111-111111111111" % i, "convo", "T", ["wombat burrow song"])
        for i in range(10):
            Q.add_doc(db, "file:w/%d.md" % i, "file", "%d.md" % i, ["wombat burrow song and %d more" % i],
                      path="w/%d.md" % i)
        db.commit()
        db.close()
        self.embed()
        for mode in ("fast", "full"):
            self.switch()
            self.assertTrue(all(d.startswith("convo:") for d in self.ids("wombat burrow song", mode=mode)), "on top")
            self.assertEqual(self.search("wombat burrow song", mode=mode)["mode_used"], mode)
            self.switch(claude_transcripts=False)
            for sources in ((), S.names()):
                got = self.ids("wombat burrow song", mode=mode, sources=sources, k=50)
                self.assertLessEqual({"file:w/%d.md" % i for i in range(10)}, set(got[:12]))
                self.assertEqual([d for d in got if d.startswith("convo:")], [])
                self.assertIn(SHARED, got)
                self.assertFalse({Q.PAGE, LOOSE} & set(got))
            r = self.search("wombat burrow song", mode=mode, sources=["convo", "file"])
            self.assertIn(CHATS_OFF, r["notes"])
            self.assertEqual({x["source"] for x in r["results"]}, {"file"})
            self.switch(ghost=False)
            self.assertNotIn(GHOST, self.ids("quokka ghost entry", mode=mode, k=50))
            self.switch()
            self.assertEqual(self.ids("quokka ghost entry", mode=mode)[0], GHOST)

    def test_switched_off_while_a_search_by_meaning_runs(self):
        """Loading a model takes seconds: what was ranked before the switch isn't given after it, whatever took the
        time, and `fast` alike. A switch before the ranking is simply heeded."""
        self.embed()
        chats = self

        class Reranker(object):
            def score(self, query, texts):
                chats.switch(claude_transcripts=False)
                return [1.0] * len(texts)

        def run(mode):
            return self.search("quokka lantern", mode=mode, k=50)

        def refused(r):
            self.assertEqual((r["ok"], r.get("error"), r.get("retry")), (False, "restarting", True), r)
            self.assertNotIn(Q.SESSION, json.dumps(r))
            self.assertTrue(self.srv.stop, "the server leaves, so the client asks a new one")
            self.srv.stop = None
        self.assertIn(Q.CONVO, [x["doc_id"] for x in run("fast")["results"]])
        n = len(searchlog.recent(50))
        self.switch()
        with mock.patch.object(self.srv, "rr", Reranker()), mock.patch.object(self.srv, "ensure_reranker", lambda notes: True):
            refused(run("full"))
        real = C.fold_and_group

        def slow(*a, **kw):
            out = real(*a, **kw)
            self.switch(claude_transcripts=False)
            return out
        self.switch()
        with mock.patch.object(C, "fold_and_group", slow):
            refused(run("fast"))
        self.assertEqual(len(searchlog.recent(50)), n, "and no such answer is logged")
        self.switch()
        load = self.srv.ensure_matrix

        def slow_load():
            self.switch(claude_transcripts=False)
            return load()
        with mock.patch.object(self.srv, "ensure_matrix", slow_load):
            r = run("fast")
        self.assertTrue(r["ok"], r)
        self.assertFalse({Q.CONVO, Q.PAGE} & {x["doc_id"] for x in r["results"]})
