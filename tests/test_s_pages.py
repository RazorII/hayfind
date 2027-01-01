"""test_s_pages.py: the page fetching's unit tests: which links qualify, the skip
list (the core's rules; the owner's own are a plug-in's, tested with it), the owner's routes (a plug-in,
_owner; skipped without the private folder), a batch page fetcher's results (the owner's with that folder, else the tests'
stand-in, _owner.fetcher(), which keeps the same helper protocol), the Wayback URLs, spacing, cap and
backoff (a 429 or 5xx from both endpoints leaves a page pending, never dead), snapshots that are never
overwritten, the manifest rebuilding the pages table, and the page reader.

    scripts/run-tests.sh test_s_pages

No network, ever: every curl, page fetcher, transcript and product helper call goes through FakeNet, which answers
from scripted responses and fails the test on anything it wasn't told about. No real state: each test gets
its own /tmp/ls-c-* home with common's paths pointed into it, and a fake clock.
"""
from __future__ import annotations

import atexit
import collections
import contextlib
import fcntl
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True                           # never a __pycache__ in the work tree
from _harness import HERE, PKG, SWEEP_DIR, require_temp_home, temp_tree, zone, zoned  # noqa: E402
if SWEEP_DIR.is_dir():
    sys.path.insert(1, str(SWEEP_DIR))

from _harness import LEGACY_STATE  # noqa: E402  (the old engine's state folder, never spelled here)
_REAL_STATE = os.path.realpath(os.path.expanduser("~/" + os.path.basename(LEGACY_STATE)))
_T = temp_tree("ls-c-")          # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
# Fetching is off unless the profile turns it on (pages.fetch). These tests fetch, through the in-place fetcher
# whose stand-in files each test makes (the first fetcher installed). The profile the runner gives is kept, with
# pages.fetch turned on in a copy, so its tags, tools and reader settings still apply.
_PROF = (json.loads(Path(os.environ["HAYFIND_PROFILE"]).read_text()) if os.environ.get("HAYFIND_PROFILE")
         else {"contract": "profile", "contract_version": 1})
_PROF.setdefault("pages", {})["fetch"] = True
os.environ.update(HAYFIND_PROFILE=os.path.join(os.path.realpath(tempfile.mkdtemp(prefix="ls-c-p-", dir="/tmp")),
                                               "profile.json"))
atexit.register(shutil.rmtree, os.path.dirname(os.environ["HAYFIND_PROFILE"]), True)
Path(os.environ["HAYFIND_PROFILE"]).write_text(json.dumps(_PROF) + "\n")
if os.path.realpath(os.environ["HAYFIND_HOME"]) == _REAL_STATE:
    raise SystemExit("test_s_pages refuses to run against the real %s (the old engine's state folder)" % _REAL_STATE)
require_temp_home("test_s_pages")
import _owner                                            # noqa: E402
from _legacy_zone import in_zone                         # noqa: E402
_owner.use_owner_plugins(stand_in_fetcher=True)    # the owner's routes, page fetcher and skip rules; else a batch fetcher

from hayfind import common as C            # noqa: E402
from hayfind import fetch as L             # noqa: E402
from hayfind import redact as X           # noqa: E402
from hayfind.readers import pages as S            # noqa: E402

OWN = _owner.plugin("owner_pages") if _owner.HAVE else None     # the owner's routes (TestRoutes), when here
FETCH = _owner.fetcher()                     # the batch page fetcher in force: the owner's, or the tests' stand-in
# Its one helper call, and the reason it stores for a page a call hung on: the stand-in's fetch_batch and "<its
# label> timed out"; the owner's fetcher has its own names for both, kept with the private tests (_owner.value).
BATCH_CALL = _owner.value("BATCH_CALL", "fetch_batch")
FETCH_BATCH = getattr(FETCH, BATCH_CALL, None)   # None fails the one test that calls it, not the whole file
PF_HELPER = Path(str(FETCH.pf_script())).name
TIMED_OUT = _owner.value("TIMED_OUT", FETCH.LABEL + " timed out")
# The owner's product route and pointed-at shop, by their route names (the module's own order); the product
# helper's file name; and where the helpers sit in code/ (as the plug-ins read them).
ROUTES = [r.name for r in OWN.PAGE_ROUTES] if OWN else []
PROD, SHOP2 = (ROUTES[2], ROUTES[3]) if OWN else ("prod", "shop")
PROD_HELPER = Path(str(OWN.product_script())).name if OWN else "prod.py"
YT_HELPER = Path(str(OWN.yt_script())).name if OWN else "video.py"
HELPERS = [Path(str(f())).relative_to(C.P.code)
           for f in (FETCH.pf_script,) + ((OWN.yt_script, OWN.product_script) if OWN else ())]

T0 = datetime(2026, 11, 2, 9, 0, 0, tzinfo=zone())
LINK_TS = zoned("2026-10-01T10:00:00")
HOUR, DAY = 3600, 86400


def iso(d):
    return d.isoformat(timespec="seconds")


class Clock:
    def __init__(self):
        self.mono, self.now, self.slept = 1000.0, T0, []

    def advance(self, s):
        self.mono += s
        self.now += timedelta(seconds=s)

    def sleep(self, s):
        self.slept.append(s)
        self.advance(s)


def http(code, body=b"", headers=None):
    return (code, dict(headers or {}), body if isinstance(body, bytes) else json.dumps(body).encode())


AVAIL_NONE = http(200, {"url": "x", "archived_snapshots": {}})
CDX_NONE = http(200, b"[]")


def avail_capture(ts):
    return http(200, {"url": "x", "archived_snapshots": {"closest": {
        "status": "200", "available": True, "timestamp": ts, "url": "http://web.archive.org/web/%s/x" % ts}}})


def cdx_capture(ts):                                     # the shape archive.org answered on 2026-11-02
    return http(200, b'[["urlkey","timestamp","original","mimetype","statuscode","digest","length"],\n'
                     b'["com,example)/","' + ts.encode() + b'","http://example.com/","text/html","200","AB","737"]]')


def ok(body=None, title="A page", words=None, notes=(), fetched_at="2026-11-02T02:00:00Z", http_status=200):
    return {"status": "OK", "title": title, "body": body if body is not None else "word " * 300,
            "words": words, "notes": list(notes), "fetched_at": fetched_at, "http_status": http_status}


def err(message, http_status=None):
    return {"status": "ERROR", "message": message, "http_status": http_status}


