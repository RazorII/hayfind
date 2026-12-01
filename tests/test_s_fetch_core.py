"""test_s_fetch_core.py: the core's own page fetching (fetch.py) without the fetcher and routes registered in
place: pages.fetch off by default (a stranger's profile requests nothing at all), the user agent and curl from
the profile, the plain fetcher (snapshots, outcomes, redirects followed by hand and checked, addresses checked and
pinned, Wayback captures), and the route and fetcher plug-in API (load_plugin_modules, one route = one callable
with its own interpreter, taken names refused, per-run caps, pages.fetcher).

No network, ever: every curl and helper call goes through FakeNet, which answers from scripted responses and fails
the test on anything it wasn't told about; name lookups go through a fake resolver, and the socket module's own
lookups and connections fail the test if anything reaches them. Each test gets its own /tmp state and a fake clock.
"""
from __future__ import annotations

import collections
import contextlib
import io
import json
import os
import random
import shutil
import string
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True
from _harness import SWEEP_DIR, require_temp_home, zone  # noqa: E402
if SWEEP_DIR.is_dir():
    sys.path.insert(1, str(SWEEP_DIR))

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_fetch_core")             # the runner gives every path a temp folder

from hayfind import common as C            # noqa: E402
from hayfind import config                 # noqa: E402
from hayfind import fetch as L             # noqa: E402

T0 = datetime(2026, 11, 2, 9, 0, 0, tzinfo=zone())
LINK_TS = (T0 - timedelta(days=30)).isoformat(timespec="seconds")
HOUR = 3600
PUBLIC = ["203.0.113.34"]                 # an RFC 5737 documentation address: no LAN net of fetch.py holds it


def profile(**over):
    """A profile built by hand: the defaults with `over` merged in (keys the file loader may not know yet)."""
    return config.Profile(config.merge(config.defaults(), over))


STRANGER = profile()
ON = profile(pages={"fetch": True})


def http(code, body=b"", headers=None):
    return (code, dict(headers or {}), body if isinstance(body, bytes) else json.dumps(body).encode())


def html(title, *paras):
    return http(200, ("<html><head><title>%s</title><script>var x = 'never';</script></head><body><nav>menu words"
                      "</nav><h1>%s</h1>%s</body></html>" % (title, title, "".join("<p>%s</p>" % p for p in paras))
                      ).encode(), {"Content-Type": "text/html; charset=utf-8"})


LONG = " ".join("word%d" % i for i in range(80))
AVAIL_NONE = http(200, {"url": "x", "archived_snapshots": {}})
CDX_NONE = http(200, b"[]")


class Clock(object):
    def __init__(self):
        self.mono, self.now, self.slept = 1000.0, T0, []

    def advance(self, s):
        self.mono += s
        self.now += timedelta(seconds=s)

    def sleep(self, s):
        self.slept.append(s)
        self.advance(s)


