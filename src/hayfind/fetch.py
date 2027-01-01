"""fetch.py: the web pages conversations linked: queue, fetch, Wayback, snapshots.

    pages sync                                         rebuild the pages table from pages/manifest.jsonl,
                                                       then queue every new link
    pages fetch [--new] [--retry] [--all] [--max N] [--deadline HH:MM]
    pages list [--status S] [--json] [--limit N]
    pages refetch URL                                  a new snapshot beside the old one; the newest ok wins

(The CLI's `pages …` and `hayfind-run fetch …` hand their arguments here.)

Fetching sends each linked URL off this Mac, so it is off unless the profile turns it on: with pages.fetch false
(the default) `fetch` requests nothing and `refetch` is refused (exit 5); `sync` and `list` work either way.

Which links: every `links` row the conversation reader wrote (pasted by the user, fetched in a session, cited in
a reply). URLs that only appeared in tool output never get a row, so they're never fetched.

The skip list runs before any request, again right before each one and on every redirect the core's
fetcher follows: logged-in pages, LAN addresses, API endpoints, downloads and any URL that carried credentials are
stored as `skipped` and never fetched, and so is any URL a plug-in's skip rule names (PAGE_SKIP_RULE =
SkipRule(...) or PAGE_SKIP_RULES = [...]: hosts never to contact, the user's own services). Skip rules are asked
after the credentials and scheme checks and before the core's own rules, in order, then by name.

How a page is fetched:
  * Routes first. A route is one site's own way in: its match() claims a URL and its fetch() reads the page,
    usually through a helper script on the route's own interpreter (run_helper), and writes a snapshot shaped
    like the fetcher's. The core registers none: a module in one of the profile's plugin_paths adds routes with
    PAGE_ROUTE = Route(...) or PAGE_ROUTES = [...] (loaded with registry.load_plugin_modules); a name that is
    taken is refused. A route that reads an API host itself says so with reads_api, so the API-endpoint rule
    lets those URLs through to it. While a plug-in folder has any problem (a module that fails to load, a route,
    fetcher or skip rule refused), fetch and refetch request nothing and exit 1: what didn't load could be a
    route or a skip rule that keeps pages on this Mac. sync and list go on.
  * Everything else goes to the page fetcher. The core's own is `plain`: one GET through /usr/bin/curl (or the
    profile's tools.curl; curl and not urllib, because /usr/bin/python3 links LibreSSL 2.8.3, whose TLS some
    sites refuse, while curl uses the system's), redirects followed by hand (at most 5, each target through the
    skip list and the routes), every address the host resolves to checked against the LAN ranges and the
    connection pinned to it, text and HTML only, turned into markdown with the standard library in a process of its
    own that sees nothing but the page (readers/fetched.py, for at most its HTML_SECONDS: a page past them is an
    error that timed out). Every curl here starts with -q (no .curlrc is
    read, so none can change redirects, logins or the proxy behind these checks) and -g (no URL globbing).
    pages.fetcher names another one (a plug-in's PAGE_FETCHER = Fetcher(...)); unset, the first one installed is
    used (by order, then name), and `plain` always is.
  * Every fetcher and route writes into this run's folder under pages/.incoming/; each finished file is then
    moved into pages/snap/, and a name that's taken gets the fetch time appended, so a snapshot is never
    overwritten.
  * A thin result (under 50 words, or a JS shell) is kept as `thin`; a fetcher with a browser mode retries it
    once that way.
  * Blocked pages, 5xx, other errors and timeouts are retried after 1 h, 1 day and 7 days, then go to Wayback.
  * 404, 410 and DNS failures are dead links: straight to Wayback.
  * Wayback, through curl: the availability API for the capture nearest first_linked, the CDX API when that
    errors or finds nothing, then the capture's id_ URL through the page fetcher in its static mode.
    At most one archive.org request every 3 s, and 30 a run (fetch --all: no count cap). A 429, a 5xx or a
    timeout leaves the page `pending` (reason wayback-retry) with a backoff of 1 h, 1 day, 7 days, 30 days,
    or longer when Retry-After says so. Only a clean "no capture" from both endpoints makes a page `dead`.
  * Requests the core makes carry the profile's pages.user_agent (UA below when it sets none).

Every attempt appends a line to pages/manifest.jsonl, so pages/ describes itself: after a restore or a new
Mac, `sync` rebuilds the pages table from it before anything is fetched again.

Exit codes: 0 done (per-page failures are page states, not run failures) · 1 a tool, the index, the profile or
a plug-in folder failed · 2 usage · 3 no ~/.hayfind (`hayfind setup` makes it) · 5 refused (refetch of a skipped or
routed URL, or with fetching off).

stdlib only; runs on /usr/bin/python3 3.9. Writes only under ~/.hayfind.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import email.utils
import fcntl
import hashlib
import ipaddress
import itertools
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

from hayfind import common as C
from hayfind import redact
from hayfind import removal
from hayfind import schema
from hayfind.cli import json_text, term_text
from hayfind.readers import runner as RUN

# ------------------------------------------------------------------ the tool it runs

CURL = "/usr/bin/curl"                      # SecureTransport; /usr/bin/python3's LibreSSL 2.8.3 is refused by some sites

# ------------------------------------------------------------------ limits

MAX_PER_RUN = 60                            # URLs per hourly run; fetch --all has no cap
WAYBACK_PER_RUN = 30                        # archive.org requests per run; fetch --all has no cap
WAYBACK_SPACING_S = 3.0                     # at most one archive.org request every 3 s, always
PF_TIMEOUT = 30                             # a page fetcher's per-page timeout (the plain fetcher's curl --max-time)
THIN_WORDS = 50
LIVE_BACKOFF = (3600, 86400, 7 * 86400)     # BLOCKED, 5xx, timeouts; after the third retry: Wayback
WAYBACK_BACKOFF = (3600, 86400, 7 * 86400, 30 * 86400)
UA = "hayfind/1 (personal archive lookup)"  # the default; the profile's pages.user_agent replaces it
PLAIN_MAX_BYTES = 5 * 1024 * 1024           # the plain fetcher reads at most this much of a page
PLAIN_REDIRECTS = 5
MAX_LOCATION = 8_000                        # characters of a redirect's target: no server takes a longer URL
MAX_ANSWER = 100_000                        # bytes of an archive.org answer; an honest one has a few hundred
MAX_RETRY_AFTER = 366 * 86400               # seconds: nobody means a longer wait
PLAIN_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
PLAIN_ACCEPT = "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1"
PROBE_URL = "https://www.apple.com/library/test/success.html"   # Apple's own captive-portal check
WAYBACK_REASONS = ("wayback-queued", "wayback-retry")
STATUSES = ("pending", "ok", "thin", "dead", "blocked", "routed", "skipped", "error")
COLS = ("url_norm", "url", "status", "reason", "snapshot", "fetched_at", "origin", "wayback_ts", "http_status",
        "attempts", "next_try", "first_linked")

# ------------------------------------------------------------------ clock and process hooks (tests replace them)

def _now():
    return datetime.now(C.ZONE).replace(microsecond=0)


_mono = time.monotonic
_sleep = time.sleep


def _iso(d):
    return d.isoformat(timespec="seconds") if d else None


def _one_line(s, limit=300):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


class EngineError(Exception):
    """A tool this step runs is missing or crashed: the page keeps its state, the run fails."""


def _killpg(pid, sig):
    try:
        os.killpg(pid, sig)
    except OSError:
        pass


class Runner:
    """Every process this module or a route starts goes through run(): curl, and the routes' and fetchers'
    helpers. The tests replace RUNNER with a stub, so no test ever touches the network."""

    def run(self, argv, timeout):
        """(returncode, stdout, stderr); returncode None on a timeout, with the output read so far.
        Its own process group, so a timeout reaches a helper's own children too (SIGTERM first, so a helper
        can tear down what it started), a clean env, and cwd $HOME, never ~/Documents. The env's PYTHONNOUSERSITE
        turns the user site-packages off for any Python it starts, with or without -s (a fetcher's helpers pass
        their own flags), so a .pth file there never runs with the job's permissions."""
        env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin", "HOME": str(Path.home()),
               "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}
        if os.environ.get("TMPDIR"):
            env["TMPDIR"] = os.environ["TMPDIR"]
        try:
            p = subprocess.Popen([str(a) for a in argv], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, cwd=str(Path.home()), env=env, start_new_session=True)
        except OSError as e:
            return 127, b"", str(e).encode()
        try:
            out, err = p.communicate(timeout=timeout)
            return p.returncode, out, err
        except subprocess.TimeoutExpired:
            _killpg(p.pid, signal.SIGTERM)
            try:
                out, err = p.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                _killpg(p.pid, signal.SIGKILL)
                out, err = p.communicate()
            return None, out or b"", err or b""


RUNNER = Runner()

# ------------------------------------------------------------------ the profile's settings

class SettingsError(Exception):
    """The profile can't be read, or one of its pages settings can't be used: nothing is fetched."""


@dataclass(frozen=True)
class Settings:
    """What the profile says about fetching. The defaults are a stranger's: nothing is fetched."""
    fetch: bool = False                      # pages.fetch
    user_agent: str = UA                     # pages.user_agent
    fetcher: Optional[str] = None            # pages.fetcher; None: the first one installed
    helper_python: Optional[str] = None      # pages.helper_python: an interpreter a plug-in route's helper may use
    curl: Optional[str] = None               # tools.curl; None: CURL
    plugin_paths: tuple = ()


_UA_OK = re.compile(r"[\x20-\x7e]{1,200}\Z")
_ACTIVE = [Settings(), None]                 # the settings in force, and the routes and fetchers built from them


def settings():
    return _ACTIVE[0]


def _curl():
    return settings().curl or CURL


def _path_value(profile, key):
    """One path-valued key, ~ expanded; None when unset."""
    v = profile.get(key, None)
    if v is None:
        return None
    if not isinstance(v, str) or not v.strip():
        raise SettingsError("%s must be a path" % key)
    p = profile.path_list(key)[0]
    if not os.path.isabs(p):
        raise SettingsError("%s must be an absolute path" % key)
    return p


def load_settings(profile=None):
    """The fetch settings of `profile` (config.load()'s profile when none is given). SettingsError when the profile
    can't be read or a pages setting can't be used."""
    if profile is None:
        try:
            from hayfind import config
            profile = config.load()
        except Exception as e:                          # noqa: BLE001: ProfileError, a missing config module
            raise SettingsError("the profile can't be read: %s" % e)
    fetch = profile.get("pages.fetch", False)
    if not isinstance(fetch, bool):
        raise SettingsError("pages.fetch must be true or false")
    ua = profile.get("pages.user_agent", None)
    if ua is not None and (not isinstance(ua, str) or not _UA_OK.match(ua)):
        raise SettingsError("pages.user_agent must be 1 to 200 printable ASCII characters")
    fetcher = profile.get("pages.fetcher", None)
    if fetcher is not None and (not isinstance(fetcher, str) or not ROUTE_NAME_RE.match(fetcher)):
        raise SettingsError("pages.fetcher must be a fetcher's name")
    paths = profile.get("plugin_paths", None)
    if paths is not None and not isinstance(paths, list):
        raise SettingsError("plugin_paths must be a list of folders")
    return Settings(fetch=fetch, user_agent=ua or UA, fetcher=fetcher,
                    helper_python=_path_value(profile, "pages.helper_python"), curl=_path_value(profile, "tools.curl"),
                    plugin_paths=tuple(profile.path_list("plugin_paths")))