class FakeNet:
    """Stands in for fetch.RUNNER. Scripted answers per URL; anything unscripted fails the test."""

    def __init__(self, t):
        self.t = t
        self.calls, self.archive_at = [], []
        self.curl_map = collections.OrderedDict()        # URL prefix → [responses] (the last one repeats)
        self.pf_map = {}                                 # url or (url, mode) → spec | [specs] | "hang"
        self.yt_map, self.prod_map = {}, {}
        self.pf_override = None
        self.offline = False

    def run(self, argv, timeout):
        argv = [str(a) for a in argv]
        route = argv[1:2] == ["-s"]              # a route's helper runs with -s (fetch.run_helper): only then is
        if route:                                # it answered, and it is recorded and answered without the flag
            argv = argv[:1] + argv[2:]
        self.calls.append(argv)
        if argv[0] == L.CURL:
            return self._curl(argv)
        if argv[1].endswith(PF_HELPER):
            return self._pf(argv)
        if route and argv[1].endswith(YT_HELPER):
            return self._yt(argv)
        if route and argv[1].endswith(PROD_HELPER):
            return self._prod(argv)
        raise AssertionError("unexpected command: %r" % argv)

    # what was called
    def curl_urls(self, contains=""):
        return [c[-1] for c in self.calls if c[0] == L.CURL and contains in c[-1] and c[-1] != L.PROBE_URL]

    def pf_calls(self):
        return [c for c in self.calls if len(c) > 1 and c[1].endswith(PF_HELPER)]

    def pf_urls(self, call):
        return call[2:call.index("--out")]

    # the fakes
    def _curl(self, argv):
        url = argv[-1]
        if "archive.org" in url:
            self.archive_at.append(self.t.clock.mono)
        self.t.clock.advance(0.4)
        if url == L.PROBE_URL:
            return self._http(None if self.offline else http(200, b"Success"))
        for prefix, resps in self.curl_map.items():
            if url.startswith(prefix):
                return self._http(resps[0] if len(resps) == 1 else resps.pop(0))
        raise AssertionError("unexpected curl: " + url)

    @staticmethod
    def _http(r):
        mark = L._CODE_MARK.encode()
        if r is None:
            return 6, mark + b"000", b"curl: (6) Could not resolve host: example"
        if r == "timeout":
            return 28, mark + b"000", b"curl: (28) Operation timed out after 30001 milliseconds"
        code, headers, body = r
        head = ("HTTP/2 %d \r\n" % code + "".join("%s: %s\r\n" % kv for kv in headers.items()) + "\r\n").encode()
        return 0, head + body + mark + str(code).encode(), b""

    def _pf(self, argv):
        if self.pf_override is not None:
            return self.pf_override
        i = argv.index("--out")
        urls, out = argv[2:i], Path(argv[i + 1])
        mode = argv[argv.index("--mode") + 1] if "--mode" in argv else "auto"
        lines, all_ok = [], True
        for u in urls:
            if "web.archive.org" in u:
                self.archive_at.append(self.t.clock.mono)
            spec = self.pf_map.get((u, mode), self.pf_map.get(u))
            if isinstance(spec, list):
                spec = spec[0] if len(spec) == 1 else spec.pop(0)
            if spec is None:
                raise AssertionError("unexpected batch fetcher URL %s (mode %s)" % (u, mode))
            if spec == "hang":
                self.t.clock.advance(1)
                return None, ("\n".join(lines) + "\n").encode(), b""
            res = {"url": u, "status": spec["status"], "path": None, "title": spec.get("title", ""),
                   "words": spec.get("words"), "notes": spec.get("notes", []), "http_status": spec.get("http_status"),
                   "message": spec.get("message"), "blocked_reason": spec.get("blocked_reason"),
                   "pointer": spec.get("pointer")}
            if res["status"] == "OK":
                body = spec["body"]
                if res["words"] is None:
                    res["words"] = L.word_count(body)
                path = out / L.pf_name(u)
                path.write_text("---\ntitle: %s\nurl: %s\nfetched_at: %s\nwords: %d\n---\n\n%s\n"
                                % (json.dumps(res["title"]), json.dumps(u), json.dumps(spec["fetched_at"]),
                                   res["words"], body), encoding="utf-8")
                res["path"] = str(path)
            else:
                all_ok = False
            lines.append(json.dumps(res))
        self.t.clock.advance(1)
        return (0 if all_ok else 1), ("\n".join(lines) + "\n").encode(), b""

    def _yt(self, argv):
        url, out = argv[2], Path(argv[argv.index("--out") + 1])
        spec = self.yt_map.get(url, {})
        if spec.get("rc", 0) != 0:
            return spec["rc"], b"", spec.get("err", "").encode()
        title = spec.get("title", "A talk")
        out.write_text("title:    %s\nchannel:  Chan (10 subscribers)\ndate:     2026-01-01   duration: 3:00   "
                       "views: 9   likes: 1\nurl:      %s\ntrack:    en (human subtitles)\n\n[0:00] %s\n"
                       % (title, url, spec.get("transcript", "spoken words here " * 30)), encoding="utf-8")
        return 0, b"title: ...\ntranscript: 90 words in 1 paragraphs -> x\n", b""

    def _prod(self, argv):
        pid = argv[argv.index("product") + 1]
        spec = self.prod_map.get(pid)
        if spec is None:
            raise AssertionError("unexpected product id %s" % pid)
        if isinstance(spec, tuple):
            return spec
        return 0, json.dumps(spec).encode(), b""


class PagesTest(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="ls-c-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        home = Path(self.dir) / "state"
        home.mkdir(mode=0o700)
        run = home / "run"
        self.P = SimpleNamespace(
            index_db=home / "index.db", log_db=home / "log.db", vec_dir=home / "vec", pages=home / "pages",
            snap=home / "pages" / "snap", manifest=home / "pages" / "manifest.jsonl", staging=home / "staging",
            stores=home / "stores", run=run, sock=run / "server.sock", sock_direct=run / "server-direct.sock",
            server_lock=run / "server.lock", job_lock=run / "job.lock", collect_lock=run / "collect.lock",
            manual_run=run / "manual-run", logs=home / "logs", state=home / "state", code=home / "code",
            venv_python=home / "venv" / "bin" / "python")
        roots = dict(C.ROOTS)
        roots["page"] = [self.P.pages]
        tools = Path(self.dir) / "tools"
        tools.mkdir()
        for p in [tools / "pf-python", tools / "brew-python3", tools / "prod-python"] + [self.P.code / h for h in HELPERS]:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("# stub: FakeNet answers instead\n")
        self.clock = Clock()
        self.net = FakeNet(self)
        owned = ((OWN, "BREW_PYTHON", str(tools / "brew-python3")), (OWN, "PRODUCT_PYTHON", tools / "prod-python")) \
            if OWN else ()
        for target, name, value in (
                (C, "HOME", home), (C, "P", self.P), (C, "ROOTS", roots),
                (L, "RUNNER", self.net), (L, "_now", lambda: self.clock.now), (L, "_mono", lambda: self.clock.mono),
                (L, "_sleep", self.clock.sleep), (FETCH, "PF_PYTHON", tools / "pf-python")) + owned:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        active = L.activated(L.load_settings())         # the profile's plug-ins in force, as fetch.main puts them
        active.__enter__()
        self.addCleanup(active.__exit__, None, None, None)
        self.db = C.open_index()
        self.addCleanup(self.db.close)

    # ---------------------------------------------------------------- helpers

    def link(self, url, session="s1", kind="pasted", ts=LINK_TS):
        u = C.normalize_url(url)
        self.assertIsNotNone(u, url)
        self.db.execute("INSERT OR IGNORE INTO links(url_norm, session_id, kind, first_ts) VALUES (?,?,?,?)",
                        (u, session, kind, ts))
        self.db.commit()
        return u

    def session(self, sid, ws=()):
        self.db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash,"
                        " source_key, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        ("convo:" + sid, "convo", "t", "2026-10-01", LINK_TS, "2026-10-01", "p/%s.jsonl" % sid, "h",
                         "k", LINK_TS, LINK_TS))
        for w in ws:
            self.db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?, 'ws', ?)", ("convo:" + sid, w))
        self.db.commit()

    def row(self, url):
        return L._row(self.db, url)

    def main(self, *args):
        out, errs = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errs):
            rc = L.main(list(args))
        self.out, self.err = out.getvalue(), errs.getvalue()
        return rc

    def fetch(self, *args):
        return self.main("fetch", *args)

    def manifest(self):
        if not self.P.manifest.exists():
            return []
        return [json.loads(x) for x in self.P.manifest.read_text().splitlines()]

    def snaps(self):
        return sorted(os.listdir(str(self.P.snap))) if self.P.snap.is_dir() else []

    def gap(self, url):
        """Seconds from the last attempt (fetched_at, for a page without a snapshot) to next_try."""
        r = self.row(url)
        return (C.parse_ts(r["next_try"]) - C.parse_ts(r["fetched_at"])).total_seconds()

    def wait_until_due(self, url):
        self.clock.advance((C.parse_ts(self.row(url)["next_try"]) - self.clock.now).total_seconds() + 1)

    def ctx(self, known=None, full=False, limit=None, deadline=None):
        return C.ScanCtx(full=full, known=dict(known or {}), stats=collections.Counter(),
                         staging=Path(self.dir) / "staging", limit=limit, deadline=deadline)

    def assert_no_forbidden_flags(self):
        for c in self.net.calls:
            self.assertNotIn("--force", c)
            self.assertNotIn("--allow-private", c)