class FakeNet(object):
    """Stands in for fetch.RUNNER: curl answers per URL (exact, else the longest matching prefix; a list is used up
    in order, its last answer repeating), helper scripts answer by file name; anything else fails the test."""

    def __init__(self, t):
        self.t = t
        self.calls, self.pages, self.helpers = [], {}, {}
        self.curls = {L.CURL}

    def run(self, argv, timeout):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if argv[0] in self.curls:
            url = argv[-1]
            self.t.clock.advance(0.4)
            if url == L.PROBE_URL:
                return self._http(http(200, b"Success"))
            keys = [k for k in self.pages if url == k] or sorted((k for k in self.pages if url.startswith(k)), key=len)
            if not keys:
                raise AssertionError("unexpected curl: " + url)
            resps = self.pages[keys[-1]]
            return self._http(resps[0] if len(resps) == 1 else resps.pop(0))
        script = argv[2] if argv[1:2] == ["-s"] else (argv[1] if len(argv) > 1 else "")   # a route's runs with -s
        name = os.path.basename(script)
        if name in self.helpers:
            return self.helpers[name](argv)
        raise AssertionError("unexpected command: %r" % argv)

    @staticmethod
    def _http(r):
        mark = L._CODE_MARK.encode()
        if r == "timeout":
            return 28, mark + b"000", b"curl: (28) Operation timed out after 30001 milliseconds"
        if r == "toobig":
            return 63, mark + b"200", b"curl: (63) Maximum file size exceeded"
        if r == "nocurl":
            return 127, b"", b"[Errno 2] No such file or directory"
        code, headers, body = r
        head = ("HTTP/2 %d \r\n" % code + "".join("%s: %s\r\n" % kv for kv in headers.items()) + "\r\n").encode()
        return 0, head + body + mark + str(code).encode(), b""

    def curl_urls(self):
        return [c[-1] for c in self.calls if c[0] in self.curls and c[-1] != L.PROBE_URL]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="hf-fc-", dir="/tmp"))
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
        self.clock = Clock()
        self.net = FakeNet(self)
        self.dns, self.resolved = {}, []
        for target, name, value in (
                (C, "HOME", home), (C, "P", self.P), (C, "ROOTS", roots),
                (L, "RUNNER", self.net), (L, "_now", lambda: self.clock.now), (L, "_mono", lambda: self.clock.mono),
                (L, "_sleep", self.clock.sleep), (L, "_resolve", self.resolve)):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        for name in ("socket.getaddrinfo", "socket.create_connection"):
            p = mock.patch(name, side_effect=AssertionError("the network was reached"))
            p.start()
            self.addCleanup(p.stop)
        self.db = C.open_index()
        self.addCleanup(self.db.close)

    def resolve(self, host, port):
        self.resolved.append((host, port))
        v = self.dns.get(host, PUBLIC)
        if isinstance(v, Exception):
            raise v
        return list(v)

    def link(self, url, session="s1"):
        u = C.normalize_url(url)
        self.assertIsNotNone(u, url)
        self.db.execute("INSERT OR IGNORE INTO links(url_norm, session_id, kind, first_ts) VALUES (?,?,?,?)",
                        (u, session, "pasted", LINK_TS))
        self.db.commit()
        return u

    def row(self, url):
        return L._row(self.db, url)

    def main(self, *args, **kw):
        out, errs = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errs):
            rc = L.main(list(args), **kw)
        self.out, self.err = out.getvalue(), errs.getvalue()
        return rc

    def gap(self, url):
        r = self.row(url)
        return (C.parse_ts(r["next_try"]) - C.parse_ts(r["fetched_at"])).total_seconds()

    def snapshot(self, url):
        return (self.P.snap / self.row(url)["snapshot"]).read_text()


class TestFetchingIsOffByDefault(Base):
    def setUp(self):
        super().setUp()
        self.urls = [self.link(u) for u in ("https://example.org/a", "https://youtu.be/abcdefghijk",
                                            "https://x.com/jack/status/20", "https://example.org/gone")]
        self.db.execute("INSERT INTO pages(url_norm, url, status, reason, attempts, next_try) VALUES "
                        "(?, ?, 'pending', 'wayback-queued', 1, ?)", (self.urls[3], self.urls[3], LINK_TS))
        self.db.commit()

    def assert_nothing_requested(self):
        self.assertEqual(self.net.calls, [], "a request went out")
        self.assertEqual(self.resolved, [], "a name was looked up")

    def run_all(self, **kw):
        for args in (("fetch",), ("fetch", "--all"), ("fetch", "--retry"), ("fetch", "--new", "--max", "5")):
            self.assertEqual(self.main(*args, **kw), 0, args)
            self.assertIn("fetching is off", self.err)
        self.assertEqual(self.main("refetch", self.urls[0], **kw), 5)
        self.assertIn("fetching is off", self.err)

    def test_a_strangers_profile_makes_no_request(self):
        self.run_all(profile=STRANGER)
        self.assert_nothing_requested()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM pages").fetchone()[0], 1, "only the row made above")
        self.assertFalse(self.P.manifest.exists())
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)

    def test_so_do_a_profile_file_without_the_key_and_no_profile_at_all(self):
        empty = Path(self.dir) / "empty-home"
        empty.mkdir()
        p = Path(self.dir) / "profile.json"
        p.write_text(json.dumps({"contract": "profile", "contract_version": 1, "pages": {"fetch": False}}))
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(p)}):
            self.run_all()
        p.write_text(json.dumps({"contract": "profile", "contract_version": 1}))
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(p)}):
            self.run_all()
        with mock.patch.dict(os.environ, {"HOME": str(empty)}):
            os.environ.pop("HAYFIND_PROFILE", None)
            self.run_all()
        self.assert_nothing_requested()

    def test_sync_still_queues_and_requests_nothing(self):
        self.assertEqual(self.main("sync", profile=STRANGER), 0)
        self.assert_nothing_requested()
        st = {u: self.row(u)["status"] for u in self.urls}
        self.assertEqual(st[self.urls[0]], "pending")
        self.assertEqual(st[self.urls[2]], "pending")
        self.assertEqual(self.main("list", profile=STRANGER), 0)

    def test_a_profile_that_cant_be_read_fetches_nothing(self):
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(Path(self.dir) / "nope.json")}):
            self.assertEqual(self.main("fetch", "--all"), 1)
            self.assertIn("can't be read", self.err)
            self.assertEqual(self.main("refetch", self.urls[0]), 1)
        self.assert_nothing_requested()

    def test_sync_goes_on_with_a_profile_that_cant_be_read(self):
        p = Path(self.dir) / "broken.json"
        p.write_text("{not json")
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(p)}):
            self.assertEqual(self.main("sync"), 0, self.err)
            self.assertIn("sync requests nothing", self.err)
            self.assertEqual(self.main("list"), 0, self.err)
        self.assert_nothing_requested()
        self.assertEqual(self.row(self.urls[0])["status"], "pending")