@contextlib.contextmanager
def activated(st):
    """`st` in force, with the routes and fetchers its plug-in folders add, until the block ends."""
    old = list(_ACTIVE)
    _ACTIVE[0], _ACTIVE[1] = st, build_pieces(st.plugin_paths)
    try:
        yield _ACTIVE[1]
    finally:
        _ACTIVE[0], _ACTIVE[1] = old

# ------------------------------------------------------------------ curl

_CODE_MARK = "\n__hayfind_http_code__:"
_INTERIM = re.compile(rb"HTTP/[0-9.]+ 1[0-9][0-9](?![0-9])")          # "103 Early Hints" and the like


@dataclass
class Http:
    code: int                               # 0 when curl got no HTTP answer (DNS, refused, timeout, TLS)
    headers: dict
    body: bytes
    error: str = ""                         # curl's own, also when an answer broke off, stalled or was too large


def curl_get(url, timeout=30, most=None):
    """One GET through curl: no redirects, https only, headers kept for Retry-After; -q first (no .curlrc) and -g
    (no URL globbing), as for the plain fetcher. curl stops at `most` bytes, given that."""
    argv = [_curl(), "-q", "-g", "-sS", "-i", "--max-time", str(timeout), "--connect-timeout", "15", "--proto",
            "=https", "-A", settings().user_agent, "-H", "Accept: application/json", "-w", _CODE_MARK + "%{http_code}"]
    argv += (["--max-filesize", str(most)] if most else []) + [url]
    rc, out, err = RUNNER.run(argv, timeout + 15)
    return parse_curl(rc, out or b"", err or b"")


def _head_and_body(out):
    head, sep, body = out.partition(b"\r\n\r\n")
    if not sep:
        head, sep, body = out.partition(b"\n\n")
    return head, body


def parse_curl(rc, out, err):
    """What curl printed as an Http. Its `error` is set whenever curl itself failed, with an HTTP answer or not: the
    body can be short then."""
    mark = _CODE_MARK.encode()
    code = 0
    i = out.rfind(mark)
    if i >= 0:
        try:
            code = int(out[i + len(mark):].strip() or b"0")
        except ValueError:
            code = 0
        out = out[:i]
    headers, body = {}, b""
    if code:
        head, body = _head_and_body(out)
        while _INTERIM.match(head) and body:             # the answer comes after them
            head, body = _head_and_body(body)
        for line in head.decode("latin-1").splitlines()[1:]:
            k, s, v = line.partition(":")
            if s:
                headers[k.strip().lower()] = v.strip()
    error = "" if code and rc == 0 else (_one_line(err.decode("utf-8", "replace"), 200) or "curl exit %s" % rc)
    return Http(code, headers, body, error)


def retry_after(h):
    """Seconds a Retry-After header asks for, at most MAX_RETRY_AFTER, or None."""
    v = (h.headers or {}).get("retry-after")
    if not v:
        return None
    v = v.strip()
    if re.fullmatch("[0-9]+", v):
        return min(int(v[-9:]) if not v[:-9].strip("0") else MAX_RETRY_AFTER, MAX_RETRY_AFTER)
    try:
        d = email.utils.parsedate_to_datetime(v[:100])
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return min(max(0, int((d - _now()).total_seconds())), MAX_RETRY_AFTER)
    except Exception:                            # noqa: BLE001: the site wrote it, so it can be anything
        return None

# ------------------------------------------------------------------ hosts

_2LD = {"co", "com", "net", "org", "gov", "go", "ac", "or", "in", "edu", "mi", "ne", "gob", "nic"}


def site_label(host):
    """The registrable name's own label ('example' for www.example.com, and for shop.example.co.uk), ccTLD
    second levels handled without a suffix list."""
    labels = [x for x in (host or "").lower().rstrip(".").split(".") if x]
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _2LD:
        return labels[-3]
    return labels[-2] if len(labels) >= 2 else (labels[0] if labels else "")


def host_forms(host):
    """The host as given plus its percent-decoded, NFKC and punycode-decoded forms, so no spelling of a host a
    skip rule names slips past it."""
    h = (host or "").lower().rstrip(".")
    forms = {h, urllib.parse.unquote(h), unicodedata.normalize("NFKC", urllib.parse.unquote(h)).lower()}
    for f in list(forms):
        try:
            forms.add(f.encode("ascii").decode("idna").lower())
        except (UnicodeError, ValueError):
            pass
    return forms


_LAN_NETS = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24",
    "192.168.0.0/16", "198.18.0.0/15", "224.0.0.0/4", "240.0.0.0/4", "::/128", "::1/128", "64:ff9b:1::/48", "fc00::/7",
    "fe80::/10", "fec0::/10", "ff00::/8")]
_LAN_SUFFIXES = (".local", ".localhost", ".test", ".lan", ".internal", ".home.arpa")
_NUMBER = re.compile(r"[0-9]+|0x[0-9a-f]*")
_V4_TAILS = [ipaddress.ip_network(n) for n in ("::/96", "::ffff:0:0/96", "::ffff:0:0:0/96", "64:ff9b::/96")]


def lan_host(host):
    """Loopback, RFC 1918, link-local, 100.64/10, multicast and the other networks that aren't the internet's,
    .local/.localhost/.test, or a bare single-label name (it only resolves on the LAN). A host whose last label is a
    number is an address, and only four plain decimal numbers are read as one: any other spelling (octal, 0x, fewer
    parts) counts as local, since programs read it differently. The same holds for each form the host can be read in
    (host_forms)."""
    return any(_lan_form(h) for h in host_forms((host or "").strip("[]")))


def _lan_form(h):
    h = h.rstrip(".").strip("[]")
    try:
        ip = ipaddress.ip_address(h.split("%")[0])
    except ValueError:
        return (":" in h or h == "localhost" or h.endswith(_LAN_SUFFIXES) or "." not in h
                or _NUMBER.fullmatch(h.rpartition(".")[2]) is not None)
    return any(a.version == n.version and a in n for a in [ip] + _v4_inside(ip) for n in _LAN_NETS)


def _v4_inside(ip):
    """The IPv4 addresses an IPv6 address stands for: a mapped, translated or 6to4 one."""
    if ip.version == 4:
        return []
    out = [ipaddress.ip_address(int(ip) & 0xffffffff)] if any(ip in n for n in _V4_TAILS) else []
    return out + ([ip.sixtofour] if ip.sixtofour else [])

# ------------------------------------------------------------------ the skip list and the routes

LOGGED_IN_HOSTS = {"mail.google.com", "drive.google.com", "docs.google.com", "calendar.google.com",
                   "myaccount.google.com", "claude.ai", "console.anthropic.com", "icloud.com", "appleid.apple.com",
                   "dash.cloudflare.com", "console.cloud.google.com", "quickconnect.to"}
LOGGED_IN_SUFFIXES = (".icloud.com", ".1password.com", ".claude.ai", ".quickconnect.to")
LOGGED_IN_PREFIXES = ("accounts.", "login.", "signin.")
# A fetcher's blocked_reason for a page that wants a login: never public, so it is final and never goes to
# Wayback, which would only learn the URL. A bare http-403 isn't here: bot walls answer 403
# for public pages that Wayback does hold.
LOGIN_BLOCKS = ("login-wall", "http-401", "http-407")
# A query or fragment value this long, mixing letters and digits, reads as an id or token: such a URL is never
# sent to archive.org (its availability and CDX APIs receive the whole URL).
_OPAQUE = re.compile(r"(?=[A-Za-z0-9_.~%+/=-]*[A-Za-z])(?=[A-Za-z0-9_.~%+/=-]*[0-9])[A-Za-z0-9_.~%+/=-]{16,}")
DOWNLOAD_EXT = {".zip", ".dmg", ".pkg", ".7z", ".mkv", ".mp4", ".mov", ".iso"}


def _parts(url):
    try:
        p = urllib.parse.urlsplit(url)
        host = (p.hostname or "").lower().rstrip(".")
    except ValueError:
        return None, "", "/"
    return p, host, p.path or "/"


_DOTS = re.compile("[\u3002\uff0e\uff61]")                # what IDNA takes for a dot
_HOST = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*")
MAX_HOST = 2000                                          # characters as written; a name has 253 at most


def _name(host):
    """The name a URL's host is looked up and asked for by, in ASCII: IDNA turns other letters into it and drops invisible
    characters. ValueError for what can't be a name."""
    if ":" in host:
        return str(ipaddress.ip_address(host))
    name = urllib.parse.unquote(host) if "%" in host else host
    if not name.isascii() and len(name) <= MAX_HOST:
        name = name.encode("idna").decode("ascii")
    name = name.lower().rstrip(".")
    if len(name) > MAX_HOST or not _HOST.fullmatch(name):
        raise ValueError("not a host's name")
    if any(x.startswith("xn--") and _unsure(x[4:]) for x in name.split(".")):
        raise ValueError("not a host's name")
    return name


# Shown as nothing, and dropped by other programs: Hangul and Khmer fillers, and the selectors IDNA here doesn't know.
_NOTHING = re.compile("[\u115f\u1160\u17b4\u17b5\u180f\U000e0100-\U000e01ef]")
_JOINERS = "\u200c\u200d"                                # letters of a name in Persian and in the scripts of India


def _unsure(label):
    """Whether programs may read a label, by its Punycode, in different ways. IDNA here knows Unicode 3.2: a newer
    character stays as it is where others read the plain digit or letter NFKC makes of it, or drop it as invisible. No
    registered name has one, nor one this Python doesn't know."""
    try:
        chars = label.encode("ascii").decode("punycode")
    except ValueError:                                   # it stands for no other name
        return False
    return bool(_NOTHING.search(chars)) or any(
        unicodedata.normalize("NFKC", c) != c or c not in _JOINERS and unicodedata.category(c) in ("Cn", "Cf")
        for c in chars)


def _asked(url):
    """(url, parts, host, path) with the host by its name (_name): every check, every route and every request goes by
    these. `url` itself when that is how it's written; its key, its row and its snapshot stay as they are."""
    p, host, path = _parts(url)
    if p is None or not host:
        return url, None, "", path
    name = _name(host)
    if name != p.hostname:
        user, at, where = p.netloc.rpartition("@")
        port = where[where.rfind("]") + 1:].partition(":")
        p = p._replace(netloc=user + at + ("[%s]" % name if ":" in name else name) + port[1] + port[2])
        url = p.geturl()
    return url, p, name, path