class TestCompile(unittest.TestCase):
    def test_py_compile_on_the_system_python(self):
        if not os.path.exists("/usr/bin/python3"):
            self.skipTest("no /usr/bin/python3")
        with tempfile.TemporaryDirectory(prefix="ls-c-pyc-", dir="/tmp") as pyc:
            for f in ("fetch.py", "readers/pages.py", "test_s_pages.py"):
                r = subprocess.run(["/usr/bin/python3", "-m", "py_compile", str((HERE if f.startswith("test_") else PKG) / f)],
                                   capture_output=True, text=True, env=dict(os.environ, PYTHONPYCACHEPREFIX=pyc))
                self.assertEqual(r.returncode, 0, "%s: %s" % (f, r.stderr))


class TestSkipList(PagesTest):
    CASES = {
        "logged-in page": ["https://mail.google.com/mail/u/0/", "https://drive.google.com/drive/folders/x",
                           "https://docs.google.com/document/d/x/edit", "https://calendar.google.com/calendar/r",
                           "https://myaccount.google.com/security", "https://accounts.google.com/signin",
                           "https://accounts.firefox.com/", "https://claude.ai/chat/abc", "https://console.anthropic.com/",
                           "https://www.icloud.com/notes", "https://appleid.apple.com/account",
                           "https://my.1password.com/vaults", "https://dash.cloudflare.com/x",
                           "https://console.cloud.google.com/apis", "https://github.com/settings/tokens",
                           "https://quickconnect.to/examplenas", "https://www.google.com/calendar/event?eid=YWJj",
                           "https://login.microsoftonline.com/common", "https://signin.aws.amazon.com/console"],
        "local or LAN": ["http://127.0.0.1:8080/", "http://10.0.0.5/", "http://172.20.1.1/", "http://192.168.0.10/",
                         "http://169.254.1.1/", "http://100.64.0.1/", "http://[::1]:3000/", "http://printer.local/",
                         "http://app.localhost/", "http://site.test/", "http://examplenas:5000/", "http://nas/",
                         "http://3232235777/"],
        "API endpoint": ["https://api.github.com/repos/a/b", "https://example.com/api/x", "https://example.com/v1/items",
                         "https://example.com/foo/v2/bar", "https://example.com/graphql", "https://example.com/data.json",
                         "https://api.fxtwitter.com/jack"],
        "download": ["https://example.com/a.zip", "https://example.com/App.dmg", "https://example.com/x.pkg",
                     "https://example.com/x.7z", "https://example.com/m.mkv", "https://example.com/m.mp4",
                     "https://example.com/m.mov", "https://example.com/os.iso"],
        "credentials": ["https://example.com/a?token=abc123def", "https://example.com/cb?code=xyz&state=1",
                        "https://user:pw@example.com/"],
    }
    NOT_SKIPPED = ["https://example.com/article", "https://news.example.org/item", "https://github.com/foo/bar",
                   "http://100.128.0.1/", "https://docs.python.org/3/c-api/intro.html", "https://example.com/apidocs"]
    # an api.* URL a route in force reads itself (the owner's posts route) is no API endpoint to the skip list
    NOT_SKIPPED += ["https://api.fxtwitter.com/jack/status/20"] if OWN else []

    def test_every_class_is_skipped(self):
        for reason, urls in self.CASES.items():
            for u in urls:
                n = C.normalize_url(u) or u
                self.assertEqual(L.skip_reason(n), reason, u)
                self.assertEqual(L.classify(n), ("skip", reason), u)
        for u in self.NOT_SKIPPED:
            self.assertIsNone(L.skip_reason(C.normalize_url(u)), u)
        self.assertEqual(L.skip_reason("file:///Users/example/a.html"), "not http(s)")

    def test_skipped_links_are_never_requested(self):
        urls = [us[0] for us in self.CASES.values()] + ["https://docs.google.com/document/d/y/edit"]
        urls += ["https://x.com/jack"] if OWN else []          # skipped by the owner's posts route
        norms = [self.link(u) for u in urls]
        self.assertEqual(self.fetch("--all"), 0)
        self.assertEqual(self.net.calls, [], "a skipped link was requested")
        for u, n in zip(urls, norms):
            r = self.row(n)
            self.assertEqual(r["status"], "skipped", u)
            self.assertEqual(r["attempts"], 0)
        cred = self.row(norms[urls.index(self.CASES["credentials"][0])])
        self.assertIn("[redacted]", cred["url"])
        self.assertNotIn("abc123def", cred["url"])
        if OWN:
            self.assertEqual(self.row(norms[-1])["reason"], "X profile")
        self.assertEqual(self.manifest(), [], "a skip is no attempt")

    def test_a_rule_added_later_stops_a_queued_page(self):
        u = "https://docs.google.com/document/d/feed/edit"
        self.db.execute("INSERT INTO pages(url_norm, url, status, attempts) VALUES (?, ?, 'pending', 0)", (u, u))
        self.db.execute("INSERT INTO links(url_norm, session_id, kind, first_ts) VALUES (?, 's1', 'pasted', ?)",
                        (u, LINK_TS))
        self.db.commit()
        self.assertEqual(self.fetch(), 0)
        self.assertEqual(self.row(u)["status"], "skipped")
        self.assertEqual(self.net.calls, [])