class TestSettings(Base):
    def setUp(self):
        super().setUp()
        self.u = self.link("https://example.org/a")
        self.net.pages[self.u] = [html("A page", LONG)]

    def agents(self):
        return {c[c.index("-A") + 1] for c in self.net.calls if "-A" in c}

    def test_the_default_user_agent(self):
        self.assertEqual(self.main("fetch", profile=ON), 0, self.err)
        self.assertEqual(self.agents(), {L.UA})
        self.assertNotIn("Local", L.UA)

    def test_the_profiles_user_agent_and_curl(self):
        curl = "/opt/example/bin/curl"
        self.net.curls.add(curl)
        prof = profile(pages={"fetch": True, "user_agent": "TestAgent/2 (+https://example.org/bot)"},
                       tools={"curl": curl})
        self.assertEqual(self.main("fetch", profile=prof), 0, self.err)
        self.assertEqual(self.agents(), {"TestAgent/2 (+https://example.org/bot)"})
        self.assertEqual({c[0] for c in self.net.calls}, {curl})
        self.assertEqual(self.row(self.u)["status"], "ok")

    def test_unusable_settings_fetch_nothing(self):
        for prof in (profile(pages={"fetch": True, "user_agent": "a\r\nX-Injected: 1"}),
                     profile(pages={"fetch": True, "user_agent": ""}),
                     profile(pages={"fetch": "yes"}),
                     profile(pages={"fetch": True, "fetcher": "Not A Name"}),
                     profile(pages={"fetch": True}, tools={"curl": "curl"})):
            self.assertEqual(self.main("fetch", profile=prof), 1, prof.data["pages"])
        self.assertEqual(self.net.calls, [])