def _spellings(url):
    """What a plug-in's rule or route is asked with: _asked(url), and the URL as it is written where that is another."""
    asked = _asked(url)
    return [asked] if asked[0] == url else [asked, (url,) + _parts(url)]


def skip_reason(url):
    """The skip-list rule that keeps `url` from ever being requested, else None."""
    if not url:
        return "not a URL"
    if redact.redact_url(url)[1]:
        return "credentials"                     # stored redacted, never fetched
    p, host, path = _parts(url)
    if p is not None and p.scheme.lower() not in ("http", "https"):
        return "not http(s)"                     # file: and the rest
    try:
        spellings = _spellings(url)
    except ValueError:
        return "not a valid URL"
    _url, p, host, path = spellings[0]
    if p is None:
        return "not a valid URL"
    low = urllib.parse.unquote(path).lower()
    for rule in pieces().skips:
        for spelling in spellings:
            why = _skip_rule(rule, *spelling)
            if why:
                return why
    hosts = [_DOTS.sub(".", urllib.parse.unquote(x[2])) for x in spellings]
    if any(h in LOGGED_IN_HOSTS or h.endswith(LOGGED_IN_SUFFIXES) or h.startswith(LOGGED_IN_PREFIXES)
           for x in hosts for h in host_forms(x)):
        return "logged-in page"
    if host == "github.com" and low.startswith("/settings"):
        return "logged-in page"
    if host in ("www.google.com", "google.com") and low.startswith("/calendar"):
        return "logged-in page"                  # an event link's eid encodes the event and an address
    if any(lan_host(x) for x in hosts):
        return "local or LAN"
    if host.startswith("api.") and not any(_read_by_a_route(*x) for x in spellings):
        return "API endpoint"
    if any(s in low + "/" for s in ("/api/", "/v1/", "/v2/")) or "/graphql" in low or low.endswith(".json"):
        return "API endpoint"
    if os.path.splitext(low)[1] in DOWNLOAD_EXT:
        return "download"
    return None


def _skip_rule(rule, url, p, host, path):
    """A plug-in skip rule's answer: its reason, or None. A rule that fails keeps the URL from being requested
    (fail closed: it may be the rule that names a host never to contact)."""
    try:
        why = rule.check(url, p, host, path)
    except Exception as e:                       # noqa: BLE001: a plug-in rule's own bug
        return "skip rule %s failed: %s" % (rule.name, type(e).__name__)
    if why is None or why is False:
        return None
    return _one_line(why, 200) or "skip rule %s" % rule.name


def _read_by_a_route(url, p, host, path):
    """True when a route in force reads this api.* URL itself (its reads_api says so)."""
    for route in pieces().routes:
        if route.reads_api is None:
            continue
        try:
            if route.reads_api(url, p, host, path):
                return True
        except Exception:                        # noqa: BLE001: a plug-in route's own bug: the rule stands
            continue
    return False


def classify(url):
    """What happens to a link: ('skip', reason) · ('routed', pointer: not fetched) · (a route's name, what the
    route gets: a canonical URL, an id …) · ('fetch', url): the page fetcher. The routes in force are asked in
    order; the first that claims the URL decides."""
    why = skip_reason(url)
    if why:
        return "skip", why
    spellings = _spellings(url)
    for route in pieces().routes:
        for spelling in spellings:
            got = route.match(*spelling)
            if got:
                return got
    return "fetch", url

# ------------------------------------------------------------------ the route and fetcher registry

ROUTE_NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,23}\Z")      # a route's name is its pages' kind ("x" is one)
RESERVED_KINDS = ("fetch", "skip", "routed")
API_VERSIONS = (1,)


@dataclass(frozen=True)
class Route:
    """One site's own way in. match(url, parts, host, path) returns None (not this route's), ('skip', why),
    ('routed', pointer: never fetched) or (name, arg): this route fetches the page. fetch(run, row, arg) then
    reads it and records the outcome (record(), live_failure(), to_wayback(), write_route_snapshot()); it raises
    EngineError when its helper is missing or broken. python is the interpreter its helper runs on (a path, or a
    callable giving one when it's needed), used by run_helper(). fetch None: a route that only points (match never
    claims a page for it). per_run caps how many of its pages one capped run fetches. reads_api(url, parts, host,
    path), when given, answers True for an api.* URL this route reads itself: the skip list's API-endpoint rule
    then lets it through to match()."""
    name: str
    match: Callable
    fetch: Optional[Callable] = None
    python: object = None
    per_run: Optional[int] = None
    order: int = 100
    api: int = 1
    reads_api: Optional[Callable] = None


@dataclass(frozen=True)
class Fetcher:
    """A page fetcher. live(run, rows) fetches the pages no route claims and records each (handle_pf() maps a
    result shaped like the plain fetcher's); capture(run, url) fetches one Wayback capture in a static mode and
    returns (results, timed_out), results being a list of at most one such result. installed() says whether it
    can run here (None: always)."""
    name: str
    live: Callable
    capture: Callable
    installed: Optional[Callable] = None
    order: int = 100
    api: int = 1


@dataclass(frozen=True)
class SkipRule:
    """A plug-in's rule of the skip list. check(url, parts, host, path) returns a reason (the URL is
    stored as skipped with it and never requested) or None (no opinion). Asked after the credentials and scheme
    checks and before the core's own rules (logged-in pages, LAN, API endpoints, downloads), by order, then name;
    the first reason wins. They get the host by the name it is asked for (ASCII: xn--…), and a URL that writes it another
    way is asked about once more as it is written. A check that raises skips the URL."""
    name: str
    check: Callable
    order: int = 100
    api: int = 1


class Pieces(object):
    """The routes, fetchers and skip rules in force: the ones registered in this module, then each plug-in's, in
    profile order. A name that is taken (by a route, a fetcher or a skip rule) is refused, and so is a malformed
    one; refusals are kept in .refused, as text."""

    def __init__(self):
        self.routes, self.fetchers, self.skips, self.origins, self.refused = [], [], [], {}, []

    def _ok(self, obj, origin, kind):
        name = getattr(obj, "name", None)
        if not isinstance(name, str) or not ROUTE_NAME_RE.match(name) or name in RESERVED_KINDS:
            return "%s: a %s needs a lowercase name of up to 24 characters, not fetch, skip or routed" % (origin, kind)
        if getattr(obj, "api", None) not in API_VERSIONS:
            return "%s: %s %s wants api %r" % (origin, kind, name, getattr(obj, "api", None))
        if name in self.origins:
            return "%s: refused %s %s: the name is taken by %s" % (origin, kind, name, self.origins[name])
        if kind == "route":
            if not callable(obj.match) or (obj.fetch is not None and not callable(obj.fetch)):
                return "%s: route %s needs a callable match (and fetch, when it has one)" % (origin, name)
            if obj.per_run is not None and (isinstance(obj.per_run, bool) or not isinstance(obj.per_run, int)
                                            or obj.per_run < 0):
                return "%s: route %s: per_run must be a count" % (origin, name)
            if obj.reads_api is not None and not callable(obj.reads_api):
                return "%s: route %s: reads_api must be callable" % (origin, name)
        elif kind == "skip rule":
            if not callable(obj.check):
                return "%s: skip rule %s needs a callable check" % (origin, name)
        elif not callable(obj.live) or not callable(obj.capture) or \
                (obj.installed is not None and not callable(obj.installed)):
            return "%s: fetcher %s needs callable live and capture" % (origin, name)
        if isinstance(getattr(obj, "order", None), bool) or not isinstance(getattr(obj, "order", None), int):
            return "%s: %s %s: order must be a whole number" % (origin, kind, name)
        return None

    def add(self, obj, origin):
        kind = ("route" if isinstance(obj, Route) else "fetcher" if isinstance(obj, Fetcher)
                else "skip rule" if isinstance(obj, SkipRule) else None)
        if kind is None:
            self.refused.append("%s: %r is neither a Route, a Fetcher nor a SkipRule" % (origin, type(obj).__name__))
            return False
        bad = self._ok(obj, origin, kind)
        if bad:
            self.refused.append(bad)
            return False
        self.origins[obj.name] = origin
        lst = self.routes if kind == "route" else self.fetchers if kind == "fetcher" else self.skips
        lst.append(obj)
        lst.sort(key=lambda o: (o.order, o.name))
        return True

    def route(self, name):
        return next((r for r in self.routes if r.name == name), None)

    def fetcher(self, name):
        return next((f for f in self.fetchers if f.name == name), None)

    def choose_fetcher(self, name=None):
        """The fetcher `name` names; with none, the first installed one (by order, then name). EngineError when
        the named one isn't there or isn't installed."""
        if name:
            f = self.fetcher(name)
            if f is None:
                raise EngineError("no page fetcher called %s (pages.fetcher)" % name)
            return f
        for f in self.fetchers:
            if f.installed is None or f.installed():
                return f
        raise EngineError("no page fetcher is installed")


# Registered in place (late-bound, so a test that replaces one of these functions replaces what runs): the core's
# own fetcher. Routes, other fetchers and skip rules come from the profile's plug-in folders.
INPLACE = (
    Fetcher("plain", live=lambda run, rows: plain_live(run, rows), capture=lambda run, url: plain_capture(run, url),
            order=1000),
)


def specs_of(mod, origin=""):
    """The routes, fetchers and skip rules a plug-in module declares: PAGE_ROUTE, PAGE_ROUTES, PAGE_FETCHER,
    PAGE_FETCHERS, PAGE_SKIP_RULE, PAGE_SKIP_RULES."""
    out = []
    for one, many in (("PAGE_ROUTE", "PAGE_ROUTES"), ("PAGE_FETCHER", "PAGE_FETCHERS"),
                      ("PAGE_SKIP_RULE", "PAGE_SKIP_RULES")):
        if hasattr(mod, one):
            out.append(getattr(mod, one))
        v = getattr(mod, many, ())
        out.extend(v if isinstance(v, (list, tuple)) else [v])
    return out


def build_pieces(plugin_paths=()):
    """The fetcher registered here, then the routes, fetchers and skip rules of every module in `plugin_paths` (a
    module that fails to load is listed in .refused, and the rest go on; main() then requests nothing)."""
    pc = Pieces()
    for obj in INPLACE:
        if not pc.add(obj, "hayfind.fetch"):
            raise RuntimeError(pc.refused[-1])
    if plugin_paths:
        from hayfind import registry
        try:
            mods = registry.load_plugin_modules(list(plugin_paths), on_error=lambda e: pc.refused.append(str(e)))
        except (TypeError, ValueError) as e:
            mods = []
            pc.refused.append(str(e))
        for mod, origin in mods:
            for obj in specs_of(mod, origin):
                pc.add(obj, origin)
    return pc