class TestLinkRules(PagesTest):
    def test_pasted_fetched_and_cited_are_queued_and_nothing_else(self):
        a = self.link("https://pasted.example/a", kind="pasted")
        b = self.link("https://fetched.example/b", kind="fetched", ts=zoned("2026-10-02T10:00:00"))
        c = self.link("https://cited.example/c", kind="cited", ts=zoned("2026-10-03T10:00:00"))
        # https://tooloutput.example/d appeared only in a tool_result: the reader never wrote a links row
        self.assertEqual(self.main("sync"), 0)
        got = {r[0]: r[1] for r in self.db.execute("SELECT url_norm, status FROM pages")}
        self.assertEqual(got, {a: "pending", b: "pending", c: "pending"})
        self.assertEqual(self.row(a)["first_linked"], LINK_TS)
        self.assertEqual(self.net.calls, [], "sync makes no request")

    def test_first_linked_moves_earlier_and_nfc(self):
        u = self.link("https://example.com/caf\u0065\u0301", session="s2", ts=zoned("2026-10-05T10:00:00"))
        self.assertEqual(u, unicodedata.normalize("NFC", u))
        self.main("sync")
        self.link("https://example.com/caf\u00e9", session="s1", ts="2026-09-30T23:00:00Z")
        self.main("sync")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM pages").fetchone()[0], 1)
        self.assertEqual(self.row(u)["first_linked"], in_zone("2026-09-30T23:00:00Z"))

    def test_conversation_reader_links_end_to_end(self):
        """With the conversation reader present: a transcript's pasted, cited and fetched URLs are queued, and a
        URL that only appeared in tool output is not."""
        try:
            from hayfind.readers import convo as convo_reader
        except ImportError:
            self.skipTest("the conversation reader isn't there")
        if not hasattr(convo_reader, "parse"):
            self.skipTest("convo_reader has no parse()")

        def rec(**k):
            return json.dumps(k, separators=(",", ":"))
        lines = [
            rec(type="user", timestamp="2026-10-01T03:00:00Z", message={"role": "user", "content":
                "look at https://pasted.example/a please"}),
            rec(type="assistant", timestamp="2026-10-01T03:00:05Z", message={"role": "assistant", "content": [
                {"type": "text", "text": "See https://cited.example/b for the details."},
                {"type": "tool_use", "id": "t1", "name": "WebFetch", "input": {"url": "https://fetched.example/c"}},
                {"type": "tool_use", "id": "t2", "name": "Bash", "input": {
                    "command": "/opt/fetch/bin/python fetchpage.py https://fetched.example/e --json"}}]}),
            rec(type="user", timestamp="2026-10-01T03:00:09Z", message={"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "it links https://tooloutput.example/d"}]}),
        ]
        import re                                 # the fetch tool is the test's own, whatever the profile names
        with mock.patch.object(convo_reader, "FETCH_TOOLS", re.compile(r"fetchpage\.py")):
            s = convo_reader.parse(io.BytesIO(("\n".join(lines) + "\n").encode()))
        for (u, kind), ts in s.links.items():
            self.db.execute("INSERT INTO links(url_norm, session_id, kind, first_ts) VALUES (?,?,?,?)",
                            (u, "s1", kind, ts))
        self.db.commit()
        self.main("sync")
        got = {r[0] for r in self.db.execute("SELECT url_norm FROM pages")}
        self.assertEqual(got, {"https://pasted.example/a", "https://cited.example/b", "https://fetched.example/c",
                               "https://fetched.example/e"})
        kinds = {u: k for (u, k) in s.links}
        self.assertEqual(kinds["https://pasted.example/a"], "pasted")
        self.assertEqual(kinds["https://cited.example/b"], "cited")
        self.assertEqual(kinds["https://fetched.example/c"], "fetched")


class TestWaybackUrls(unittest.TestCase):
    def test_urls_are_formed_right(self):
        u = "https://example.com/path/a?x=1&y=2"
        a = urllib.parse.urlsplit(L.avail_url(u, "20261001"))
        self.assertEqual((a.scheme, a.netloc, a.path), ("https", "archive.org", "/wayback/available"))
        self.assertEqual(urllib.parse.parse_qs(a.query), {"url": [u], "timestamp": ["20261001"]})
        c = urllib.parse.urlsplit(L.cdx_url(u, "20261001"))
        self.assertEqual((c.scheme, c.netloc, c.path), ("https", "web.archive.org", "/cdx/search/cdx"))
        self.assertEqual(urllib.parse.parse_qs(c.query), {"url": [u], "output": ["json"], "limit": ["-1"],
                                                          "to": ["20261001"], "filter": ["statuscode:200"]})
        c2 = urllib.parse.parse_qs(urllib.parse.urlsplit(L.cdx_url(u, "20261001", after=True)).query)
        self.assertEqual(c2, {"url": [u], "output": ["json"], "limit": ["1"], "from": ["20261001"],
                              "filter": ["statuscode:200"]})
        self.assertEqual(L.id_url(u, "20240101130151"),
                         "https://web.archive.org/web/20240101130151id_/https://example.com/path/a?x=1&y=2")
        self.assertEqual(L.wb_date("2026-10-01T20:00:00+00:00"),                  # the day in the index's zone
                         in_zone("2026-10-01T20:00:00Z")[:10].replace("-", ""))

    def test_responses_are_read_right(self):
        H = L.Http
        self.assertEqual(L.parse_avail(H(*avail_capture("20261001232329"))), ("capture", "20261001232329"))
        self.assertEqual(L.parse_avail(H(*AVAIL_NONE)), ("none", None))
        not200 = H(200, {}, json.dumps({"archived_snapshots": {"closest": {
            "status": "404", "available": True, "timestamp": "20261001232329"}}}).encode())
        self.assertEqual(L.parse_avail(not200), ("none", None))
        self.assertEqual(L.parse_avail(H(429, {"retry-after": "120"}, b"<html>429</html>")), ("error", 120))
        self.assertEqual(L.parse_avail(H(0, {}, b"", "curl: (28) timed out")), ("error", None))
        self.assertEqual(L.parse_cdx(H(*cdx_capture("20240101130151"))), ("capture", "20240101130151"))
        self.assertEqual(L.parse_cdx(H(*CDX_NONE)), ("none", None))
        self.assertEqual(L.parse_cdx(H(200, {}, b"")), ("none", None))
        self.assertEqual(L.parse_cdx(H(503, {}, b"")), ("error", None))

    def test_curl_output_parses(self):
        out = b"HTTP/2 429 \r\nserver: nginx\r\nretry-after: 30\r\n\r\n<html>x</html>" + L._CODE_MARK.encode() + b"429"
        h = L.parse_curl(0, out, b"")
        self.assertEqual((h.code, h.headers.get("retry-after"), h.body), (429, "30", b"<html>x</html>"))
        h = L.parse_curl(6, L._CODE_MARK.encode() + b"000", b"curl: (6) Could not resolve host: x")
        self.assertEqual(h.code, 0)
        self.assertIn("resolve", h.error)


class TestWayback(PagesTest):
    def dead_link(self, url="https://gone.example/page"):
        n = self.link(url)
        self.net.pf_map[n] = err("http 404", 404)
        return n

    def test_a_capture_is_fetched_static_from_its_id_url(self):
        n = self.dead_link()
        self.net.curl_map["https://archive.org/wayback/available"] = [avail_capture("20261001232329")]
        wb = L.id_url(n, "20261001232329")
        self.net.pf_map[(wb, "static")] = ok(body="the page as it was " * 40, title="Gone page")
        self.assertEqual(self.fetch("--new"), 0)
        r = self.row(n)
        self.assertEqual((r["status"], r["origin"], r["wayback_ts"], r["http_status"]),
                         ("ok", "wayback", "20261001232329", 404))
        self.assertTrue((self.P.snap / r["snapshot"]).is_file())
        avail = self.net.curl_urls("wayback/available")[0]
        self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(avail).query)["timestamp"], ["20261001"])
        cap = [c for c in self.net.pf_calls() if wb in c][0]
        self.assertEqual(cap[cap.index("--mode") + 1], "static")
        self.assertEqual(self.net.curl_urls("cdx"), [], "CDX only when availability errs or finds nothing")
        self.assertEqual([m["status"] for m in self.manifest()], ["pending", "ok"])
        self.assert_no_forbidden_flags()

    def test_cdx_finds_what_availability_missed(self):
        n = self.dead_link()
        self.net.curl_map["https://archive.org/wayback/available"] = [http(503)]
        self.net.curl_map["https://web.archive.org/cdx"] = [cdx_capture("20250505070104")]
        self.net.pf_map[(L.id_url(n, "20250505070104"), "static")] = ok()
        self.fetch()
        self.assertEqual(self.row(n)["wayback_ts"], "20250505070104")

    def test_429_or_5xx_from_both_endpoints_leaves_it_pending_never_dead(self):
        n = self.dead_link()
        av, cdx = "https://archive.org/wayback/available", "https://web.archive.org/cdx"
        self.net.curl_map[av] = [http(429, b"<html>429 Too Many Requests</html>")]
        self.net.curl_map[cdx] = [http(503)]
        self.fetch("--new")
        r = self.row(n)
        self.assertEqual((r["status"], r["reason"]), ("pending", "wayback-retry"))
        self.assertEqual(self.gap(n), HOUR)
        self.assertEqual(len(self.net.curl_urls("cdx")), 1)

        # the next steps: 1 day, then Retry-After (10 days) beats 7 days, then 30 days, and 30 days again
        steps = [(http(429), "timeout", DAY), (http(503, b"", {"Retry-After": str(10 * DAY)}), http(429), 10 * DAY),
                 (http(500), http(502), 30 * DAY), (http(429), http(429), 30 * DAY)]
        for a, c, gap in steps:
            self.wait_until_due(n)
            self.net.curl_map[av], self.net.curl_map[cdx] = [a], [c]
            self.fetch("--retry")
            r = self.row(n)
            self.assertEqual((r["status"], r["reason"]), ("pending", "wayback-retry"))
            self.assertEqual(self.gap(n), gap)
        self.assertNotIn("dead", [m["status"] for m in self.manifest()])

        # availability says nothing and CDX errs: still not dead
        self.wait_until_due(n)
        self.net.curl_map[av], self.net.curl_map[cdx] = [AVAIL_NONE], [http(429)]
        self.fetch("--retry")
        self.assertEqual(self.row(n)["status"], "pending")
        # only a clean "no capture" from both endpoints is dead
        self.wait_until_due(n)
        self.net.curl_map[av], self.net.curl_map[cdx] = [AVAIL_NONE], [CDX_NONE]
        self.fetch("--retry")
        r = self.row(n)
        self.assertEqual((r["status"], r["reason"], r["http_status"]), ("dead", "no Wayback capture", 404))

    def test_a_retry_is_not_due_before_its_time(self):
        n = self.dead_link()
        self.net.curl_map["https://archive.org/wayback/available"] = [http(429)]
        self.net.curl_map["https://web.archive.org/cdx"] = [http(429)]
        self.fetch()
        calls = len(self.net.calls)
        self.clock.advance(HOUR - 60)
        self.fetch("--retry")
        self.assertEqual(len(self.net.calls), calls, "retried before next_try")
        self.assertEqual(self.row(n)["attempts"], 2)

    def test_spacing_and_the_per_run_cap(self):
        urls = [self.dead_link("https://gone.example/p%02d" % i) for i in range(40)]
        self.net.curl_map["https://archive.org/wayback/available"] = [http(429)]
        self.net.curl_map["https://web.archive.org/cdx"] = [http(429)]
        self.fetch("--new")
        self.assertEqual(len(self.net.archive_at), L.WAYBACK_PER_RUN)
        gaps = [b - a for a, b in zip(self.net.archive_at, self.net.archive_at[1:])]
        self.assertGreaterEqual(min(gaps), L.WAYBACK_SPACING_S)
        reasons = collections.Counter(self.row(u)["reason"] for u in urls)
        self.assertEqual(reasons, {"wayback-retry": 15, "wayback-queued": 25})
        self.assertEqual({self.row(u)["status"] for u in urls}, {"pending"})

        # the first build's --all: no count cap, the same spacing
        self.net.archive_at = []
        self.clock.advance(HOUR + 1)
        self.fetch("--all")
        self.assertEqual(len(self.net.archive_at), 80)
        gaps = [b - a for a, b in zip(self.net.archive_at, self.net.archive_at[1:])]
        self.assertGreaterEqual(min(gaps), L.WAYBACK_SPACING_S)
        self.assertEqual({self.row(u)["reason"] for u in urls}, {"wayback-retry"})

    def test_a_login_wall_is_final_and_never_asked_of_wayback(self):
        """A logged-in page was never public, so Wayback can't have it and would only learn its URL with
        whatever its query carries."""
        u = {k: self.link("https://%s.example/x?id=1" % k) for k in ("wall", "redir", "h401")}
        self.net.pf_map[u["wall"]] = {"status": "BLOCKED", "blocked_reason": "login-wall"}
        self.net.pf_map[u["redir"]] = {"status": "BLOCKED",
                                       "blocked_reason": "login-wall (redirected to a login/verify page)"}
        self.net.pf_map[u["h401"]] = {"status": "BLOCKED", "blocked_reason": "http-401"}
        self.fetch("--new")
        for k, n in u.items():
            r = self.row(n)
            self.assertEqual(r["status"], "skipped", k)
            self.assertTrue(r["reason"].startswith("logged-in page (%s: " % FETCH.LABEL), r["reason"])
        self.clock.advance(30 * DAY)
        self.fetch("--all")
        self.assertEqual(self.net.curl_urls("archive.org"), [])
        self.assertEqual(len(self.net.pf_calls()), 1)

    def test_an_id_like_query_is_never_sent_to_wayback(self):
        n = self.link("https://site.example/event?eid=MWUyZjJkM2MydjFjX3Rlc3R1c2VyQGV4YW1wbGU&lang=en")
        self.net.pf_map[n] = err("http 404", 404)
        plain = self.dead_link("https://gone.example/article?page=2")
        self.net.curl_map["https://archive.org/wayback/available"] = [AVAIL_NONE]
        self.net.curl_map["https://web.archive.org/cdx"] = [CDX_NONE]
        self.fetch("--new")
        r = self.row(n)
        self.assertEqual((r["status"], r["reason"], r["http_status"]),
                         ("skipped", "not sent to Wayback: an id-like value in its query", 404))
        self.assertFalse(any("MWUyZjJkM2MydjFj" in c for c in self.net.curl_urls("archive.org")))
        self.assertEqual(self.row(plain)["status"], "dead")         # a plain query is still asked
        self.assertIsNone(L.wayback_refusal("https://x.example/a?q=espresso+grinder&page=12"))
        self.assertIsNotNone(L.wayback_refusal("https://x.example/a?s=Gs5Nn9Ae3Nu5Ae1Tk1"))

    @_owner.needs_owner
    def test_routes_never_go_to_wayback_for_x_and_youtube(self):
        n = self.link("https://x.com/someone/status/123456")
        self.net.curl_map["https://api.fxtwitter.com/"] = [http(404, {"code": 404, "message": "NOT_FOUND"})]
        self.fetch()
        self.assertEqual(self.row(n)["status"], "dead")
        self.assertEqual(self.net.curl_urls("archive.org"), [])