class TestPlainFetcher(Base):
    def fetch(self, *args, **kw):
        return self.main("fetch", *args, profile=kw.get("profile", ON))

    def test_a_page_becomes_a_snapshot(self):
        u = self.link("https://example.org/article?id=7")
        self.net.pages[u] = [http(200, ("<html><head><title>The &amp; title</title><style>p {}</style></head><body>"
                                        "<nav>skip me</nav><h1>Big</h1><p>%s</p><ul><li>one</li><li>two</li></ul>"
                                        "<script>no()</script><footer>foot</footer></body></html>" % LONG).encode(),
                                  {"Content-Type": "text/html"})]
        self.assertEqual(self.fetch(), 0, self.err)
        r = self.row(u)
        self.assertEqual((r["status"], r["origin"], r["http_status"], r["attempts"]), ("ok", "live", 200, 1))
        self.assertEqual(r["snapshot"], L.pf_name(u))
        text = self.snapshot(u)
        meta, body = L.front_matter(text)
        self.assertEqual((meta["title"], meta["fetch"], meta["url"]), ("The & title", "plain", u))
        self.assertIn("# Big", body)
        self.assertIn("- one\n\n- two", body)
        for gone in ("skip me", "no()", "foot", "p {}"):
            self.assertNotIn(gone, body)
        (call,) = [c for c in self.net.calls if c[-1] == u]
        self.assertNotIn("-L", call)
        self.assertEqual(call[call.index("--proto") + 1], "=http,https")
        self.assertEqual(call[call.index("--resolve") + 1], "example.org:443:203.0.113.34")
        self.assertEqual(self.resolved, [("example.org", 443)])
        self.assertEqual(os.listdir(str(self.P.pages / ".incoming")), [])

    def test_outcomes_map_like_any_fetchers(self):
        u = {k: self.link("https://%s.example.org/p" % k) for k in
             ("thin", "e404", "e401", "e403", "e503", "nx", "lan", "pdf", "slow", "big")}
        n = self.net.pages
        n[u["thin"]] = [html("T", "few words")]
        n[u["e404"]] = [http(404, b"gone")]
        n[u["e401"]] = [http(401, b"who")]
        n[u["e403"]] = [http(403, b"no")]
        n[u["e503"]] = [http(503, b"busy")]
        n[u["pdf"]] = [http(200, b"%PDF-1.4", {"Content-Type": "application/pdf"})]
        n[u["slow"]] = ["timeout"]
        n[u["big"]] = ["toobig"]
        n["https://archive.org/wayback/available"] = [AVAIL_NONE]
        n["https://web.archive.org/cdx"] = [CDX_NONE]
        self.dns["nx.example.org"] = OSError("nodename nor servname provided")
        self.dns["lan.example.org"] = ["203.0.113.35", "10.0.0.5"]
        self.assertEqual(self.fetch("--new"), 0, self.err)
        R = {k: self.row(v) for k, v in u.items()}
        self.assertEqual((R["thin"]["status"], R["thin"]["reason"]), ("thin", "thin (plain has no browser mode)"))
        self.assertEqual((R["e404"]["status"], R["e404"]["reason"], R["e404"]["http_status"]),
                         ("dead", "no Wayback capture", 404))
        self.assertEqual(R["e401"]["status"], "skipped")
        self.assertTrue(R["e401"]["reason"].startswith("logged-in page"))
        self.assertEqual((R["e403"]["status"], self.gap(u["e403"])), ("blocked", HOUR))
        self.assertEqual((R["e503"]["status"], R["e503"]["http_status"], self.gap(u["e503"])), ("error", 503, HOUR))
        self.assertEqual((R["nx"]["status"], R["nx"]["reason"]), ("dead", "no Wayback capture"))
        self.assertEqual(R["lan"]["status"], "skipped")
        self.assertNotIn(u["lan"], self.net.curl_urls(), "a host with a LAN address was contacted")
        self.assertEqual((R["pdf"]["status"], R["pdf"]["next_try"]), ("error", None))
        self.assertEqual((R["slow"]["status"], R["slow"]["reason"], self.gap(u["slow"])), ("error", "timed out", HOUR))
        self.assertEqual((R["big"]["status"], R["big"]["next_try"]), ("error", None))

    def test_redirects_are_followed_by_hand_and_checked(self):
        a, c, d, e, f = (self.link("https://r%s.example.org/start" % k) for k in "acdef")
        rng = random.Random(2026)                # an invented query token, made at run time: the same every run
        token = "".join(rng.choice(string.ascii_lowercase if i % 6 < 3 else string.digits) for i in range(15))
        n = self.net.pages
        n[a] = [http(301, b"", {"Location": "/moved"})]
        n["https://ra.example.org/moved"] = [html("Moved here", LONG)]
        n[c] = [http(302, b"", {"Location": "http://10.0.0.5/admin"})]
        n[d] = [http(302, b"", {"Location": "https://example.net/cb?token=" + token})]
        n[e] = [http(302, b"", {"Location": "https://inside.example.org/x"})]
        self.dns["inside.example.org"] = ["192.168.1.20"]
        n[f] = [http(302, b"", {"Location": "/loop%d" % i}) for i in range(10)]
        n["https://rf.example.org/loop"] = [http(302, b"", {"Location": "/loop"})]
        self.assertEqual(self.fetch(), 0, self.err)
        r = self.row(a)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(L.front_matter(self.snapshot(a))[0]["final_url"], "https://ra.example.org/moved")
        for url in (c, d):
            r = self.row(url)
            self.assertEqual(r["status"], "routed")
            self.assertTrue(r["reason"].startswith("redirected to a page that is never fetched"), r["reason"])
            for secret in ("10.0.0.5", token, "example.net"):
                self.assertNotIn(secret, r["reason"])
        self.assertNotIn("http://10.0.0.5/admin", self.net.curl_urls())
        self.assertFalse(any("example.net" in x for x in self.net.curl_urls()))
        self.assertEqual(self.row(e)["status"], "skipped")
        self.assertFalse(any("inside.example.org" in x for x in self.net.curl_urls()))
        self.assertEqual((self.row(f)["status"], self.row(f)["reason"]), ("error", "more than 5 redirects"))
        self.assertEqual(len([x for x in self.net.curl_urls() if x.startswith("https://rf.")]), 6)

    def test_a_wayback_capture_through_the_plain_fetcher(self):
        u = self.link("https://old.example.org/post")
        ts = "20250101022510"
        n = self.net.pages
        n[u] = [http(410, b"")]
        n["https://archive.org/wayback/available"] = [http(200, {"url": "x", "archived_snapshots": {"closest": {
            "status": "200", "available": True, "timestamp": ts, "url": "http://web.archive.org/web/%s/x" % ts}}})]
        n[L.id_url(u, ts)] = [html("Archived", LONG)]
        self.assertEqual(self.fetch(), 0, self.err)
        r = self.row(u)
        self.assertEqual((r["status"], r["origin"], r["wayback_ts"], r["http_status"]), ("ok", "wayback", ts, 410))
        archive = [i for i, c in enumerate(self.net.calls) if "archive.org" in c[-1]]
        self.assertEqual(len(archive), 2)
        self.assertEqual(self.resolved[-1], ("web.archive.org", 443))

    def test_a_curl_that_cant_run_fails_the_run_and_charges_no_page(self):
        u = self.link("https://example.org/a")
        self.net.pages[u] = ["nocurl"]
        self.assertEqual(self.fetch(), 1)
        self.assertIn("curl can't run", self.err)
        self.assertEqual((self.row(u)["status"], self.row(u)["attempts"]), ("pending", 0))