def pieces():
    """The routes, fetchers and skip rules in force: those activated() put in place, else the ones registered
    here."""
    if _ACTIVE[1] is None:
        _ACTIVE[1] = build_pieces(())
    return _ACTIVE[1]


def route_python(route):
    """The interpreter a route's helper runs on."""
    py = route.python() if callable(route.python) else route.python
    if not py:
        raise EngineError("route %s names no interpreter" % route.name)
    return str(py)


def run_helper(run, route, script, args, timeout):
    """A route's helper `script` on the route's own interpreter, through RUNNER (so the tests' fakes answer), within
    the run's deadline: (rc, stdout, stderr, cut). rc is None on a timeout; cut says the deadline shortened it.
    EngineError when the interpreter or the script is missing. The interpreter runs with -s: one outside a venv (the
    system's, Homebrew's) would otherwise read the user site-packages of $HOME at start-up, where a .pth file runs
    code with the job's permissions. Not -I: the helper's own folder stays on sys.path, so a module beside it
    imports, and RUNNER's clean environment (PYTHONDONTWRITEBYTECODE and PYTHONNOUSERSITE) still holds. Not -E
    either: that environment holds no other PYTHON* variable, so -E would only drop those two."""
    py = route_python(route)
    _require(py, script)
    t, cut = run.budget(timeout)
    rc, out, err = RUNNER.run([py, "-s", str(script)] + [str(a) for a in args], t)
    return rc, out, err, cut

# ------------------------------------------------------------------ Wayback

def wb_date(first_linked):
    """YYYYMMDD, in the index's zone, of the first session that linked the page (today when unknown)."""
    d = C.parse_ts(first_linked) or _now()
    return d.strftime("%Y%m%d")


def avail_url(url, ts):
    return "https://archive.org/wayback/available?url=%s&timestamp=%s" % (urllib.parse.quote(url, safe=":/"), ts)


def cdx_url(url, ts, after=False):
    """The capture at or before ts (limit=-1: the last one); with after=True the first one from ts on.
    Only 200 captures: a captured error page is no copy of the page."""
    q = urllib.parse.quote(url, safe=":/")
    if after:
        return ("https://web.archive.org/cdx/search/cdx?url=%s&output=json&limit=1&from=%s&filter=statuscode:200"
                % (q, ts))
    return ("https://web.archive.org/cdx/search/cdx?url=%s&output=json&limit=-1&to=%s&filter=statuscode:200"
            % (q, ts))


def id_url(url, ts):
    """The capture's original bytes, without the Wayback toolbar or rewritten links."""
    return "https://web.archive.org/web/%sid_/%s" % (ts, url)


_NOT_JSON = (ValueError, RecursionError, AttributeError, TypeError)     # no JSON, or none of the shape it should have


def _answer(h):
    """What an archive.org answer holds."""
    if len(h.body) > MAX_ANSWER:
        raise ValueError("too long an answer")
    return json.loads(h.body.decode("utf-8", "replace"))


def parse_avail(h):
    """('capture', ts) · ('none', None) · ('error', retry_after)."""
    if h.code != 200 or h.error:
        return "error", retry_after(h)
    try:
        c = (_answer(h).get("archived_snapshots") or {}).get("closest") or {}
        ts = str(c.get("timestamp") or "")
        there = c.get("available") and str(c.get("status", "200")) == "200"
    except _NOT_JSON:
        return "error", None
    return ("capture", ts) if there and re.fullmatch("[0-9]{14}", ts) else ("none", None)


def parse_cdx(h, last=True):
    if h.code != 200 or h.error:
        return "error", retry_after(h)
    if not h.body.strip():
        return "none", None
    try:
        rows = _answer(h)
    except _NOT_JSON:
        return "error", None
    if not isinstance(rows, list):
        return "error", None
    data = [r[1] for r in rows[1:] if isinstance(r, list) and len(r) > 1 and isinstance(r[1], str)
            and re.fullmatch("[0-9]{14}", r[1])]
    if not data:
        return "none", None
    return "capture", data[-1] if last else data[0]

# ------------------------------------------------------------------ naming and files

def _slugify(text, maxlen=60):
    s = re.sub(r"[^a-z0-9]+", "-", urllib.parse.unquote(text or "").lower()).strip("-")
    return s[:maxlen].strip("-") or "page"


def _safe_host(host):
    h = re.sub(r"[^a-z0-9.-]", "_", (host or "").lower())
    h = re.sub(r"\.{2,}", ".", h).strip(".-_")
    return h[:100] or "unknown-host"


def pf_name(url):
    """A snapshot's file name, <host>-<slug>-<hash8>.md, as a fetcher's --out folder gets it; the routes' too."""
    p, host, path = _parts(url)
    segs = [s for s in path.split("/") if s and s not in (".", "..")]
    base = "-".join(segs[-2:]) if segs else "index"
    if p is not None and p.query and len(base) < 20:
        base = "%s-%s" % (base, p.query)
    return "%s-%s-%s.md" % (_safe_host(host), _slugify(base), hashlib.sha256(url.encode("utf-8")).hexdigest()[:8])


_SNAP_NAME = re.compile(r"[A-Za-z0-9._-]+\.md")
_FM = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def front_matter(text):
    """(fields, body) of a snapshot: a fetcher writes `key: <JSON scalar>` lines between --- markers."""
    m = _FM.match(text)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).split("\n"):
        k, sep, v = line.partition(": ")
        if not sep:
            continue
        v = v.strip()
        if v[:1] in ('"', "["):
            try:
                v = json.loads(v)
            except (ValueError, RecursionError):
                pass
        meta[k.strip()] = v
    return meta, text[m.end():]


_THAI = re.compile("[฀-๿]+")
_CJK = re.compile("[぀-ヿ㐀-䶿一-鿿豈-﫿]+")
_WIDE = re.compile("[฀-๿぀-ヿ㐀-䶿一-鿿豈-﫿]+")


def word_count(text):
    """A script-aware word count: Latin words, Thai characters / 4, CJK / 1.5."""
    if not text:
        return 0
    latin = sum(1 for _ in re.finditer(r"\w+", _WIDE.sub(" ", text)))
    return int(round(latin + _letters(_THAI, text) / 4 + _letters(_CJK, text) / 1.5))


def _letters(runs, text):
    """How many letters stand in the runs a pattern finds: counted without a list of them, which a long page fills."""
    return sum(m.end() - m.start() for m in runs.finditer(text))


def _yaml(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return json.dumps(v, ensure_ascii=False)
    return json.dumps(str(v), ensure_ascii=False)


def _mkdir_private(d):
    """`d` and any missing folder between the state folder and it, each 0700 (statefolder.make). Never the state
    folder itself: that is `hayfind setup`'s (with its Time Machine exclusion), so without it this raises
    statefolder.Missing."""
    from hayfind import statefolder as SF
    SF.make(d, C.HOME)


def _append_manifest(line):
    _mkdir_private(C.P.pages)
    fd = os.open(str(C.P.manifest), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))
    finally:
        os.close(fd)

# ------------------------------------------------------------------ the pages table

def _row(db, url_norm):
    r = db.execute("SELECT %s FROM pages WHERE url_norm=?" % ", ".join(COLS), (url_norm,)).fetchone()
    return dict(zip(COLS, r)) if r else None


def links_of(db, url_norm, off=()):
    """(sorted session ids, earliest link time as an ISO time in the index's zone, or None), without the links of
    what is hidden while the sources in `off` are switched off."""
    from hayfind import sources as S
    sessions, first = [], None
    seen, args = S.link_sql(off)
    for sid, ts in db.execute("SELECT l.session_id, MIN(l.first_ts) FROM links l WHERE l.url_norm=? AND %s GROUP BY"
                              " l.session_id ORDER BY l.session_id" % seen, [url_norm] + args):
        sessions.append(sid)
        d = C.parse_ts(ts)
        if d and (first is None or d < first):
            first = d
    return sessions, _iso(first)


def _earlier(a, b):
    """The earlier of two ISO times (either may be None)."""
    da, db_ = C.parse_ts(a), C.parse_ts(b)
    if da is None:
        return _iso(db_)
    if db_ is None:
        return _iso(da)
    return _iso(min(da, db_))


def rebuild_from_manifest(db, stats):
    """Insert a pages row for every URL the manifest knows and the table doesn't (a rebuilt index, a new
    Mac). The newest `ok` line whose snapshot is still on disk wins; without one, the last line does. A
    page whose snapshot is gone is queued again from scratch."""
    try:
        fh = open(str(C.P.manifest), "r", encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return 0
    by_url = collections.OrderedDict()
    with fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                stats["errors"] += 1
                continue
            if isinstance(d, dict) and d.get("url_norm") and d.get("status") in STATUSES:
                by_url.setdefault(C.nfc(d["url_norm"]), []).append(d)
    have = {r[0] for r in db.execute("SELECT url_norm FROM pages")} | removal.pages_to_clean(db)
    added = 0
    for u, lines in by_url.items():
        if u in have:
            continue
        oks = [d for d in lines if d["status"] == "ok" and _snap_ok(d.get("snapshot"))]
        base, last = (oks[-1] if oks else lines[-1]), lines[-1]
        first = None
        for d in lines:
            first = _earlier(first, d.get("first_linked"))
        row = {k: base.get(k) for k in ("status", "reason", "snapshot", "fetched_at", "origin", "wayback_ts",
                                        "http_status")}
        row["attempts"] = int(last.get("attempts") or len(lines))
        row["next_try"] = base.get("next_try") if base is last and row["status"] in ("pending", "blocked", "error") \
            else None
        if row["status"] in ("ok", "thin") and not _snap_ok(row["snapshot"]):
            row = dict.fromkeys(row)                             # the file is gone: fetch it again
            row.update(status="pending", attempts=0)
        db.execute("INSERT INTO pages(url_norm, url, status, reason, snapshot, fetched_at, origin, wayback_ts,"
                   " http_status, attempts, next_try, first_linked) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (u, base.get("url") or u, row["status"], row["reason"], row["snapshot"], row["fetched_at"],
                    row["origin"], row["wayback_ts"], row["http_status"], row["attempts"], row["next_try"], first))
        added += 1
    db.commit()
    return added


def _snap_ok(name):
    return bool(name) and bool(_SNAP_NAME.fullmatch(name)) and os.path.isfile(str(C.P.snap / name))


def _shown(db, off):
    """Whether a pages row may be requested or listed, as a function of its url_norm: not when only conversations
    link to it and those are off (`off`, sources.off_sources). The row stays, so the page comes back with them."""
    if "convo" not in off:
        return lambda u: True
    from hayfind import sources as S
    seen, args = S.link_sql(off)
    kept = {C.nfc(u) for (u,) in db.execute("SELECT DISTINCT l.url_norm FROM links l WHERE " + seen, args)}
    return lambda u: u in kept