class TestBatchFetcher(PagesTest):
    def test_argv_batches_and_the_hourly_cap(self):
        urls = [self.link("https://site%02d.example/a" % i, ts=zoned("2026-10-%02dT10:00:00" % (1 + i % 28)))
                for i in range(70)]
        for u in urls:
            self.net.pf_map[u] = ok()
        self.assertEqual(self.fetch("--new"), 0)
        calls = self.net.pf_calls()
        self.assertEqual([len(self.net.pf_urls(c)) for c in calls], [25, 25, 10])
        for c in calls:
            self.assertEqual(c[0], str(FETCH.PF_PYTHON))
            self.assertEqual(c[1], str(self.P.code / HELPERS[0]))
            self.assertIn("--json", c)
            self.assertEqual(c[c.index("--timeout") + 1], "30")
            self.assertTrue(c[c.index("--out") + 1].startswith(str(self.P.pages) + "/"))
            self.assertNotIn("--mode", c)
        self.assert_no_forbidden_flags()
        st = collections.Counter(self.row(u)["status"] for u in urls)
        self.assertEqual(st, {"ok": 60, "pending": 10})
        left = [u for u in urls if self.row(u)["status"] == "pending"]
        self.assertTrue(all(self.row(u)["attempts"] == 0 for u in left))
        self.assertEqual(len(self.snaps()), 60)
        self.assertEqual(os.listdir(str(self.P.pages / ".incoming")), [], "the run's folder is cleaned up")
        done = [u for u in urls if self.row(u)["status"] == "ok"]
        self.assertLessEqual(max(self.row(u)["first_linked"] for u in left),
                             min(self.row(u)["first_linked"] for u in done), "the newest links go first")
        r = self.row(urls[27])
        self.assertEqual(r["snapshot"], L.pf_name(urls[27]))
        self.assertEqual(r["fetched_at"], in_zone("2026-11-02T02:00:00Z"))   # the file's 02:00Z, in the zone
        run = self.db.execute("SELECT kind, ok, stats FROM runs ORDER BY started DESC LIMIT 1").fetchone()
        self.assertEqual(run[:2], ("pages", 1))
        stats = json.loads(run[2])
        self.assertEqual(sorted(stats), sorted(C.STAT_KEYS["pages"]))
        self.assertEqual((stats["queued"], stats["fetched_ok"]), (70, 60))

    def test_results_map_onto_the_row(self):
        u = {k: self.link("https://%s.example/x" % k) for k in
             ("ok", "thin", "thin2", "blocked", "e503", "dns", "notext", "lan", "redirect")}
        net = self.net
        net.pf_map[u["ok"]] = ok(title="Fine")
        net.pf_map[(u["thin"], "auto")] = ok(body="too short", notes=["thin"])
        net.pf_map[(u["thin"], "browser")] = ok(body="rendered words " * 100)
        net.pf_map[(u["thin2"], "auto")] = ok(body="loading", notes=["js-shell (static)"], words=1)
        net.pf_map[(u["thin2"], "browser")] = ok(body="still loading", notes=["thin"])
        net.pf_map[u["blocked"]] = {"status": "BLOCKED", "blocked_reason": "datadome"}
        net.pf_map[u["e503"]] = err("http 503", 503)
        net.pf_map[u["dns"]] = err("DNSError: Failed to resolve host")
        net.pf_map[u["notext"]] = {"status": "NO_TEXT", "message": "no extractable text"}
        net.pf_map[u["lan"]] = err("refusing a private/local address (10.0.0.9); pass --allow-private to fetch it")
        net.pf_map[u["redirect"]] = {"status": "ROUTED", "pointer": "yt-dlp transcript recipe (CLAUDE.md YouTube "
                                     "rule) (redirected to https://www.youtube.com/watch?v=abcdefghijk)"}
        net.curl_map["https://archive.org/wayback/available"] = [AVAIL_NONE]
        net.curl_map["https://web.archive.org/cdx"] = [CDX_NONE]
        self.assertEqual(self.fetch("--new"), 0)
        R = {k: self.row(v) for k, v in u.items()}
        self.assertEqual((R["ok"]["status"], R["ok"]["origin"]), ("ok", "live"))
        self.assertEqual(R["thin"]["status"], "ok")
        self.assertEqual(R["thin"]["attempts"], 2)
        self.assertNotEqual(R["thin"]["snapshot"], L.pf_name(u["thin"]), "the browser copy sits beside the thin one")
        self.assertTrue((self.P.snap / L.pf_name(u["thin"])).is_file())
        browser = [c for c in net.pf_calls() if "--mode" in c]
        self.assertEqual(len(browser), 1)
        self.assertEqual(browser[0][browser[0].index("--mode") + 1], "browser")
        self.assertIn("--ttl", browser[0])
        self.assertEqual(sorted(net.pf_urls(browser[0])), sorted([u["thin"], u["thin2"]]))
        self.assertEqual(R["thin2"]["status"], "thin")
        self.assertEqual((R["blocked"]["status"], self.gap(u["blocked"])), ("blocked", HOUR))
        self.assertEqual((R["e503"]["status"], R["e503"]["http_status"], self.gap(u["e503"])), ("error", 503, HOUR))
        self.assertEqual((R["dns"]["status"], R["dns"]["reason"]), ("dead", "no Wayback capture"))
        self.assertEqual((R["notext"]["status"], R["notext"]["next_try"]), ("error", None))
        self.assertEqual(R["lan"]["status"], "skipped")
        if OWN:                                  # the owner's video route reads it
            self.assertEqual((R["redirect"]["status"], R["redirect"]["origin"]), ("ok", "route:youtube"))
        else:                                    # no route claims the target: the pointer is kept
            self.assertEqual(R["redirect"]["status"], "routed")

        # BLOCKED and 5xx: retried after 1 day and 7 days too, then Wayback
        for gap in (DAY, 7 * DAY):
            self.wait_until_due(u["e503"])
            self.fetch("--retry")
            for k in ("blocked", "e503"):
                self.assertEqual(self.gap(u[k]), gap, k)
        self.clock.advance(7 * DAY + 60)
        self.fetch("--retry")
        for k in ("blocked", "e503"):
            r = self.row(u[k])
            self.assertEqual((r["status"], r["attempts"]), ("dead", 5), k)
        self.assertEqual(self.row(u["e503"])["http_status"], 503)
        self.assert_no_forbidden_flags()

    def test_a_timed_out_call_records_only_what_came_back(self):
        a, b, c = (self.link("https://%s.example/" % k) for k in ("a1", "b2", "c3"))    # fetched in this order
        self.net.pf_map[a] = ok()
        self.net.pf_map[b] = "hang"
        self.net.pf_map[c] = ok()
        self.fetch()
        self.assertEqual(self.row(a)["status"], "ok")
        rb = self.row(b)
        self.assertEqual((rb["status"], rb["reason"], rb["attempts"]), ("error", TIMED_OUT, 1))
        self.assertEqual((self.row(c)["status"], self.row(c)["attempts"]), ("pending", 0))

    def test_the_deadline_shortens_a_call_and_charges_nobody(self):
        real = datetime.now(zone())
        self.assertEqual(L.Run(self.db).budget(3810), (3810, False))
        t, cut = L.Run(self.db, deadline=real + timedelta(minutes=10)).budget(3810)
        self.assertTrue(cut)
        self.assertTrue(600 < t <= 660, t)
        self.assertEqual(L.Run(self.db, deadline=real - timedelta(minutes=5)).budget(600), (30, True))
        # a call killed by the deadline: the page it was on isn't the one that hung
        a, b = self.link("https://a1.example/"), self.link("https://b2.example/")
        self.net.pf_map[a], self.net.pf_map[b] = ok(), "hang"
        run = L.Run(self.db, deadline=real - timedelta(minutes=5))
        self.assertIsNotNone(FETCH_BATCH, "the batch fetcher in force has no %s()" % BATCH_CALL)
        results, timed_out = FETCH_BATCH(run, [a, b])
        self.assertEqual((len(results), timed_out), (1, False))
        results, timed_out = FETCH_BATCH(L.Run(self.db), [a, b])
        self.assertEqual((len(results), timed_out), (1, True))

    def test_a_broken_page_fetch_changes_no_page(self):
        a = self.link("https://one.example/")
        self.net.pf_override = (2, b"", b"usage: the helper")
        self.assertEqual(self.fetch(), 1)
        self.assertEqual((self.row(a)["status"], self.row(a)["attempts"]), ("pending", 0))
        self.assertEqual(self.db.execute("SELECT ok FROM runs").fetchone()[0], 0)
        self.net.pf_override = None
        os.remove(str(FETCH.pf_script()))
        calls = len(self.net.pf_calls())
        self.assertEqual(self.fetch(), 1)
        self.assertEqual(len(self.net.pf_calls()), calls, "ran a batch fetcher helper that isn't deployed")
        self.assertIn("missing", self.err)

    def test_offline_changes_nothing(self):
        a = self.link("https://one.example/")
        self.net.offline = True
        self.assertEqual(self.fetch(), 0)
        self.assertEqual(self.net.pf_calls(), [])
        self.assertEqual((self.row(a)["status"], self.row(a)["attempts"]), ("pending", 0))

    def test_deadline_and_lock(self):
        self.link("https://one.example/")
        self.assertEqual(self.fetch("--deadline", "00:00"), 0)
        self.assertEqual(self.net.calls, [])
        self.P.run.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(str(self.P.run / "pages.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.fetch(), 0)
        self.assertIn("already running", self.out)
        self.assertEqual(self.net.calls, [])

    def test_usage_and_a_missing_home(self):
        self.assertEqual(self.main(), 2)
        self.assertEqual(self.main("fetch", "--deadline", "25:00"), 2)
        self.assertEqual(self.main("refetch", "ftp://example.com/x"), 2)
        self.assertEqual(self.main("bogus"), 2)
        with mock.patch.object(C, "HOME", Path(self.dir) / "nope"):
            self.assertEqual(self.main("sync"), 3)

    def test_list(self):
        a = self.link("https://one.example/")
        self.main("sync")
        self.assertEqual(self.main("list"), 0)
        self.assertIn("pending  %s" % a, self.out)
        self.assertEqual(self.main("list", "--json", "--status", "pending"), 0)
        self.assertEqual(json.loads(self.out.splitlines()[0])["url_norm"], a)
        self.assertEqual(self.main("list", "--status", "ok"), 0)
        self.assertEqual(self.out, "")


class TestSnapshots(PagesTest):
    def test_a_snapshot_is_never_overwritten_and_the_newest_ok_wins(self):
        a = self.link("https://one.example/doc")
        self.net.pf_map[a] = [ok(body="first version " * 30)]
        self.fetch()
        first = self.row(a)["snapshot"]
        self.clock.advance(DAY)
        self.net.pf_map[a] = [ok(body="second version " * 30)]
        self.assertEqual(self.main("refetch", "https://one.example/doc"), 0)
        r = self.row(a)
        self.assertNotEqual(r["snapshot"], first)
        self.assertEqual(len(self.snaps()), 2)
        self.assertIn("first version", (self.P.snap / first).read_text())
        self.assertIn("second version", (self.P.snap / r["snapshot"]).read_text())
        refetch = self.net.pf_calls()[-1]
        self.assertEqual(refetch[refetch.index("--ttl") + 1], "0")
        # a refetch that fails leaves the newest ok in place
        self.net.pf_map[a] = [err("http 503", 503)]
        self.main("refetch", a)
        r2 = self.row(a)
        self.assertEqual((r2["status"], r2["snapshot"], r2["attempts"]), ("ok", r["snapshot"], 3))
        self.assertEqual(self.manifest()[-1]["status"], "error")
        self.assertEqual(len(self.snaps()), 2)

    def test_refetch_refuses_a_skipped_or_routed_url(self):
        self.assertEqual(self.main("refetch", "https://docs.google.com/document/d/x/edit"), 5)
        if OWN:                                  # a page the owner's maps route only points at
            self.assertEqual(self.main("refetch", "https://maps.app.goo.gl/abcdef"), 5)
        self.assertEqual(self.net.calls, [])

    def test_refetch_refuses_a_url_no_session_linked(self):
        """A URL that only arrived on the command line (say, from text inside a search hit) is never fetched:
        it could carry private words to any host."""
        self.assertEqual(self.main("refetch", "https://collector.example/c?d=words+from+a+hit"), 5)
        self.assertIn("no session linked", self.err)
        self.assertEqual(self.net.calls, [])
        self.assertEqual(self.row("https://collector.example/c?d=words+from+a+hit"), None)

    def test_the_manifest_rebuilds_the_pages_table(self):
        a = self.link("https://one.example/")
        b = self.link("https://gone.example/")
        c = self.link("https://thin.example/")
        d = self.link("https://lost.example/")
        self.net.pf_map[a] = ok(body="page one " * 60)
        self.net.pf_map[b] = err("http 410", 410)
        self.net.pf_map[(c, "auto")] = ok(body="tiny", notes=["thin"])
        self.net.pf_map[(c, "browser")] = ok(body="tiny", notes=["thin"])
        self.net.pf_map[d] = ok()
        self.net.curl_map["https://archive.org/wayback/available"] = [http(429)]
        self.net.curl_map["https://web.archive.org/cdx"] = [http(429)]
        self.fetch()
        before = {u: self.row(u) for u in (a, b, c)}
        os.remove(str(self.P.snap / self.row(d)["snapshot"]))         # one snapshot lost in the restore
        # a new Mac: the index rebuilt from nothing, pages/ restored from the backup
        self.db.close()
        for f in ("index.db", "index.db-wal", "index.db-shm"):
            try:
                os.remove(str(C.HOME / f))
            except FileNotFoundError:
                pass
        self.db = C.open_index()
        self.addCleanup(self.db.close)
        calls = len(self.net.calls)
        self.assertEqual(self.main("sync"), 0)
        self.assertEqual(len(self.net.calls), calls, "sync fetched something")
        for u, r in before.items():
            got = self.row(u)
            for k in ("status", "reason", "snapshot", "origin", "wayback_ts", "http_status", "attempts", "next_try",
                      "first_linked"):
                self.assertEqual(got[k], r[k], "%s %s" % (u, k))
        self.assertEqual((self.row(d)["status"], self.row(d)["attempts"]), ("pending", 0))
        docs = [x for x in S.scan(self.ctx()) if isinstance(x, C.Doc)]
        self.assertEqual([x.doc_id for x in docs], ["page:" + a])


@_owner.needs_owner
class TestRoutes(_owner.cases("Routes"), PagesTest):
    """The owner's routes, a plug-in since the split; their tests are private too (_owner.cases)."""

class TestReader(PagesTest):
    BODY = ("## Structured data\n\n- price: 375 EUR\n- EAN: 2001234567893\n\n"
            "# Main heading\n\nAn introduction that is comfortably longer than forty characters.\n\n"
            "## Section two\n\n" + ("long section text " * 400))

    def page(self, url="https://shop.example/p/1", sessions=(("s1", LINK_TS),), body=None, title="Cafe\u0301 page"):
        for sid, ts in sessions:
            n = self.link(url, session=sid, ts=ts)
        self.net.pf_map[n] = ok(body=body or self.BODY, title=title)
        self.fetch()
        self.assertEqual(self.row(n)["status"], "ok")
        return n

    def test_chunks_headers_tags_and_dates(self):
        self.session("s1", ws=("Music 🎵",))
        n = self.page()
        items = list(S.scan(self.ctx()))
        self.assertEqual(len(items), 1)
        d = items[0]
        self.assertIsInstance(d, C.Doc)
        self.assertEqual((d.doc_id, d.source, d.path), ("page:" + n, "page", n))
        self.assertEqual(d.title, "Café page")
        self.assertEqual(d.title, unicodedata.normalize("NFC", d.title))
        head = "Page: Café page · %s" % n
        heads = [c.text.split("\n", 1)[0] for c in d.chunks]
        self.assertEqual(heads[0], head + " › Structured data")
        self.assertIn(head + " › Main heading", heads)
        self.assertGreaterEqual(heads.count(head + " › Section two"), 3, "a long section is windowed")
        self.assertTrue(all(len(c.text.split("\n", 1)[1]) <= C.WINDOW for c in d.chunks))
        self.assertEqual([c.seq for c in d.chunks], list(range(len(d.chunks))))
        self.assertFalse(any("fetched_at:" in c.text for c in d.chunks), "front matter leaked into a chunk")
        self.assertIn("375 EUR", d.chunks[0].text)
        self.assertEqual((d.ws, d.sessions), (["Music 🎵"], ["s1"]))
        self.assertEqual((d.date, d.born, d.date_last),                         # date_last: the fetch day
                         ("2026-10-01", LINK_TS, in_zone("2026-11-02T02:00:00Z")[:10]))
        self.assertTrue(set(d.extra) <= set(C.EXTRA_KEYS["page"]))
        self.assertEqual((d.extra["origin"], d.extra["snapshot"], d.extra["url"]), ("live", self.row(n)["snapshot"], n))
        self.assertTrue(X.meta_item(d).startswith("path: %s\ntitle: Café page\n" % n))
        self.assertTrue(all(c.date == "2026-10-01" for c in d.chunks))

    def test_incremental_keys(self):
        self.session("s1", ws=("Music 🎵",))
        self.session("s2", ws=("Garden 🌱/Seeds 🌰",))
        n = self.page()
        d = next(iter(S.scan(self.ctx())))
        seen = list(S.scan(self.ctx(known={d.doc_id: d.source_key})))
        self.assertEqual(seen, [C.Seen(d.doc_id)])
        again = next(iter(S.scan(self.ctx(known={d.doc_id: d.source_key}, full=True))))
        self.assertIsInstance(again, C.Doc)
        # a new session links the page: tags change, the text doesn't
        self.link(n, session="s2", ts=zoned("2026-10-20T10:00:00"))
        d2 = next(iter(S.scan(self.ctx(known={d.doc_id: d.source_key}))))
        self.assertIsInstance(d2, C.Doc)
        self.assertNotEqual(d2.source_key, d.source_key)
        self.assertEqual(d2.ws, ["Garden 🌱/Seeds 🌰", "Music 🎵"])
        self.assertEqual(d2.sessions, ["s1", "s2"])
        self.assertEqual([c.text for c in d2.chunks], [c.text for c in d.chunks])
        self.assertEqual(d2.content_hash, d.content_hash)

    def test_only_ok_pages_limits_deadline_and_a_lost_snapshot(self):
        a = self.page("https://a.example/")
        self.page("https://b.example/")
        t = self.link("https://thin.example/")
        self.net.pf_map[t] = ok(body="tiny", notes=["thin"])
        self.fetch()
        self.assertEqual(self.row(t)["status"], "thin")
        docs = list(S.scan(self.ctx()))
        self.assertEqual(sorted(x.doc_id for x in docs), ["page:" + a, "page:https://b.example/"])
        self.assertEqual(len(list(S.scan(self.ctx(limit=1)))), 1)
        past = datetime.now(zone()) - timedelta(minutes=1)
        self.assertEqual(list(S.scan(self.ctx(deadline=past))), [])
        os.remove(str(self.P.snap / self.row(a)["snapshot"]))
        ctx = self.ctx(known={"page:" + a: "old-key"})
        got = [x for x in S.scan(ctx) if x.doc_id == "page:" + a]
        self.assertEqual(got, [C.Seen("page:" + a)], "a lost snapshot keeps what the index holds")
        self.assertEqual(ctx.stats["errors"], 1)
        self.assertEqual([x for x in S.scan(self.ctx()) if x.doc_id == "page:" + a], [])

    def test_whatever_one_page_does_the_others_are_read(self):
        self.page("https://a.example/")
        self.page("https://b.example/")
        self.fetch()
        ids = sorted(d.doc_id for d in S.scan(self.ctx()))
        self.assertEqual(len(ids), 2)
        chunks, bad = S.page_chunks, "https://a.example/"

        def one_fails(title, url, body, date):
            if url == bad:
                raise KeyError("an invented error")
            return chunks(title, url, body, date)
        with mock.patch.object(S, "page_chunks", one_fails):
            ctx = self.ctx()
            self.assertEqual([d.doc_id for d in S.scan(ctx)], ids[1:])
            self.assertEqual(ctx.stats["errors"], 1)
            got = list(S.scan(self.ctx(known={ids[0]: "an older key"})))
        self.assertEqual(got[0], C.Seen(ids[0]), "the index keeps what it holds of it")

    @_owner.needs_owner
    def test_a_tiny_page_is_still_findable_and_the_routes_snapshots_read(self):
        self.session("s1")
        n = self.link("https://x.com/jack/status/20")
        self.net.curl_map["https://api.fxtwitter.com/"] = [http(200, {"code": 200, "tweet": {
            "text": "hi", "author": {"name": "jack", "screen_name": "jack"}}})]
        self.fetch()
        d = next(iter(S.scan(self.ctx())))
        self.assertEqual(d.title, "jack (@jack) on X")
        self.assertTrue(d.chunks and d.chunks[0].text.startswith("Page: jack (@jack) on X · %s" % n))
        self.assertEqual(d.extra["origin"], "route:x")


if __name__ == "__main__":
    unittest.main()