PLUGIN = '''
import json
from hayfind import fetch as F

PYTHON = %(python)r
HELPER = %(helper)r
HITS = []


def _match(url, p, host, path):
    if host != "notes.example.org":
        return None
    if path.startswith("/private"):
        return "skip", "a private notes page"
    if path.startswith("/about"):
        return "routed", "the notes site's about page (not fetched)"
    return "notes", path


def _fetch(run, row, arg):
    if arg == "/boom":
        raise ValueError("a bug in the route")
    rc, out, err, cut = F.run_helper(run, F.pieces().route("notes"), HELPER, [arg, "--json"], 60)
    HITS.append(arg)
    if rc != 0:
        F.live_failure(run, row, "error", "notes: exit %%s" %% rc, wayback=False)
        return
    d = json.loads(out)
    name, fetched_at, words = F.write_route_snapshot(run, row["url"], d["title"], d["body"], "route:notes", "notes")
    F.record(run, row, F.Outcome("ok", None, name, fetched_at, "route:notes"))


def _live(run, rows):
    for row in rows:
        F.record(run, row, F.Outcome("error", "seen by the other fetcher"))


def _capture(run, url):
    return [], False


PAGE_ROUTE = F.Route("notes", _match, fetch=_fetch, python=PYTHON, per_run=2, order=5)
PAGE_FETCHER = F.Fetcher("other", live=_live, capture=_capture, installed=lambda: INSTALLED[0], order=10)
INSTALLED = [False]
'''