def sync_queue(db, stats, off=()):
    """Queue every linked URL the pages table doesn't have yet: `pending`, or `skipped`/`routed` straight
    away. Moves first_linked earlier when an older session links a known page, and re-applies the skip list
    to pages that never came back ok (a rule added later still stops them before any request). A link in a
    document that's hidden because its app is off (`off`) queues nothing."""
    from hayfind import sources as S
    first = {}
    seen, args = S.link_sql(off)
    for u, ts in db.execute("SELECT l.url_norm, l.first_ts FROM links l WHERE " + seen, args):
        if not u:
            continue
        u = C.nfc(u)
        first[u] = _earlier(first.get(u), ts)
    rows = {r[0]: (r[1], r[2]) for r in db.execute("SELECT url_norm, status, first_linked FROM pages")}
    for u in sorted(first):
        fl = first[u]
        if u in rows:
            status, have = rows[u]
            new_first = _earlier(have, fl)
            if new_first != have:
                db.execute("UPDATE pages SET first_linked=? WHERE url_norm=?", (new_first, u))
            if status in ("pending", "blocked", "error"):
                kind, arg = classify(u)
                if kind in ("skip", "routed"):
                    db.execute("UPDATE pages SET status=?, reason=?, next_try=NULL WHERE url_norm=?",
                               ("skipped" if kind == "skip" else "routed", arg, u))
                    stats["skipped" if kind == "skip" else "routed"] += 1
            continue
        kind, arg = classify(u)
        status = {"skip": "skipped", "routed": "routed"}.get(kind, "pending")
        db.execute("INSERT INTO pages(url_norm, url, status, reason, attempts, first_linked) VALUES (?,?,?,?,0,?)",
                   (u, u, status, arg if status != "pending" else None, fl))
        stats["queued" if status == "pending" else status] += 1
    db.commit()

# ------------------------------------------------------------------ one run

@dataclass
class Outcome:
    status: str
    reason: str | None = None
    snapshot: str | None = None
    fetched_at: str | None = None
    origin: str | None = None
    wayback_ts: str | None = None
    http_status: int | None = None
    next_try: str | None = None
    attempted: bool = True                   # a request was made: attempts +1 and a manifest line
    note: str | None = None                  # the detail behind a wayback-queued reason (manifest only)


class Run:
    def __init__(self, db, deadline=None, max_n=None, wayback_cap=WAYBACK_PER_RUN, route_caps=True,
                 ttl0=False, refetch=False):
        self.db = db
        self.stats = collections.Counter()
        self.deadline = deadline
        self.left = max_n                    # URLs this run may still request (None: no cap)
        self.wb_left = wayback_cap           # archive.org requests left (None: no cap)
        self.route_caps = route_caps         # each route's per_run applies (refetch: none does)
        self.route_left = {}                 # route name -> pages it may still fetch this run
        self.page_fetcher = None             # chosen on first use (fetcher())
        self.ttl0 = ttl0                     # refetch: never a fetcher's cache
        self.refetch = refetch
        self.run_id = "pages-%s-%d-%s" % (_now().strftime("%Y%m%dT%H%M%S"), os.getpid(), os.urandom(3).hex())
        self.incoming = C.P.pages / ".incoming" / self.run_id
        self.last_archive = None
        self.wayback_queue = []
        self.engine_errors = 0
        self.checked_online = None

    def deadline_passed(self):
        return C.deadline_passed(self.deadline)

    def budget(self, seconds):
        """(timeout, cut): a tool call's wall-clock budget, shortened so the run still ends about a minute
        after --deadline, when the caller gave one; cut says the deadline shortened it."""
        left = C.deadline_left(self.deadline)
        if left is None:
            return seconds, False
        left += 60
        return (max(30, left), True) if left < seconds else (seconds, False)

    def cut_by_deadline(self, cut):
        """A call killed because the deadline came: the page it was on did nothing wrong."""
        return cut and self.deadline_passed()

    def route_has_left(self, route):
        """Whether `route` may fetch one more page this run."""
        if not self.route_caps or route.per_run is None:
            return True
        return self.route_left.setdefault(route.name, route.per_run) > 0

    def route_take(self, route):
        """One page from `route`'s per-run cap; False when it's spent."""
        if not self.route_has_left(route):
            return False
        if self.route_caps and route.per_run is not None:
            self.route_left[route.name] -= 1
        return True

    def fetcher(self):
        """The page fetcher this run uses (the profile's pages.fetcher, else the first one installed)."""
        if self.page_fetcher is None:
            self.page_fetcher = pieces().choose_fetcher(settings().fetcher)
        return self.page_fetcher

    def take(self):
        """One URL from the --max budget; False when it's spent."""
        if self.left is None:
            return True
        if self.left <= 0:
            return False
        self.left -= 1
        return True

    def online(self):
        """One probe before the first request: offline, every page would look dead."""
        if self.checked_online is None:
            self.checked_online = curl_get(PROBE_URL, timeout=15).code != 0
            if not self.checked_online:
                C.log_event("pages-offline", run=self.run_id)
        return self.checked_online

    def engine_error(self, what):
        self.engine_errors += 1
        self.stats["errors"] += 1
        C.log_event("pages-engine-error", run=self.run_id, error=C.log_words(_one_line(what, 1000)))
        print("pages: %s" % term_text(_one_line(what, 300)), file=sys.stderr)    # it can name a page's URL


def record(run, row, out):
    """Write one outcome to the row and, for an attempt, a manifest line. A page that is already `ok`
    stays ok when a refetch fails: the newest ok wins."""
    db, u = run.db, row["url_norm"]
    now = _iso(_now())
    sessions, first = links_of(db, u)
    first_linked = _earlier(row.get("first_linked"), first)
    inc = 1 if out.attempted else 0
    if row["status"] == "ok" and out.status != "ok":
        db.execute("UPDATE pages SET attempts=attempts+?, first_linked=? WHERE url_norm=?", (inc, first_linked, u))
    else:
        fetched_at = out.fetched_at or (now if out.attempted else row.get("fetched_at"))
        db.execute("UPDATE pages SET status=?, reason=?, snapshot=?, fetched_at=?, origin=?, wayback_ts=?,"
                   " http_status=?, attempts=attempts+?, next_try=?, first_linked=? WHERE url_norm=?",
                   (out.status, _one_line(out.reason) or None, out.snapshot, fetched_at, out.origin, out.wayback_ts,
                    out.http_status, inc, out.next_try, first_linked, u))
    db.commit()
    if out.attempted:
        after = _row(db, u)
        line = {"url_norm": u, "url": row["url"], "status": out.status, "snapshot": out.snapshot,
                "fetched_at": out.fetched_at or now, "origin": out.origin, "wayback_ts": out.wayback_ts,
                "http_status": out.http_status, "reason": _one_line(out.reason) or None, "sessions": sessions,
                "first_linked": first_linked, "attempts": after["attempts"] if after else None,
                "next_try": out.next_try}
        if out.note:
            line["note"] = _one_line(out.note)
        _append_manifest(line)
    s = run.stats
    if out.status == "ok":
        s["wayback_ok" if out.origin == "wayback" else "fetched_ok"] += 1
    elif out.status in ("thin", "blocked", "dead", "routed", "skipped"):
        s[out.status] += 1
    elif out.status == "error":
        s["errors"] += 1
    elif out.status == "pending" and out.reason == "wayback-retry":
        s["wayback_retry"] += 1


def _after(seconds):
    return _iso(_now() + timedelta(seconds=seconds))


def live_failure(run, row, status, reason, http_status=None, wayback=True):
    """BLOCKED, 5xx, timeouts and the like: retried after 1 h, 1 day and 7 days; then Wayback (or, for a
    route whose site Wayback can't stand in for, a final error)."""
    n = (row.get("attempts") or 0) + 1
    if n <= len(LIVE_BACKOFF):
        record(run, row, Outcome(status, reason, http_status=http_status, next_try=_after(LIVE_BACKOFF[n - 1])))
    elif wayback:
        to_wayback(run, row, "retries exhausted: %s" % reason, http_status)
    else:
        record(run, row, Outcome("error", "retries exhausted: %s" % reason, http_status=http_status))


def to_wayback(run, row, why, http_status=None, attempted=True):
    """A dead link (404, 410, DNS) or one whose retries ran out: queued for the Wayback step of this run."""
    record(run, row, Outcome("pending", "wayback-queued", http_status=http_status, next_try=_iso(_now()),
                             attempted=attempted, note=why))
    run.wayback_queue.append(row["url_norm"])


def place_snapshot(run, src):
    """Move a finished snapshot from this run's incoming folder into pages/snap/, never over a file: a
    taken name gets the time appended. Returns the name under pages/snap/."""
    src = Path(src)
    real_src, real_in = os.path.realpath(str(src)), os.path.realpath(str(run.incoming))
    if not real_src.startswith(real_in + os.sep) or not src.name.endswith(".md") or not os.path.isfile(real_src):
        raise ValueError("snapshot %s is not a file in this run's folder" % src)
    _mkdir_private(C.P.pages)
    _mkdir_private(C.P.snap)
    name = src.name if _SNAP_NAME.fullmatch(src.name) else re.sub(r"[^A-Za-z0-9._-]", "_", src.name)
    stem, n = name[:-3], 0
    stamp = _now().strftime("%Y%m%dT%H%M%S")
    while os.path.lexists(str(C.P.snap / name)):
        n += 1
        name = "%s-%s%s.md" % (stem, stamp, "-%d" % n if n > 1 else "")
    os.rename(real_src, str(C.P.snap / name))
    os.chmod(str(C.P.snap / name), 0o600)
    return name


def _snapshot_meta(name):
    """(fetched_at as an ISO time in the index's zone, title) from a placed snapshot's front matter."""
    try:
        with open(str(C.P.snap / name), "r", encoding="utf-8", errors="replace") as fh:
            meta, _ = front_matter(fh.read(16384))
    except OSError:
        meta = {}
    return _iso(C.parse_ts(meta.get("fetched_at"))) or _iso(_now()), meta.get("title")