BAD_PLUGIN = '''
from hayfind import fetch as F

PAGE_ROUTES = [F.Route("notes", lambda *a: None), F.Route("Bad", lambda *a: None)]
'''

BROKEN_PLUGIN = '''
from hayfind import fetch as F

def _match(url, p, host, path):
    if host == "notes.example.org" and path.startswith("/private"):
        return "skip", "a private notes page"
    return None

PAGE_ROUTE = F.Route("keep_private", _match, order=1)
raise ImportError("a dependency is missing today")
'''

import _owner                            # noqa: E402

# A batch page fetcher from a plug-in (the core registers only plain): the owner's, a plug-in since the private
# split, with the private folder; else the tests' stand-in (_owner.fetcher), which counts as installed the same way.
FETCH = _owner.fetcher()
INPLACE_FETCHER = FETCH.PAGE_FETCHERS[0].name
FETCH_FOLDER = str(_owner.PLUGINS if _owner.HAVE else _owner.FETCHER_PLUGINS)


class TestRouteApi(Base):
    def setUp(self):
        super().setUp()
        self.plugins = Path(self.dir) / "plugins"
        self.plugins.mkdir()
        self.python = Path(self.dir) / "route-python"
        self.python.write_text("# a stand-in interpreter: FakeNet answers instead\n")
        self.helper = self.plugins / "_notes_helper.py"                 # _*: never loaded as a plug-in
        self.helper.write_text("# FakeNet answers instead\n")
        (self.plugins / "notes_route.py").write_text(PLUGIN % {"python": str(self.python), "helper": str(self.helper)})
        self.bad = Path(self.dir) / "bad-plugins"
        self.bad.mkdir()
        (self.bad / "bad_routes.py").write_text(BAD_PLUGIN)
        self.net.helpers["_notes_helper.py"] = self.notes_helper
        self.prof = profile(pages={"fetch": True}, plugin_paths=[str(self.plugins)])

    def notes_helper(self, argv):
        return 0, json.dumps({"title": "Note %s" % argv[3], "body": "note text " * 40}).encode(), b""

    def plugin(self):
        from hayfind import registry
        (mod, _), = registry.load_plugin_modules([str(self.plugins)])
        return mod

    def test_a_plugin_route_with_its_own_interpreter(self):
        notes = [self.link("https://notes.example.org/n%d" % i) for i in range(3)]
        priv = self.link("https://notes.example.org/private/1")
        about = self.link("https://notes.example.org/about")
        self.assertEqual(self.main("fetch", profile=self.prof), 0, self.err)
        helper_calls = [c for c in self.net.calls if c[0] == str(self.python)]
        self.assertEqual(len(helper_calls), 2, "per_run caps it at 2")
        for c in helper_calls:
            self.assertEqual(c[1:3], ["-s", str(self.helper)])
            self.assertEqual(c[4], "--json")
        st = collections.Counter(self.row(u)["status"] for u in notes)
        self.assertEqual(st, {"ok": 2, "pending": 1})
        done = [u for u in notes if self.row(u)["status"] == "ok"][0]
        self.assertEqual(self.row(done)["origin"], "route:notes")
        self.assertIn("note text", self.snapshot(done))
        self.assertEqual((self.row(priv)["status"], self.row(priv)["reason"]), ("skipped", "a private notes page"))
        self.assertEqual(self.row(about)["status"], "routed")
        self.assertNotIn("plug-in refused", self.err)
        self.assertEqual(self.resolved, [], "a route's page never goes through the plain fetcher")
        self.assertEqual(self.main("refetch", notes[2], profile=self.prof), 0, self.err)   # refetch: no cap
        self.assertEqual(self.row(notes[2])["status"], "ok")

    def test_the_in_place_routes_keep_their_names_and_a_plugin_loads_once(self):
        prof = profile(pages={"fetch": True}, plugin_paths=[str(self.plugins), str(self.bad)])
        with L.activated(L.load_settings(prof)) as pc:
            self.assertEqual([r.name for r in pc.routes], ["notes"])     # the core registers no route of its own
            self.assertEqual(pc.origins["plain"], "hayfind.fetch")
            self.assertEqual(pc.origins["notes"], "plugin:" + str(self.plugins / "notes_route.py"))
            self.assertTrue(any("taken" in x for x in pc.refused))
            self.assertTrue(any("lowercase name" in x for x in pc.refused))
            self.assertEqual(L.classify("https://notes.example.org/n1"), ("notes", "/n1"))
        self.assertEqual(L.classify("https://notes.example.org/n1"), ("fetch", "https://notes.example.org/n1"),
                         "outside main, only the routes registered here")

    def test_a_redirect_to_a_routes_page_runs_the_route(self):
        u = self.link("https://short.example.org/n")
        self.net.pages[u] = [http(302, b"", {"Location": "https://notes.example.org/n9"})]
        self.assertEqual(self.main("fetch", profile=self.prof), 0, self.err)
        self.assertEqual((self.row(u)["status"], self.row(u)["origin"]), ("ok", "route:notes"))
        self.assertEqual(self.plugin().HITS[-1], "/n9")

    def test_a_routes_own_bug_fails_the_run_not_the_page(self):
        u = self.link("https://notes.example.org/boom")
        self.assertEqual(self.main("fetch", profile=self.prof), 1)
        self.assertIn("route notes: ValueError", self.err)
        self.assertEqual((self.row(u)["status"], self.row(u)["attempts"]), ("pending", 0))

    def test_a_missing_interpreter_fails_the_run(self):
        self.python.unlink()
        u = self.link("https://notes.example.org/n1")
        self.assertEqual(self.main("fetch", profile=self.prof), 1)
        self.assertIn("is missing", self.err)
        self.assertEqual((self.row(u)["status"], self.row(u)["attempts"]), ("pending", 0))

    def test_pages_fetcher_names_a_fetcher_and_unset_the_first_installed_wins(self):
        u = self.link("https://example.org/a")
        self.net.pages[u] = [html("A", LONG)]
        self.assertEqual(self.main("fetch", profile=profile(pages={"fetch": True, "fetcher": "other"},
                                                           plugin_paths=[str(self.plugins)])), 0, self.err)
        self.assertEqual((self.row(u)["status"], self.row(u)["reason"]), ("error", "seen by the other fetcher"))
        self.assertEqual(self.net.curl_urls(), [], "the named fetcher, not the plain one")
        v = self.link("https://example.org/b")
        self.net.pages[v] = [html("B", LONG)]
        self.assertEqual(self.main("fetch", profile=self.prof), 0, self.err)          # 'other' isn't installed
        self.assertEqual(self.row(v)["status"], "ok")
        self.plugin().INSTALLED[0] = True
        w = self.link("https://example.org/c")
        self.assertEqual(self.main("fetch", profile=self.prof), 0, self.err)
        self.assertEqual(self.row(w)["reason"], "seen by the other fetcher")
        self.plugin().INSTALLED[0] = False

    def assert_nothing_requested(self, *urls):
        self.assertEqual(self.net.calls, [], "a request went out")
        self.assertEqual(self.resolved, [], "a name was looked up")
        for u in urls:
            self.assertEqual((self.row(u)["status"], self.row(u)["attempts"]), ("pending", 0))

    def test_a_refused_route_stops_fetch_and_refetch_but_not_sync(self):
        prof = profile(pages={"fetch": True}, plugin_paths=[str(self.plugins), str(self.bad)])
        self.assertEqual(self.main("sync", profile=prof), 0, self.err)               # sync requests nothing
        self.assertIn("the name is taken", self.err)
        u = self.link("https://example.org/a")
        n = self.link("https://notes.example.org/n1")
        self.assertEqual(self.main("sync", profile=prof), 0, self.err)
        for args in (("fetch",), ("fetch", "--all"), ("refetch", u)):
            self.assertEqual(self.main(*args, profile=prof), 1, args)
            self.assertIn("plug-in refused", self.err)
            self.assertIn("lowercase name", self.err)
            self.assertIn("nothing was requested", self.err)
        self.assert_nothing_requested(u, n)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM runs WHERE kind='pages'").fetchone()[0], 2,
                         "only the two syncs ran")

    def test_a_plugin_that_fails_to_load_requests_nothing(self):
        """A skip route that doesn't load must not let its pages out: the run fails closed."""
        broken = Path(self.dir) / "broken-plugins"
        broken.mkdir()
        (broken / "keep_private.py").write_text(BROKEN_PLUGIN)
        prof = profile(pages={"fetch": True}, plugin_paths=[str(broken)])
        diary = self.link("https://notes.example.org/private/diary")
        other = self.link("https://example.org/a")
        self.net.pages[diary] = [html("Diary", LONG)]
        self.net.pages[other] = [html("A", LONG)]
        for args in (("fetch",), ("fetch", "--all"), ("refetch", diary)):
            self.assertEqual(self.main(*args, profile=prof), 1, args)
            self.assertIn("import_failed", self.err)
            self.assertIn("nothing was requested", self.err)
        self.assertEqual(self.main("sync", profile=prof), 0, self.err)
        self.assert_nothing_requested(diary, other)
        gone = profile(pages={"fetch": True}, plugin_paths=[str(Path(self.dir) / "no-such-folder")])
        self.assertEqual(self.main("fetch", profile=gone), 1, "a plug-in folder that isn't there fails closed too")
        self.assert_nothing_requested(diary, other)

    def test_the_named_in_place_fetcher_without_its_folder_fails_the_run(self):
        """Named in the profile, a plug-in's page fetcher fails loudly when its deploy is gone, never falling back
        to the plain fetcher."""
        self.assertFalse(FETCH.pf_script().parent.exists())
        u = self.link("https://example.org/a")
        self.net.pages[u] = [html("A", LONG)]
        self.assertEqual(self.main("fetch", profile=profile(pages={"fetch": True, "fetcher": INPLACE_FETCHER},
                                                            plugin_paths=[FETCH_FOLDER])), 1)
        self.assertIn("missing", self.err)
        self.assertEqual((self.row(u)["status"], self.row(u)["attempts"]), ("pending", 0))
        self.assertEqual(self.net.curl_urls(), [], "not the plain fetcher")

    def test_an_unknown_fetcher_fails_the_run_and_changes_no_page(self):
        u = self.link("https://example.org/a")
        self.assertEqual(self.main("fetch", profile=profile(pages={"fetch": True, "fetcher": "nosuch"})), 1)
        self.assertIn("no page fetcher called nosuch", self.err)
        self.assertEqual((self.row(u)["status"], self.row(u)["attempts"]), ("pending", 0))
        self.assertEqual(self.net.curl_urls(), [])


class TestHtmlText(unittest.TestCase):
    def test_blocks_headings_lists_and_what_is_left_out(self):
        title, body = L.html_to_text(
            "<!doctype html><html><head><meta charset=utf-8><title> A  title </title><style>x{}</style>"
            "<body><header>Site</header><h2>Part &lt;2&gt;</h2><p>First <b>bold</b> line<br>second line</p>"
            "<ol><li>a</li><li>b</li></ol><pre>  keep\n    this</pre><aside>ad</aside><form><p>in a form</p></form>"
            "<svg><title>icon</title></svg><button>Click</button></body></html>")
        self.assertEqual(title, "A title")
        self.assertEqual(body.split("\n\n"), ["Site", "## Part <2>", "First bold line", "second line", "- a", "- b",
                                              "  keep\n    this", "in a form"])

    def test_an_unclosed_head_and_no_title(self):
        title, body = L.html_to_text("<html><head><script>x()</script><body><h1>Only heading</h1><p>text</p>")
        self.assertEqual((title, body), ("Only heading", "# Only heading\n\ntext"))

    def test_charsets(self):
        latin = "<meta charset=\"iso-8859-1\"><p>caf\xe9</p>".encode("latin-1")
        self.assertIn("caf\xe9", L._decode(latin, "text/html"))
        self.assertIn("caf\xe9", L._decode("<p>caf\xe9</p>".encode("utf-8"), "text/html; charset=UTF-8"))
        self.assertIn("caf", L._decode(b"<p>caf\xe9</p>", "text/html; charset=no-such-charset"))


if __name__ == "__main__":
    unittest.main()