def write_route_snapshot(run, url, title, body, fetch, extractor):
    """A route's result as a snapshot shaped like a fetcher's (YAML front matter, then markdown)."""
    words = word_count(body)
    fm = [("title", _one_line(title, 300) or url), ("url", url), ("final_url", url),
          ("fetched_at", _now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")), ("fetch", fetch),
          ("extractor", extractor), ("words", words), ("notes", ["thin"] if words < THIN_WORDS else [])]
    text = "---\n" + "".join("%s: %s\n" % (k, _yaml(v)) for k, v in fm) + "---\n\n" + body.strip() + "\n"
    _private_folder(run)
    tmp = run.incoming / pf_name(url)
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    name = place_snapshot(run, tmp)
    return name, _snapshot_meta(name)[0], words

# ------------------------------------------------------------------ a helper's files, and a fetcher's results

def _require(*paths):
    """EngineError for the first of `paths` that isn't a file: a route's or fetcher's helper (a plug-in names its
    helpers in DEPLOY_FILES, and a deploy puts the copies in place)."""
    for p in paths:
        if not os.path.isfile(str(p)):
            raise EngineError("%s is missing (the plug-in that runs it names it in DEPLOY_FILES; a deploy puts the "
                              "copy in place)" % p)


def _http_code(res):
    code = res.get("http_status")
    m = re.search(r"\bhttp (\d{3})\b", res.get("message") or "")
    if m:
        code = int(m.group(1))
    return code if isinstance(code, int) else None


def _is_thin(res):
    notes = [str(n) for n in (res.get("notes") or [])]
    words = res.get("words")
    return ((isinstance(words, int) and words < THIN_WORDS) or "thin" in notes
            or any(n.startswith("js-shell") for n in notes))


def handle_pf(run, row, res, mode, browser_retry=False, label=None):
    """Map one fetcher result onto the row. Returns True when the page should get its browser retry (mode
    "auto" only; "plain" has no browser, so its thin pages stay thin). `label` names the fetcher in the reasons
    stored for a page it found behind a login or refused as local (default: "<mode> fetcher"), so a page is
    recorded with the name of the fetcher that read it."""
    label = label or "%s fetcher" % mode
    st = res.get("status")
    msg = res.get("message") or res.get("blocked_reason") or ""
    if st == "OK":
        try:
            name = place_snapshot(run, res.get("path") or "")
        except (ValueError, OSError) as e:
            run.engine_error("%s result for %s: %s" % (label, row["url"], e))
            return False
        fetched_at, _ = _snapshot_meta(name)
        code = res.get("http_status") if isinstance(res.get("http_status"), int) else None
        if _is_thin(res):
            if browser_retry:
                record(run, row, Outcome("thin", "thin after the browser retry", name, fetched_at, "live",
                                         http_status=code))
                return False
            if mode != "auto":
                record(run, row, Outcome("thin", "thin (%s has no browser mode)" % mode, name, fetched_at, "live",
                                         http_status=code))
                return False
            record(run, row, Outcome("thin", "thin; retrying with --mode browser", name, fetched_at, "live",
                                     http_status=code))
            return True
        record(run, row, Outcome("ok", None, name, fetched_at, "live", http_status=code))
        return False
    if browser_retry:                            # the thin result stands
        record(run, row, Outcome("thin", "browser retry: %s %s" % (st, msg), row.get("snapshot"),
                                 row.get("fetched_at"), row.get("origin"), http_status=row.get("http_status")))
        return False
    if st == "ROUTED":
        pointer = res.get("pointer") or ""
        m = re.search(r"\(redirected to (\S+)\)\s*$", pointer)
        if m:
            target = C.normalize_url(m.group(1))
            kind, arg = classify(target) if target else ("skip", "redirected to a URL it can't read")
            if kind not in RESERVED_KINDS:
                run_route(run, row, kind, arg)
                return False
        record(run, row, Outcome("routed", pointer))
        return False
    if st == "BLOCKED":
        reason = res.get("blocked_reason") or "blocked"
        if any(b in reason for b in LOGIN_BLOCKS):
            record(run, row, Outcome("skipped", "logged-in page (%s: %s)" % (label, _one_line(reason, 120))))
            return False
        live_failure(run, row, "blocked", reason)
        return False
    code = _http_code(res)
    if st == "ERROR":
        if "private/local address" in msg:
            record(run, row, Outcome("skipped", "local or LAN (%s refused it)" % label))
        elif code in (404, 410) or msg.startswith("DNSError"):
            to_wayback(run, row, msg or "http %s" % code, code)
        else:
            live_failure(run, row, "error", msg or "error", code)
        return False
    # NO_TEXT and anything new: retrying the same bytes won't help
    record(run, row, Outcome("error", "%s: %s" % (st or "no status", msg), http_status=code))
    return False


# ------------------------------------------------------------------ the plain fetcher (the core's own)

def _request(url, p, host, port):
    """`url` (one of _asked) with nothing but the host and `port` spelled out: what is resolved, pinned and asked for is
    one and the same name, whatever curl makes of other spellings."""
    rest = url[url.index("//") + 2 + len(p.netloc):]
    return "%s://%s%s%s" % (p.scheme.lower(), "[%s]" % host if ":" in host else host,
                            "" if p.port is None else ":%d" % port, rest)


def _resolve(host, port):
    """The addresses `host` resolves to, as strings, in the resolver's order. OSError when it doesn't resolve."""
    out = []
    for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        a = info[4][0]
        if a not in out:
            out.append(a)
    return out


def _as_text(run, body, content_type):
    """The title and text of a page's bytes, as a child.Text, made in a reader's own process (readers/fetched.py): the
    site wrote them, and this process never parses them. None when nothing can be said of the page now: it waits, as it
    is, for the next run. Raises runner.NotRead for a page that can't be read, and EngineError when no page can be."""
    path = None
    try:
        _private_folder(run)
        fd, path = tempfile.mkstemp(suffix=".page", dir=str(run.incoming))
        with os.fdopen(fd, "wb") as fh:
            fh.write(body)
        return RUN.text("fetched", path, content_type)
    except RUN.NotRead:
        raise
    except RUN.NotLooked as e:
        if RUN.PYTHON in RUN.troubles() and not isinstance(e, RUN.Stopped):
            raise EngineError("no page can be read now: %s" % e) from None
        C.log_event("page-waits", run=run.run_id, error=C.log_words(_one_line(e, 1000)))
        return None
    except OSError as e:                         # the disk, not the page
        raise EngineError("a page can't be written: %s" % e) from None
    finally:
        if path is not None:
            with contextlib.suppress(OSError):
                os.unlink(path)


def _private_folder(run):
    for d in (C.P.pages, C.P.pages / ".incoming", run.incoming):
        _mkdir_private(d)


def _plain_snapshot(run, url, final_url, title, body):
    """The page as a snapshot shaped like the other fetchers' (front matter, then markdown), in this run's folder,
    named for the URL that was linked. Returns its path and word count."""
    words = word_count(body)
    fm = [("title", _one_line(title, 300) or url), ("url", url), ("final_url", final_url),
          ("fetched_at", _now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")), ("fetch", "plain"),
          ("extractor", "html.parser"), ("words", words), ("notes", ["thin"] if words < THIN_WORDS else [])]
    text = "---\n" + "".join("%s: %s\n" % (k, _yaml(v)) for k, v in fm) + "---\n\n" + body.strip() + "\n"
    _private_folder(run)
    path = run.incoming / pf_name(url)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path, words


def _target(cur, location):
    """The URL a redirect goes to, None for one that can't be read."""
    if len(location) > MAX_LOCATION:
        return None
    try:
        return C.normalize_url(urllib.parse.urljoin(cur, location))
    except ValueError:
        return None


def plain_get(run, url):
    """One page the core's own way, as a result shaped like the in-place fetcher's (status OK, ERROR, BLOCKED,
    NO_TEXT or ROUTED), or None when the page did nothing wrong and waits: the run's deadline cut the call, or the page
    couldn't be read now (_as_text).

    curl (through RUNNER) with no automatic redirects: each redirect is followed here, at most PLAIN_REDIRECTS,
    and its target goes through the skip list and the routes first. Every address the host resolves to must be
    outside the LAN ranges, and curl is pinned to the first (--resolve), so a name can't turn local between the
    check and the request. Text and HTML only, at most PLAIN_MAX_BYTES."""
    cur = url
    for _hop in range(PLAIN_REDIRECTS + 1):
        p, host, _ = _parts(cur)
        if p is None or not host or p.scheme.lower() not in ("http", "https"):
            return {"status": "ERROR", "message": "not an http(s) URL"}
        try:
            port = p.port or (443 if p.scheme.lower() == "https" else 80)
        except ValueError:
            return {"status": "ERROR", "message": "not a valid port"}
        try:
            asked, p, host, _ = _asked(cur)
            asked = _request(asked, p, host, port)
            addrs = [host] if lan_host(host) else _resolve(host, port)
        except (OSError, ValueError) as e:       # ValueError: what can't be a name
            return {"status": "ERROR", "message": "DNSError: %s" % _one_line(e, 160)}
        if not addrs:
            return {"status": "ERROR", "message": "DNSError: no address"}
        local = [a for a in addrs if lan_host(a)]
        if local:
            return {"status": "ERROR", "message": "refusing a private/local address (%s)" % local[0]}
        pin = "%s:%d:%s" % tuple("[%s]" % x if ":" in str(x) else x for x in (host, port, addrs[0]))
        timeout, cut = run.budget(PF_TIMEOUT)
        argv = [_curl(), "-q", "-g", "-sS", "-i", "--max-time", str(int(timeout)), "--connect-timeout", "15",
                "--proto", "=http,https", "--max-filesize", str(PLAIN_MAX_BYTES), "--resolve", pin,
                "-A", settings().user_agent, "-H", "Accept: " + PLAIN_ACCEPT, "-w", _CODE_MARK + "%{http_code}", asked]
        rc, out, err = RUNNER.run(argv, timeout + 15)
        if rc is None or rc == 28:
            if run.cut_by_deadline(cut):
                return None
            return {"status": "ERROR", "message": "timed out"}
        if rc == 127:                            # curl itself couldn't start: a tool, not the page
            raise EngineError("curl can't run (%s): %s" % (argv[0], _one_line((err or b"").decode("utf-8", "replace"))))
        if rc == 63:
            return {"status": "NO_TEXT", "message": "larger than %d bytes" % PLAIN_MAX_BYTES}
        h = parse_curl(rc, out or b"", err or b"")
        if rc != 0 or h.code == 0:
            return {"status": "ERROR", "message": _one_line((err or b"").decode("utf-8", "replace"), 200)
                    or h.error or "curl exit %s" % rc}
        if 300 <= h.code < 400 and h.headers.get("location"):
            target = _target(cur, h.headers["location"])
            if not target:
                return {"status": "ROUTED", "pointer": "redirected to a URL it can't read"}
            kind, arg = classify(target)
            if kind == "skip":                   # never the target itself: it may carry what made it skipped
                return {"status": "ROUTED", "pointer": "redirected to a page that is never fetched (%s)" % arg}
            if kind == "routed":
                return {"status": "ROUTED", "pointer": arg}
            if kind != "fetch":
                return {"status": "ROUTED", "pointer": "a route's page (redirected to %s)" % target}
            cur = target
            continue
        if h.code in (401, 407, 403, 429):
            return {"status": "BLOCKED", "blocked_reason": "http-%d" % h.code, "http_status": h.code}
        if h.code != 200:
            return {"status": "ERROR", "message": "http %d" % h.code, "http_status": h.code}
        ctype = (h.headers.get("content-type") or "").split(";")[0].strip().lower()
        if ctype and ctype not in PLAIN_TYPES:
            return {"status": "NO_TEXT", "message": "not a text page (%s)" % _one_line(ctype, 80), "http_status": 200}
        try:
            t = _as_text(run, h.body[:PLAIN_MAX_BYTES], h.headers.get("content-type") or "")
        except RUN.NotRead:
            return {"status": "NO_TEXT", "message": "the page can't be read", "http_status": 200}
        if t is None:
            return None
        if t.late:
            return {"status": "ERROR", "message": "timed out"}
        if not t.text.strip():
            return {"status": "NO_TEXT", "message": "no text on the page", "http_status": 200}
        try:
            path, words = _plain_snapshot(run, url, cur, t.title, t.text)
        except OSError as e:                     # the disk, not the page
            raise EngineError("a page can't be written: %s" % e) from None
        return {"status": "OK", "path": str(path), "title": t.title, "words": words,
                "notes": ["thin"] if words < THIN_WORDS else [], "http_status": 200}
    return {"status": "ERROR", "message": "more than %d redirects" % PLAIN_REDIRECTS}


def plain_live(run, rows):
    """The pages no route claims, one at a time, each result mapped by handle_pf (no browser retry)."""
    for row in rows:
        if run.deadline_passed():
            return
        try:
            res = plain_get(run, row["url"])
        except EngineError as e:
            run.engine_error(str(e))
            return
        except sqlite3.Error:
            raise
        except Exception as e:                   # noqa: BLE001: whatever one page does, the next ones are read
            C.log_event("page-failed", run=run.run_id, error=C.log_words(e))
            live_failure(run, row, "error", "the page can't be read (%s)" % type(e).__name__)
            continue
        if res is not None:                      # None: this page waits; past the deadline so do the rest
            handle_pf(run, row, res, "plain")


def plain_capture(run, url):
    """One Wayback capture (its id_ URL): ([result], False), or ([], False) when the page waits (plain_get)."""
    res = plain_get(run, url)
    return ([res] if res is not None else []), False

# ------------------------------------------------------------------ routes

def run_route(run, row, kind, arg):
    """One page through the route called `kind`, within the route's per-run cap (a page over it stays as it is
    for the next run). A route that fails as a tool (EngineError, or its own bug) fails the run, never the page."""
    route = pieces().route(kind)
    if route is None or route.fetch is None:
        record(run, row, Outcome("routed", "no route fetches %s pages" % kind, attempted=False))
        return
    if not run.route_take(route):
        return                                   # stays as it is for the next run
    try:
        route.fetch(run, row, arg)
    except EngineError as e:
        run.engine_error(str(e))
    except Exception as e:                       # noqa: BLE001: a plug-in route's own bug
        run.engine_error("route %s: %s" % (route.name, C.error_text(e)))


# ------------------------------------------------------------------ the Wayback step

def _archive_get(run, url):
    """One archive.org request: at least WAYBACK_SPACING_S after the last one ended, within the run's cap.
    None when the cap is spent."""
    if run.wb_left is not None:
        if run.wb_left <= 0:
            return None
        run.wb_left -= 1
    if run.last_archive is not None:
        wait = run.last_archive + WAYBACK_SPACING_S - _mono()
        if wait > 0:
            _sleep(wait)
    try:
        return curl_get(url, most=MAX_ANSWER)
    finally:
        run.last_archive = _mono()


def wayback_refusal(url):
    """Why `url` is never sent to Wayback, else None: a query or fragment value that looks like an id or token
    (16+ characters mixing letters and digits). archive.org would receive it whole, whatever its capture."""
    try:
        p = urllib.parse.urlsplit(url)
    except ValueError:
        return "not a valid URL"
    for part in (p.query, p.fragment):
        for piece in re.split(r"[&;]", part or ""):
            value = piece.partition("=")[2] if "=" in piece else piece
            if _OPAQUE.fullmatch(urllib.parse.unquote_plus(value) or ""):
                return "not sent to Wayback: an id-like value in its query"
    return None


def wayback_gap(row, ra=None):
    """The next wait in the 1 h · 1 day · 7 days · 30 days ladder, read off the previous wait (next_try −
    the last attempt), so a Retry-After that stretched one wait moves the ladder on too."""
    prev = None
    if row.get("reason") == "wayback-retry" and row.get("next_try") and row.get("fetched_at"):
        a, b = C.parse_ts(row["next_try"]), C.parse_ts(row["fetched_at"])
        if a and b:
            prev = (a - b).total_seconds()
    step = WAYBACK_BACKOFF[0] if prev is None else next((s for s in WAYBACK_BACKOFF if s > prev + 60),
                                                         WAYBACK_BACKOFF[-1])
    return max(step, ra or 0)


def wayback_lookup(run, row):
    """The Outcome of asking Wayback for this page (see the module docstring)."""
    target, ts = _asked(row["url"])[0], wb_date(row.get("first_linked"))
    made = [False]

    def get(u):
        h = _archive_get(run, u)
        if h is not None:
            made[0] = True
        return h

    def queued():
        return Outcome("pending", "wayback-queued", http_status=row.get("http_status"), next_try=_iso(_now()),
                       attempted=made[0], note="not asked this run (the archive.org cap or the deadline)")

    def retry(ra, why):
        return Outcome("pending", "wayback-retry", http_status=row.get("http_status"),
                       next_try=_after(wayback_gap(row, ra)), note=why)

    h = get(avail_url(target, ts))
    if h is None:
        return queued()
    a, a_val = parse_avail(h)
    if a == "capture":
        return fetch_capture(run, row, a_val, queued, retry)
    a_ra = a_val                                     # an error's Retry-After (None for a clean "none")
    c1 = get(cdx_url(target, ts))
    if c1 is None:
        return queued()
    k1, v1 = parse_cdx(c1, last=True)
    if k1 == "capture":
        return fetch_capture(run, row, v1, queued, retry)
    if k1 == "error":
        return retry(max(a_ra or 0, v1 or 0) or None,
                     "availability %s, cdx %s" % (_code(h), _code(c1)))
    c2 = get(cdx_url(target, ts, after=True))
    if c2 is None:
        return queued()
    k2, v2 = parse_cdx(c2, last=False)
    if k2 == "capture":
        return fetch_capture(run, row, v2, queued, retry)
    if a == "none" and k2 == "none":
        return Outcome("dead", "no Wayback capture", http_status=row.get("http_status"))
    return retry(max(a_ra or 0, v2 or 0) or None, "availability %s, cdx %s/%s" % (_code(h), _code(c1), _code(c2)))


def _code(h):
    return h.error or "http %d" % h.code


def fetch_capture(run, row, ts, queued, retry):
    """The capture's id_ URL through the run's page fetcher in its static mode, counted as an archive.org
    request."""
    if run.wb_left is not None:
        if run.wb_left <= 0:
            return queued()
        run.wb_left -= 1
    if run.last_archive is not None:
        wait = run.last_archive + WAYBACK_SPACING_S - _mono()
        if wait > 0:
            _sleep(wait)
    try:
        results, timed_out = run.fetcher().capture(run, id_url(_asked(row["url"])[0], ts))
    finally:
        run.last_archive = _mono()
    if not results:
        return retry(None, "the capture fetch timed out") if timed_out else queued()
    res = results[0]
    st, msg = res.get("status"), res.get("message") or res.get("blocked_reason") or ""
    if st == "OK":
        name = place_snapshot(run, res.get("path") or "")
        fetched_at, _ = _snapshot_meta(name)
        if _is_thin(res):
            return Outcome("thin", "Wayback capture %s is thin" % ts, name, fetched_at, "wayback", ts)
        return Outcome("ok", None, name, fetched_at, "wayback", ts, http_status=row.get("http_status"))
    if st == "NO_TEXT":
        return Outcome("error", "Wayback capture %s: %s" % (ts, msg), http_status=row.get("http_status"))
    return retry(None, "Wayback capture %s: %s %s" % (ts, st, msg))


def wayback_step(run, extra_rows=()):
    order, seen = [], set()
    for u in list(run.wayback_queue) + [r["url_norm"] for r in extra_rows]:
        if u not in seen:
            seen.add(u)
            order.append(u)
    for u in order:
        if run.deadline_passed():
            return
        if run.wb_left is not None and run.wb_left <= 0:
            return
        row = _row(run.db, u)
        if row is None or row["status"] != "pending" or row["reason"] not in WAYBACK_REASONS:
            continue
        if skip_reason(row["url"]):
            record(run, row, Outcome("skipped", skip_reason(row["url"]), attempted=False))
            continue
        why = wayback_refusal(row["url"])
        if why:
            record(run, row, Outcome("skipped", why, http_status=row.get("http_status"), attempted=False))
            continue
        try:
            out = wayback_lookup(run, row)
        except EngineError as e:
            run.engine_error(str(e))
            return
        except (ValueError, OSError) as e:
            run.engine_error("wayback %s: %s" % (row["url"], e))
            continue
        except sqlite3.Error:
            raise
        except Exception as e:                   # noqa: BLE001: whatever one page does, the next ones are asked for
            C.log_event("page-failed", run=run.run_id, error=C.log_words(e))
            out = Outcome("pending", "wayback-retry", http_status=row.get("http_status"),
                          next_try=_after(wayback_gap(row)), note="failed: %s" % type(e).__name__)
        record(run, row, out)

# ------------------------------------------------------------------ fetch

def _select(db, new, retry):
    now = _iso(_now())
    out, seen = [], set()

    def add(rows):
        for r in rows:
            d = dict(zip(COLS, r))
            if d["url_norm"] not in seen:
                seen.add(d["url_norm"])
                out.append(d)
    cols = ", ".join(COLS)
    if new:
        add(db.execute("SELECT %s FROM pages WHERE status='pending' AND attempts=0"
                       " ORDER BY first_linked IS NULL, first_linked DESC, url_norm" % cols))
        add(db.execute("SELECT %s FROM pages WHERE status='pending' AND reason='wayback-queued'"
                       " ORDER BY next_try, url_norm" % cols))
    if retry:
        add(db.execute("SELECT %s FROM pages WHERE next_try IS NOT NULL AND next_try <= ?"
                       " AND status IN ('pending','blocked','error') ORDER BY next_try, url_norm" % cols, (now,)))
    return out


def fetch(run, new=True, retry=False, rows=None, off=()):
    """Request every selected page once (rows=None: select by new/retry), but none that only the documents of an app
    that's off link to (`off`), however it was selected."""
    RUN.begin()
    rows = _select(run.db, new, retry) if rows is None else rows
    shown = _shown(run.db, off)
    rows = [r for r in rows if shown(r["url_norm"])]
    live, wayback = [], []
    for row in rows:
        if run.deadline_passed():
            break
        kind, arg = classify(row["url"])
        if kind in ("skip", "routed"):
            record(run, row, Outcome("skipped" if kind == "skip" else "routed", arg, attempted=False))
            continue
        if (row["status"] == "pending" and row["reason"] in WAYBACK_REASONS and not run.refetch):
            if run.left is not None and run.left <= 0:
                continue
            run.take()
            wayback.append(row)
            continue
        route = pieces().route(kind) if kind != "fetch" else None
        if route is not None and not run.route_has_left(route):
            continue                             # stays pending for the next run
        if not run.online():
            print("pages: offline, nothing fetched", file=sys.stderr)
            return
        if not run.take():
            break
        if kind == "fetch":
            live.append(row)
            continue
        run_route(run, row, kind, arg)
    if live:
        try:
            fetcher = run.fetcher()
        except EngineError as e:
            run.engine_error(str(e))
        else:
            fetcher.live(run, live)
    if (run.wayback_queue or wayback) and run.online():
        wayback_step(run, wayback)


def _sweep_incoming():
    d = C.P.pages / ".incoming"
    try:
        names = os.listdir(str(d))
    except OSError:
        return
    for n in names:
        shutil.rmtree(str(d / n), ignore_errors=True)


def _lock():
    _mkdir_private(C.P.run)
    fd = os.open(str(C.P.run / "pages.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    try:
        removal.sign(fd)
        C.heed_way(True)                                 # from here on it ends when a command waits for the lock
    except BaseException:
        C.heed_way(False)
        os.close(fd)
        raise
    return fd


def _start_run(db, run):
    db.execute("INSERT INTO runs(run_id, kind, started) VALUES (?, 'pages', ?)", (run.run_id, _iso(_now())))
    db.commit()


def _end_run(db, run, ok):
    stats = {k: int(run.stats.get(k, 0)) for k in C.STAT_KEYS["pages"]}
    db.execute("UPDATE runs SET ended=?, ok=?, stats=? WHERE run_id=?",
               (_iso(_now()), 1 if ok else 0, json.dumps(stats, sort_keys=True), run.run_id))
    db.commit()
    return stats


def _summary(stats):
    return "pages: " + " · ".join("%s %d" % (k.replace("_", " "), stats[k]) for k in C.STAT_KEYS["pages"])

# ------------------------------------------------------------------ the CLI

def _parser():
    ap = argparse.ArgumentParser(prog="hayfind pages",
                                 description="Linked pages: queue, fetch, Wayback, snapshots.")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("sync", help="rebuild the pages table from the manifest, then queue new links")
    f = sub.add_parser("fetch", help="fetch queued pages (default --new)")
    f.add_argument("--new", action="store_true", help="pages never tried, and dead links waiting for Wayback")
    f.add_argument("--retry", action="store_true", help="pages whose retry time has come, Wayback included")
    f.add_argument("--all", action="store_true", help="--new and --retry with no count caps (the first build)")
    f.add_argument("--max", type=int, metavar="N", help="at most N URLs (default %d; none with --all)" % MAX_PER_RUN)
    f.add_argument("--deadline", metavar="HH:MM", help="stop between pages once this time (the index's zone) has passed")
    ls = sub.add_parser("list", help="the pages table")
    ls.add_argument("--status", choices=STATUSES)
    ls.add_argument("--json", action="store_true")
    ls.add_argument("--limit", type=int)
    r = sub.add_parser("refetch", help="fetch one URL again; a new snapshot goes beside the old one")
    r.add_argument("url")
    return ap


def main(argv=None, profile=None):
    """The CLI. `profile`: a config.Profile to use instead of loading one. Whether anything is requested at all is
    the profile's pages.fetch (default false)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = _parser()
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if not e.code else 2
    if not a.cmd:
        ap.print_usage(sys.stderr)
        return 2
    if not C.HOME.is_dir():
        from hayfind import statefolder as SF
        print(term_text("pages: %s" % SF.missing_text(C.HOME)), file=sys.stderr)
        return 3
    if a.cmd == "list":
        return _cmd_list(a, profile)
    deadline = None
    if a.cmd == "fetch":
        if a.max is not None and a.max < 0:
            print("pages: --max must be 0 or more", file=sys.stderr)
            return 2
        try:
            deadline = C.parse_deadline(a.deadline)
        except ValueError as e:
            print(term_text("pages: %s" % e), file=sys.stderr)
            return 2
    target = None
    if a.cmd == "refetch":
        target = C.normalize_url(a.url)
        if not target:
            print(term_text("pages: not an http(s) URL: %s" % a.url), file=sys.stderr)
            return 2
    try:
        st = load_settings(profile)
    except SettingsError as e:
        if a.cmd != "sync":
            print(term_text("pages: %s" % e), file=sys.stderr)
            return 1
        print(term_text("pages: %s; sync requests nothing, so it goes on without the profile's plug-ins" % e),
              file=sys.stderr)
        st = Settings()
    if a.cmd in ("fetch", "refetch") and not st.fetch:
        print("pages: fetching is off (the profile's pages.fetch is false: fetching sends each linked URL off this "
              "Mac), so nothing was requested", file=sys.stderr)
        return 5 if a.cmd == "refetch" else 0
    with activated(st) as pc:
        for why in pc.refused:
            print(term_text("pages: plug-in refused: %s" % _one_line(why, 300)), file=sys.stderr)
            C.log_event("pages-plugin-refused", error=C.log_words(_one_line(why, 1000)))
        if pc.refused and a.cmd in ("fetch", "refetch"):
            # Fail closed: a module that didn't load, or a route that was refused, could be one that skips pages.
            print("pages: nothing was requested: a plug-in folder has a problem (above); fix it or take the folder "
                  "out of plugin_paths", file=sys.stderr)
            return 1
        if a.cmd == "refetch":
            kind, arg = classify(target)
            if kind in ("skip", "routed"):
                print(term_text("pages: %s is %s (%s); never fetched"
                                % (target, "skipped" if kind == "skip" else "routed", arg)), file=sys.stderr)
                return 5
        fd = _lock()
        if fd is None:
            print("pages: already running")
            return 0
        try:
            # The switches count as they are now that the lock is held: must_stop, which ends a run when the profile
            # moves, compares with the profile as it is from here on, so an older reading would never be noticed.
            if a.cmd != "sync" and C.profile_changed():
                print("pages: the profile changed meanwhile, so nothing was requested",
                      file=sys.stderr)
                return 5 if a.cmd == "refetch" else 0
            try:
                off = _off(profile)
            except SettingsError as e:
                if a.cmd != "sync":
                    print(term_text("pages: %s" % e), file=sys.stderr)
                    return 1
                off = frozenset()                        # sync requests nothing, and a fetch asks again
            try:
                db = C.open_index()
            except (FileNotFoundError, OSError) as e:
                print(term_text("pages: %s" % e), file=sys.stderr)
                return 3
            except schema.SchemaError as e:              # an index this code can't write: one line, refused
                print(term_text("pages: refused: %s" % " ".join(str(e).split())), file=sys.stderr)
                return 5
            try:
                return _cmd(a, db, deadline, target, off)
            finally:
                db.close()
        finally:
            C.heed_way(False)
            os.close(fd)


def _forgotten(db, url_norm):
    """True when the owner forgot the page at `url_norm` (`forget`): its document id or its URL is in the
    forgotten table (an index without one has forgotten nothing)."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='forgotten'").fetchone():
        return False
    row = _row(db, url_norm)
    urls = {url_norm} | ({row["url"]} if row and row.get("url") else set())
    ph = ",".join("?" * len(urls))
    return db.execute("SELECT 1 FROM forgotten WHERE doc_id=? OR path IN (%s) LIMIT 1" % ph,
                      ["page:" + url_norm] + sorted(urls)).fetchone() is not None


def _off(profile=None):
    """sources.off_sources for this run; SettingsError when the profile can't be read."""
    from hayfind import config, sources as S
    try:
        return S.off_sources(profile)
    except config.ProfileError as e:
        raise SettingsError("the profile can't be read: %s" % e)


def _cmd(a, db, deadline, target, off=None):
    off = _off() if off is None else off
    if a.cmd == "refetch" and _forgotten(db, target):
        print(term_text("pages: %s was forgotten (forget), so it is never fetched again" % target), file=sys.stderr)
        return 5
    if a.cmd == "refetch" and (not _shown(db, off)(target)
                               or _row(db, target) is None and not links_of(db, target)[0]):
        # Only a page a session linked qualifies. Fetching any URL handed to the CLI would let text that
        # came back in a search hit (a fetched page anyone can write) send private words to a host of its
        # choosing through a pre-approved command.
        print(term_text("pages: no session linked %s, so it is never fetched (refetch is for linked pages)" % target),
              file=sys.stderr)
        return 5
    if a.cmd == "sync":
        run = Run(db)
    elif a.cmd == "fetch":
        every = a.all
        max_n = a.max if a.max is not None else (None if every else MAX_PER_RUN)
        run = Run(db, deadline=deadline, max_n=max_n, wayback_cap=None if every else WAYBACK_PER_RUN)
    else:
        run = Run(db, wayback_cap=None, route_caps=False, ttl0=True, refetch=True)
    _start_run(db, run)
    _sweep_incoming()
    ok = False
    try:
        rebuild_from_manifest(db, run.stats)
        sync_queue(db, run.stats, off)
        if a.cmd == "fetch":
            new = a.new or a.all or not a.retry
            fetch(run, new=new, retry=a.retry or a.all, off=off)
        elif a.cmd == "refetch":
            row = _row(db, target)
            if row is None:
                _, first = links_of(db, target, off)
                db.execute("INSERT INTO pages(url_norm, url, status, attempts, first_linked) VALUES (?,?,'pending',0,?)",
                           (target, target, first))
                db.commit()
                row = _row(db, target)
            fetch(run, rows=[row], off=off)
        ok = run.engine_errors == 0
    finally:
        shutil.rmtree(str(run.incoming), ignore_errors=True)
        stats = _end_run(db, run, ok)
    print(_summary(stats))
    if a.cmd == "refetch":
        row = _row(db, target)
        print(term_text("%s  %s  %s" % (row["status"], row["url"], row["snapshot"] or row["reason"] or "")))
    return 0 if ok else 1


def _cmd_list(a, profile=None):
    try:
        off = _off(profile)
    except SettingsError:                                    # what is off can't be told: as if chats were
        off = frozenset(["convo"])
    try:
        db = C.open_index(readonly=True)
    except (FileNotFoundError, OSError) as e:
        print(term_text("pages: %s" % e), file=sys.stderr)
        return 3
    try:
        q = "SELECT %s FROM pages" % ", ".join(COLS)
        args = []
        if a.status:
            q += " WHERE status=?"
            args.append(a.status)
        q += " ORDER BY first_linked IS NULL, first_linked DESC, url_norm"
        shown = _shown(db, off)
        rows = (d for d in (dict(zip(COLS, r)) for r in db.execute(q, args)) if shown(d["url_norm"]))
        for d in itertools.islice(rows, max(0, a.limit) if a.limit else None):
            if a.json:
                print(json_text(json.dumps(d, ensure_ascii=False)))
            else:
                print(term_text("%-8s %s  %s" % (d["status"], d["url"], d["snapshot"] or d["reason"] or "")))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
