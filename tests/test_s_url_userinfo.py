"""test_s_url_userinfo.py: the password in a URL's user:password@ part is redacted, whatever URL it is written in,
and a placeholder password, a URL with a user and no password, a host and port and an e-mail address are stored as
they are.

    scripts/run-tests.sh test_s_url_userinfo

None of gitleaks 8.30.1's default rules reads a URL's userinfo but sidekiq-sensitive-url, which takes one host's gems
URL, and redact.redact_url takes it out of a link field but never out of chunk text. redact_rules' ls-url-userinfo
takes a URL's user:password@ part from its :// to the @ before its host: the user up to the first colon, the password
on to the last @ the run reaches, each in positive ASCII classes with a bound on every repeat, so it is one of the
bounded rules and the slicing bounds stay as they were. Its one group, the secret gitleaks measures (entropy 2) and
matches the allowlists against, is the password with the colon before it and the @ after it (and, before an image
digest, the digest's head), never the user, so none of the global allowlist's whole-value forms can match it; its own
allowlist takes a placeholder password whole (a word, a variable, a template, format or printf field, the global
allowlist's placeholder forms anchored) and an image tag before a digest, and nothing that merely starts or ends like
one. On a line with percent escapes gitleaks reports the rule again in the decoded text, as the match joined with the
line's whole escaped stretch; redact drops that copy beside the raw finding.

TestTheRule, without gitleaks: the regex is ASCII and bounded, its longest match 1,211 bytes, under
LONGEST_BOUNDED_MATCH, its keyword in every match and its one group the password between its colon and its @; on
invented URLs it reads the user and the password Python's urlsplit reads, and nothing from a URL with no password; an
image digest's head joins the secret only when sha256: and 9 hex digits follow the @; the allowlist is anchored,
allows every placeholder password whole and every image tag before a digest, and none with a random part added
before, after or inside; the rule renders with its allowlist after its keywords; a decoded copy is dropped only where
a raw finding of the same rule overlaps it. TestTheRuleFromThePinnedConfig reads the default config from the gitleaks
binary the package runs: sidekiq-sensitive-url is its one rule that reads a URL's user:password@ part, and gitleaks
reports the rule's longest match whole, within the window bound. TestUrlPasswords, with gitleaks: the eight shapes
(curl with the URL bare and quoted, postgres, mongodb+srv, redis with no user, git clone, ftp, http to an IP and port)
and more forms each come back with one redaction from the :// to the @, the scheme and host kept; without the rule
each is stored as it is; a password that starts or ends like a placeholder is redacted, and so is one gitleaks' global
allowlist would let through were the password alone the secret; placeholders, code that builds a URL from fields, image
references with a digest and URLs with no password are stored as they are; a password before a host named sha256 is
redacted; a Sidekiq gems URL is stored and counted as without the rule; a token a default rule reports inside the part
is one redaction of the whole part, both rules named; on a line with percent escapes, in the password, the user or
around the URL, the password is one redaction from the :// to the @, the host and the rest of the line kept, whole and
in a sliced item; a URL whose :// and @ are escaped too, in the same escaped stretch as a plain one, withholds its
item; on an invented corpus every finding the scan made without the rule is still made, and an item with no finding of
the rule comes back as it did; and in a big item staged as slices, passwords inside a slice, across a slice's start
and end, across byte 125,000 and in an overlap are each redacted once. The classes that run or read gitleaks skip
without it, as the other gitleaks tests do. The texts are invented and the passwords random: never a real secret.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import random
import re
import secrets
import shutil
import string
import tempfile
import unittest
import urllib.parse
import warnings
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-uu-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_url_userinfo")

from hayfind import redact as X            # noqa: E402
from hayfind import redact_rules as R      # noqa: E402

try:                                                         # Python 3.11 and later
    from re import _constants as RC, _parser as RP
except ImportError:                                          # 3.9
    import sre_constants as RC
    import sre_parse as RP

import _scanners as SC                     # noqa: E402

REAL = SC.SCANNER.path                     # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)


def with_gitleaks(test):
    """The test runs with gitleaks, whichever program the others take: it says what gitleaks' own rules find, or leave.
    Betterleaks has rules of its own for an address with a login (test_s_login_in_address.py)."""
    return unittest.skipUnless(SC.have(SC.GITLEAKS), "needs gitleaks")(SC.use(SC.GITLEAKS)(test))


# Random passwords leave out l and L, so none can hold "false" or "null", which gitleaks' global allowlist lets
# through in any rule's secret, and each starts with Q, so none starts with "true": a test's password is then always
# reported.
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
HEX = "0123456789abcdef"
RULE = "ls-url-userinfo"
MARK = "[redacted: %s]" % RULE
CONFIG_HEADER = b"# This file has been auto-generated. Do not edit manually."
HEADER = "[[rules]]"
REPEATS = tuple(getattr(RC, n) for n in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT") if hasattr(RC, n))
# The eight shapes the review reproduced, each stored unredacted before the rule.
SHAPES = (("curl", "curl https://admin:%s@api.example.com/v1/items\n"),
          ("curl-quoted", "curl -s 'https://admin:%s@api.example.com/v1/items'\n"),
          ("postgres", "DATABASE_URL=postgres://app:%s@db.example.com:5432/app\n"),
          ("mongodb-srv", "mongodb+srv://app:%s@cluster0.example.net/db\n"),
          ("redis", "redis://:%s@cache.example.com:6379/0\n"),
          ("git-clone", "git clone https://alice:%s@git.example.com/team/repo.git\n"),
          ("ftp", "ftp://bob:%s@files.example.com/pub\n"),
          ("http-ip", "http://user:%s@10.0.0.5:8080/admin\n"))
# More forms: a user that is an e-mail address, a placeholder or a shell variable; two hosts; a Markdown link; a JSON
# string; an autolink; a mixed-case scheme.
MORE_FORMS = (("email-user", "ftp://me@example.com:%s@ftp.example.com/\n"),
              ("angle-user", "https://<user>:%s@host.example.com/\n"),
              ("brace-user", "https://${USER}:%s@host.example.com/\n"),
              ("two-hosts", "mongodb://u:%s@h1.example.com:27017,h2.example.com:27017/db\n"),
              ("markdown", "[db](postgres://app:%s@db.example.com/app)\n"),
              ("json", '{"url": "redis://default:%s@cache.example.com:6379"}\n'),
              ("autolink", "<https://bob:%s@example.com/x>\n"),
              ("scheme-case", "HTTPS://Bob:%s@Example.com/\n"))
# Characters a password may hold (it runs to the last @ before its host, so @ and : too).
PASSWORD_CHARS = "!$%&()+*,.;<=>@[]^_{|}~:-"
# Placeholder passwords the allowlist takes whole.
ALLOWED = ("password", "Password", "PASSWORD", "passwd", "pwd", "secret", "changeme", "changeit", "token",
           "your_password", "YOUR-PASSWORD-HERE", "yourpassword", "mysecretpassword", "my-password", "db_password",
           "the_password", "app-password", "secret_password", "password_here", "your_db_password",
           "my-app-password", "<password>", "<your-password>", "[password]", "$PASSWORD", "$DB_PASSWORD",
           "${DB_PASSWORD}", "${db_pass}", "$1", "$12", "${12}", "%PASSWORD%", "%db_pass%", "@DB_PASSWORD@",
           "@db_pass@", "{{password}}", "{{db.password}}", "${{secrets.DB_PASSWORD}}", "%(password)s", "%+v", "%-d",
           "{0}", "{12}", "{password}", "{db_password}", "{self.password}", "{settings.DB_PASSWORD}",
           "${dbPassword}", "${process.env.DB_PASSWORD}", "${config.db.password}", "${encodeURIComponent(pass)}",
           "${encodeURIComponent(process.env.DB_PASSWORD)}", "REDACTED", "redacted", "xxxxxxxx", "********")
# Image tags the allowlist keeps before an image digest's head (sha256: and 9 hex digits after the @).
TAGS = ("3.19", "latest", "1.27-alpine", "v2.1.0_rc1", "20.04", "Q" + "a" * 126)
# Placeholder URLs whole, as they are written: kept by the allowlist, by entropy (x, pass, test, $PASS) or because
# the rule's classes don't take them (a blank inside).
PLACEHOLDER_URLS = tuple("postgres://user:%s@db.example.com:5432/app\n" % p for p in ALLOWED) + (
    "postgres://user:pass@db.example.com/app\n", "postgres://username:password@db.example.com/app\n",
    "postgres://<user>:<password>@db.example.com/app\n", "postgres://${USER}:${PASS}@db.example.com/app\n",
    "postgres://$USER:$PASS@db.example.com/app\n", "postgres://admin:x@db.example.com/app\n",
    "postgres://test:test@localhost/app\n", "postgres://%s:%s@%s/%s\n",
    "postgres://%(user)s:%(password)s@%(host)s/app\n", "postgres://{{ user }}:{{ password }}@db.example.com/app\n",
    "https://user:pw@example.com/\n",
    # code that builds a URL from fields
    'url = f"postgresql://{user}:{password}@{host}:{port}/{db}"\n',
    '"postgresql://{0}:{1}@{2}/{3}".format(u, p, h, db)\n', '"postgresql://{}:{}@{}/{}".format(u, p, h, db)\n',
    'url = f"postgresql://{self.user}:{self.password}@{self.host}/db"\n',
    "const url = `mongodb://${dbUser}:${dbPassword}@${host}/db`;\n",
    "const url = `mongodb://${user}:${process.env.DB_PASSWORD}@${host}/db`;\n",
    "const uri = `mongodb+srv://${user}:${encodeURIComponent(pass)}@cluster0.example.net/?retryWrites=true`;\n",
    "postgres://app:REDACTED@db.example.com/app\n",
    "postgres://$11:$12@$13/app\n", "postgres://${11}:${12}@${13}/app\n",
    'fmt.Sprintf("postgres://%s:%+v@%s/app", u, p, h)\n',
    "DATABASE_URL: postgres://app:${{secrets.DB_PASSWORD}}@db.example.com/app\n")
# URLs and text with no password in a user:password@ part.
KEPT = ("ssh://git@github.com/org/repo.git\n", "https://user@example.com/x\n", "http://10.0.0.5:8080/admin\n",
        "redis://cache.example.com:6379/0\n", "write to alice@example.com or bob.smith@example.org\n",
        "ssh://git@host.example.com:22/x\n", "http://localhost:5173/@vite/client and http://localhost:3000/@fs/x\n",
        "https://example.com:8443/users/@alice\n", "http://[::1]:8080/x\n", "mailto:alice@example.com\n",
        "git@github.com:org/repo.git\n", "https://user@example.com:8443/x\n", "see http://localhost:8080\n",
        "https://example.com:8443/?to=alice@example.com\n", "https://example.com:8443#bob@example.com\n",
        "http://localhost:3000\nalice@example.com\n", "jdbc:postgresql://db.example.com:5432/app\n",
        # a JSON string's line break written as backslash and n: the run stops at the backslash
        '{"log": "see http://localhost:3000' + chr(92) + 'nalice@example.com"}\n')


def rnd(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def pw():
    """A random password gitleaks always reports: a Q and 20 characters, no l or L."""
    return "Q" + rnd(20)


def fake_pat():
    return "ghp_" + rnd(36)                # GitHub's token shape, random


def word_lines(size, seed=7):
    rng = random.Random(seed)
    words = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil")
    out, n = [], 0
    while n < size:
        line = " ".join(rng.choice(words) for _ in range(rng.randint(3, 30)))
        out.append(line)
        n += len(line) + 1
    return "\n".join(out)[:size]


def put(text, at, s):
    """text with s written over it from character `at` (same length)."""
    return text[:at] + s + text[at + len(s):]


def mkdtemp(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


def own_rule():
    (rule,) = [r for r in R.RULES if r["id"] == RULE]
    return rule


def redacted(text, password):
    """text with its URL's :// to the @ after password replaced by the rule's marker: what the scan must store."""
    j = text.index(password) + len(password)
    i = text.rindex("://", 0, j)
    assert text[j] == "@"
    return text[:i] + MARK + text[j + 1:]


def width(seq):
    """The most bytes a match of the parsed regex seq can take; fails on a class that isn't positive ASCII, any
    other construct than literals, classes, groups, branches and repeats, and a repeat without a bound."""
    total = 0
    for op, av in seq:
        if op is RC.LITERAL:
            assert av < 128, av
            total += 1
        elif op is RC.IN:
            for o, a in av:
                assert o in (RC.LITERAL, RC.RANGE), o
                assert (a if o is RC.LITERAL else a[1]) < 128, a
            total += 1
        elif op is RC.SUBPATTERN:
            total += width(av[-1])
        elif op is RC.BRANCH:
            total += max(width(b) for b in av[1])
        elif op in REPEATS:
            _lo, hi, sub = av
            assert hi != RC.MAXREPEAT, "a repeat without a bound"
            total += hi * width(sub)
        else:
            raise AssertionError("unexpected %s" % op)
    return total


def default_config():
    """The default config embedded in the gitleaks the package runs, as text, or None."""
    with open(SC.GITLEAKS.path, "rb") as f:
        data = f.read()
    i = data.find(CONFIG_HEADER)
    if i < 0:
        return None
    j = i
    while j < len(data) and (32 <= data[j] < 127 or data[j] in (9, 10, 13)):
        j += 1
    return data[i:j].decode("ascii")


class Staging(object):
    def setUp(self):
        self.staging = mkdtemp("hf-uu-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


def whole_file_findings(test, text):
    """gitleaks' findings in text staged whole, one file with the canary tail: [(start byte, end byte, rule)]."""
    work = tempfile.mkdtemp(prefix="scan-uu-", dir=str(test.staging))
    canary = "lscanary" + os.urandom(16).hex()
    try:
        X._stage(os.path.join(work, "i"), [(0, text)], canary)
        found = X._run_scanner(work, os.path.join(work, "i"), canary)
    finally:
        shutil.rmtree(work)
    own, _seen = X._own_findings(text, found.get(0, []))
    b = text.encode("utf-8")
    out = []
    for f in own:
        (s, e, _r), = X._spans(b, [f])
        out.append((s, e, f["rule"]))
    return out


# ------------------------------------------------------------------ the rule, without gitleaks


class TestTheRule(unittest.TestCase):
    def test_it_is_a_bounded_ascii_rule_whose_keyword_is_in_every_match(self):
        """Every class positive ASCII and every repeat bounded: its longest match is 1,211 bytes (a user of 200, a
        password of 990, an image digest's head of 16), under LONGEST_BOUNDED_MATCH, so the slicing's bounds hold it
        with no measure of its own. Its match starts with its keyword, so a slice holding the match runs the rule; its
        one group is the password between its colon and its @, entropy 2."""
        rule = own_rule()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            parsed = RP.parse(rule["regex"])
        self.assertEqual(width(parsed), 3 + 200 + 1 + 990 + 1 + len("sha256:") + 9)
        self.assertLess(width(parsed), X.LONGEST_BOUNDED_MATCH)
        for names in (X.ONE_LINE_RULES, X.MEASURED_RULES, X.PATH_RULES, X._FAR_OWN_RULES):
            self.assertNotIn(RULE, names)
        self.assertTrue(rule["regex"].startswith("://"))
        self.assertEqual(rule["keywords"], ["://"])
        self.assertEqual(rule["entropy"], 2)
        self.assertEqual(re.compile(rule["regex"]).groups, 1)
        self.assertNotIn("(?i", rule["regex"])           # Go's case folds would count k and s as more bytes

    def test_it_reads_the_user_and_password_urlsplit_reads(self):
        """On 3,000 invented URLs with a password (a user empty, a word, an e-mail address, a token or of any
        character the rule takes; a password of any of them, @ and : included): the rule's one match runs from the
        :// to the @ before the host, its group is the password Python's urlsplit reads and the user before it is
        urlsplit's user. On 3,000 with no password (a user or none, a port, a path, a query or fragment holding an @)
        it matches nothing."""
        rx = re.compile(own_rule()["regex"])
        rng = random.Random(29)
        chars = ALNUM + "!$%&()+*,.;<=>^_{|}~-"       # no [ or ]: urlsplit reads them as an IPv6 host's
        schemes = ("http", "https", "ftp", "postgres", "mongodb+srv", "redis", "amqp", "s3", "git+ssh")
        hosts = ("db.example.com", "10.0.0.5", "localhost", "h1.example.com:27017,h2.example.com", "example.org")
        tails = ("", "/", "/app", ":5432/app", "?x=1", "#top", "/a@b", "?to=a@b.com", "#c@d")
        for _ in range(3000):
            user = rng.choice(("", "admin", "me@example.com", rnd(32, HEX),
                               "".join(rng.choice(chars + "@") for _k in range(rng.randint(1, 30)))))
            password = "".join(rng.choice(chars + "@:") for _k in range(rng.randint(1, 60)))
            url = "%s://%s:%s@%s%s" % (rng.choice(schemes), user, password, rng.choice(hosts), rng.choice(tails))
            parts = urllib.parse.urlsplit(url)
            m = rx.search(url)
            self.assertIsNotNone(m, url)
            self.assertEqual(m.start(), url.index("://"), url)
            self.assertEqual(m.group(1), ":" + parts.password + "@", url)
            self.assertEqual(url[m.start() + 3:m.start(1)], parts.username, url)
            self.assertEqual(m.end(), len("%s://%s:%s@" % (parts.scheme, user, password)), url)
        for _ in range(3000):
            user = rng.choice(("", "git@", "me@example.com@", "admin@", rnd(32, HEX) + "@"))
            url = "%s://%s%s%s%s" % (rng.choice(schemes), user, rng.choice(hosts), rng.choice(("", ":8080", ":22")),
                                     rng.choice(tails))
            self.assertIsNone(rx.search(url), url)

    def test_an_image_digests_head_joins_the_secret_only_after_its_at(self):
        """docker://IMAGE:TAG@sha256:DIGEST: the group runs on over sha256: and the digest's first 9 hex digits. A host
        named sha256 with a port, upper-case hex, 8 hex digits or a digest that isn't the host's place leave the
        secret ending at the @."""
        rx = re.compile(own_rule()["regex"])
        digest = rnd(8, HEX) + "f" + rnd(55, HEX)
        for url in ("docker://alpine:3.19@sha256:%s" % digest, "docker-image://nginx:1.27@sha256:%s" % digest):
            m = rx.search(url)
            self.assertEqual(m.group(1), url[url.index(":", url.index("://") + 3):url.index("@") + 17], url)
            self.assertTrue(m.group(1).endswith("@sha256:" + digest[:9]), url)
        for url in ("https://u:%s@sha256:8080/x" % pw(), "docker://alpine:3.19@sha256:%s" % digest[:8],
                    "docker://alpine:3.19@sha256:%s" % digest.upper(), "docker://alpine:3.19@SHA256:%s" % digest,
                    "https://u:%s@db.example.com/sha256:%s" % (pw(), digest)):
            m = rx.search(url)
            self.assertTrue(m.group(1).endswith("@"), url)

    def test_its_allowlist_takes_a_placeholder_whole_only(self):
        """Thirteen regexes, each anchored to the whole secret, a password between its colon and its @: every
        placeholder is allowed by one of the first twelve, and none is with a random part before it, after it or (for
        a word) inside it, nor is a random password, nor a placeholder without its colon or its @; nor a mixed-case
        name in a variable or a format field, nor a number of three digits. The last allows an image tag before an
        image digest's head, and no tag with a character a tag can't hold, of 129 characters, or without the head."""
        allow = [re.compile(rx) for rx in own_rule()["allowlist"]]
        self.assertEqual(len(allow), 13)
        for rx in own_rule()["allowlist"]:
            self.assertTrue(R._anchored(rx), rx)
        head = "@sha256:" + rnd(9, HEX)
        for tag in TAGS:
            self.assertEqual([k for k, rx in enumerate(allow) if rx.search(":" + tag + head)], [12], tag)
        for v in ("3.19!x", "-3.19", ".3", "a" * 129, "Q" + rnd(12) + "/x", pw() + ":" + pw()):
            self.assertFalse(any(rx.search(":" + v + head) for rx in allow), v)
        for v in ("3.19@", "3.19@sha256:" + rnd(8, HEX), "3.19@sha256:" + rnd(8, HEX).upper() + "F"):
            self.assertFalse(any(rx.search(":" + v) for rx in allow), v)
        for v in ("{Q%sq}" % rnd(12), "${Q%sq}" % rnd(12), "$Q%sq" % rnd(12), "@Q%sq@" % rnd(12), "%%Q%sq%%" % rnd(12),
                  "${Q%s.x}" % rnd(12), "${Q%s(x)}" % rnd(12), "{a.Q%sq}" % rnd(12), "$123", "${123}",
                  "{123}", "%Q", "%++v", "{{}}", "REDACTED" + rnd(8), "un" + "redacted"):
            self.assertFalse(any(rx.search(":%s@" % v) for rx in allow), v)
        used = set()
        for p in ALLOWED:
            hits = [k for k, rx in enumerate(allow) if rx.search(":%s@" % p)]
            self.assertTrue(hits, p)
            self.assertFalse(any(rx.search(v) for rx in allow for v in (p, ":" + p, p + "@")), p)
            used.update(hits)
        self.assertEqual(used, set(range(12)))
        for p in ALLOWED:
            variants = ["Qq" + rnd(10) + p, p + "Qq" + rnd(10), p + "-" + rnd(10)]
            if p[0].isalpha():
                variants.append(p[:2] + "Qq" + rnd(6) + p[2:])
            for v in variants:
                with self.subTest(value=v):
                    self.assertFalse(any(rx.search(":%s@" % v) for rx in allow))
        for v in [pw() for _ in range(50)] + ["<p>" + pw(), pw() + ">", "$Q" + rnd(12) + "q", "x" + pw(), "pass" + pw(),
                                             "[" + pw(), "{{" + pw(), "%(" + pw(), "%Q" + rnd(12) + "q%"]:
            self.assertFalse(any(rx.search(":%s@" % v) for rx in allow), v)

    def test_a_decoded_copy_is_dropped_only_beside_a_raw_finding_of_its_rule(self):
        """_drop_decoded_copies, on findings by staged file as _run_scanner gives them: a decoded finding of the rule
        that overlaps a raw one of it on the same line goes, touching it at either end column included (both are
        inclusive); one that only lies on the same line, one on another line, one in a file with no raw finding of the
        rule and a decoded finding of another rule beside a raw one of its own stay, and so does every raw finding."""
        def f(rule, sl, sc, ec, decoded=False, el=None):
            g = {"rule": rule, "sl": sl, "sc": sc, "el": sl if el is None else el, "ec": ec}
            if decoded:
                g["decoded"] = True
            return g
        raw = f(RULE, 2, 20, 40)
        found = {
            0: [raw, f(RULE, 2, 5, 90, True), f(RULE, 2, 40, 60, True), f(RULE, 2, 41, 60, True),
                f(RULE, 2, 5, 20, True), f(RULE, 2, 5, 19, True), f(RULE, 3, 1, 90, True), f(RULE, 1, 20, 40, True)],
            1: [f(RULE, 1, 1, 50, True)],
            2: [f("github-pat", 1, 10, 50), f("github-pat", 1, 1, 70, True), f(RULE, 1, 60, 80)],
            3: [f(X.CANARY_RULE, 3, 2, 41)],
        }
        got = X._drop_decoded_copies(found)
        self.assertIs(got, found)
        self.assertEqual(got[0], [raw, f(RULE, 2, 41, 60, True), f(RULE, 2, 5, 19, True), f(RULE, 3, 1, 90, True),
                                  f(RULE, 1, 20, 40, True)])
        self.assertEqual(got[1], [f(RULE, 1, 1, 50, True)])
        self.assertEqual(got[2], [f("github-pat", 1, 10, 50), f("github-pat", 1, 1, 70, True), f(RULE, 1, 60, 80)])
        self.assertEqual(got[3], [f(X.CANARY_RULE, 3, 2, 41)])
        self.assertEqual(X.DECODED_COPY_RULES, (RULE, "ls-url-user-token"))

    def test_it_renders_with_its_allowlist_after_its_keywords(self):
        toml = R.render_toml()
        block = toml.split("id = '''%s'''" % RULE, 1)[1].split(HEADER, 1)[0]
        lines = block.strip("\n").split("\n")
        self.assertEqual(lines[2:6], ["entropy = 2.0", "keywords = ['''://''']", "[[rules.allowlists]]",
                                      "regexes = [%s]" % ", ".join("'''%s'''" % r for r in own_rule()["allowlist"])])
        self.assertEqual(lines[6:], [])


# ------------------------------------------------------------------ the rule and gitleaks' own


@unittest.skipUnless(SC.have(SC.GITLEAKS), "needs gitleaks")
class TestTheRuleFromThePinnedConfig(Staging, unittest.TestCase):
    def setUp(self):
        super(TestTheRuleFromThePinnedConfig, self).setUp()
        self.text = default_config()
        if self.text is None:
            self.skipTest("this gitleaks holds no default config this test can read")

    def test_sidekiq_is_the_one_default_rule_that_reads_a_urls_userinfo(self):
        """Of the default rules, three name a :// and two an @ after it, and only sidekiq-sensitive-url's comes
        before any / (the Teams webhook's is in its path): that is the one default rule whose match holds a
        user:password@ part, the twin redact.TWINS names."""
        after_scheme = {}
        for block in self.text.split("\n" + HEADER + "\n")[1:]:
            rid = re.search(r'^id = "([^"]+)"$', block, re.M).group(1)
            rx = re.search(r"^regex = '''(.*?)'''$", block, re.M)
            if rx and "://" in rx.group(1):
                after_scheme[rid] = rx.group(1).split("://", 1)[1]
        self.assertEqual(sorted(after_scheme), ["microsoft-teams-webhook", "sidekiq-sensitive-url",
                                                "slack-webhook-url"])
        userinfo = [rid for rid, rest in after_scheme.items() if "@" in rest and "/" not in rest.split("@", 1)[0]]
        self.assertEqual(userinfo, ["sidekiq-sensitive-url"])
        self.assertTrue(after_scheme["sidekiq-sensitive-url"].startswith("([a-f0-9]{8}:[a-f0-9]{8})@"))
        self.assertIn((RULE, "sidekiq-sensitive-url"), X.TWINS)

    def test_the_longest_match_is_reported_whole_within_the_window_bound(self):
        """A user of 200 characters, a password of 990 and an image digest after the @: one finding of 1,211 bytes,
        no longer than any bounded rule's match can be, and within _window_bound."""
        text = "see docker://%s:%s@sha256:%s\n" % (rnd(200), "Q" + rnd(989), rnd(64, HEX))
        found = whole_file_findings(self, text)
        self.assertEqual([r for _s, _e, r in found], [RULE])
        (s, e, _r), = found
        self.assertEqual(e - s, 1211)
        self.assertLessEqual(e - s, X.LONGEST_BOUNDED_MATCH)
        self.assertLessEqual(e - s, X._window_bound(text))
        self.assert_nothing_staged()


# ------------------------------------------------------------------ through the scan


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestUrlPasswords(Staging, unittest.TestCase):
    def scan_without_the_rule(self, items):
        without = [r for r in R.RULES if r["id"] != RULE]
        with mock.patch.object(R, "RULES", without):
            return X.scan_and_redact(items, self.staging)

    def assert_redacted_once(self, got, text, password):
        self.assertEqual(got, (redacted(text, password), 1, [RULE]), text)

    def test_every_shape_is_redacted_from_its_scheme_to_its_host(self):
        """The eight shapes and the more forms, each with a random password, and a password holding each character
        a password may: one redaction by the rule alone, the :// to the @ replaced, everything else kept."""
        items, pws = [], {}
        for key, fmt in SHAPES + MORE_FORMS:
            pws[key] = pw()
            items.append((key, fmt % pws[key]))
        for i, ch in enumerate(PASSWORD_CHARS):
            key = "char%d" % i
            pws[key] = "Q" + rnd(8) + ch + "Z" + rnd(7)          # Z: never a percent escape's hex digit
            items.append((key, "postgres://app:%s@db.example.com/app\n" % pws[key]))
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            with self.subTest(item=key):
                self.assert_redacted_once(out[key], text, pws[key])
        self.assert_nothing_staged()

    @with_gitleaks
    def test_without_the_rule_they_are_stored_as_they_are(self):
        """The gap the rule closes: with gitleaks' defaults and the other own rules, every shape comes back as it
        went in."""
        items = [(key, fmt % pw()) for key, fmt in SHAPES]
        out = self.scan_without_the_rule(items)
        for key, text in items:
            self.assertEqual(out[key], (text, 0, []), key)
        self.assert_nothing_staged()

    def test_a_password_that_starts_or_ends_like_a_placeholder_is_redacted(self):
        items, pws = [], {}
        for i, p in enumerate(["password" + rnd(16), rnd(16) + "password", "x" + rnd(16), "changeme" + rnd(16),
                               "<p>" + rnd(16), rnd(16) + ">", "$Q" + rnd(16) + "q", "[pw]" + rnd(16),
                               "{{p}}" + rnd(16), "%(p)s" + rnd(16), "Q" + rnd(16) + "token",
                               "{Q" + rnd(16) + "q}", "${Q" + rnd(16) + "q}", "${Q" + rnd(16) + ".x}",
                               "{a.Q" + rnd(12) + "q}", "$123", "{123}", "%s" + rnd(16), "{0}" + rnd(16),
                               "@DB_PASSWORD@" + rnd(16), "3.19" + rnd(16)]):
            pws["p%d" % i] = p
            items.append(("p%d" % i, "postgres://app:%s@db.example.com/app\n" % p))
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            with self.subTest(item=key):
                self.assert_redacted_once(out[key], text, pws[key])
        self.assert_nothing_staged()

    @with_gitleaks
    def test_a_password_the_global_allowlist_takes_alone_is_redacted(self):
        """gitleaks' global allowlist matches a rule's whole secret, its one-case forms in any case: a password of $
        and letters, %word% or @word@ in mixed case, one starting with true or ending in null. With the password alone
        as the secret each would get through; the rule's secret holds the colon and the @ too, so each is redacted.
        The control: the same rule with the password alone as its secret reports none of them."""
        letters = string.ascii_letters.replace("l", "").replace("L", "")
        items, pws = [], {}
        for i, p in enumerate(["$Q" + rnd(12, letters) + "q", "%Q" + rnd(12, letters) + "q%",
                               "@Q" + rnd(12, letters) + "q@", "$Ab_" + rnd(10, letters) + "Q", "true" + rnd(16),
                               "Q" + rnd(16) + "null"]):
            pws["g%d" % i] = p
            items.append(("g%d" % i, "postgres://app:%s@db.example.com/app\n" % p))
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            with self.subTest(item=key):
                self.assert_redacted_once(out[key], text, pws[key])
        tail = "]{1,990}@(?:sha(?:256|512):[0-9a-f]{9})?)"
        self.assertEqual(own_rule()["regex"].count("(:[") + own_rule()["regex"].count(tail), 2)
        bare = dict(own_rule(), regex=own_rule()["regex"].replace("(:[", ":([").replace(tail, "]{1,990})@"),
                    allowlist=[rx[:1] + rx[2:-2] + rx[-1:] for rx in own_rule()["allowlist"] if rx.endswith("@$")])
        with mock.patch.object(R, "RULES", [r for r in R.RULES if r["id"] != RULE] + [bare]):
            alone = X.scan_and_redact(items, self.staging)
        for key, text in items:
            self.assertEqual(alone[key], (text, 0, []), key)
        self.assert_nothing_staged()

    @with_gitleaks
    def test_placeholders_and_urls_with_no_password_are_stored_as_they_are(self):
        items = [("p%d" % i, t) for i, t in enumerate(PLACEHOLDER_URLS)] + [("k%d" % i, t) for i, t in enumerate(KEPT)]
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            self.assertEqual(out[key], (text, 0, []), (key, text))
        self.assert_nothing_staged()

    def test_an_image_reference_with_a_digest_is_stored_as_it_is(self):
        """skopeo's, podman's and buildx's docker:// and docker-image:// references, IMAGE:TAG@sha256:DIGEST: the tag
        isn't a password, and the allowlist keeps it before the digest's head."""
        items = []
        for i, tag in enumerate(TAGS):
            digest = rnd(64, HEX)
            items += [("skopeo%d" % i, "skopeo inspect docker://alpine:%s@sha256:%s\n" % (tag, digest)),
                      ("podman%d" % i, "podman pull docker://nginx:%s@sha256:%s\n" % (tag, digest)),
                      ("buildx%d" % i, "docker buildx build --build-context base=docker-image://alpine:%s@sha256:%s .\n"
                       % (tag, digest))]
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            self.assertEqual(out[key], (text, 0, []), key)
        self.assert_nothing_staged()

    def test_a_password_before_a_host_named_sha256_or_before_a_digest_is_redacted(self):
        """A password before a host named sha256 with a port is redacted from the :// to the @. A password that isn't
        an image tag before an image digest is redacted with the digest's head the secret took."""
        p1, p2, digest = pw(), pw() + "!x", rnd(64, HEX)
        host = "https://u:%s@sha256:8080/x\n" % p1
        image = "skopeo inspect docker://alpine:%s@sha256:%s\n" % (p2, digest)
        out = X.scan_and_redact([("host", host), ("image", image)], self.staging)
        self.assert_redacted_once(out["host"], host, p1)
        j = image.index(p2) + len(p2)
        self.assertEqual(out["image"], (image[:image.index("://")] + MARK + image[j + len("@sha256:") + 9:], 1, [RULE]))
        self.assertNotIn(p2, out["image"][0])
        self.assert_nothing_staged()

    def test_a_sidekiq_gems_url_is_stored_and_counted_as_without_the_rule(self):
        """sidekiq-sensitive-url reports the gems URL from its scheme to past its host and the rule its :// to @
        inside it: the rule's finding is dropped (redact._drop_twins), so the text and counts are the default
        rule's alone."""
        items = []
        for i in range(4):
            user, password = "".join(random.sample(HEX, 8)), "".join(random.sample(HEX, 8))
            host = ("gems", "enterprise")[i % 2]
            items.append(("s%d" % i, "BUNDLE_GEMS__CONTRIBSYS__COM=https://%s:%s@%s.contribsys.com/\n"
                          % (user, password, host)))
        both = whole_file_findings(self, items[0][1])
        self.assertEqual(sorted(r for _s, _e, r in both), sorted([RULE, "sidekiq-sensitive-url"]))
        out = X.scan_and_redact(items, self.staging)
        alone = self.scan_without_the_rule(items)
        for key, text in items:
            with self.subTest(item=key):
                self.assertEqual(out[key], alone[key])
                self.assertEqual(out[key][1:], (1, ["sidekiq-sensitive-url"]))
        self.assert_nothing_staged()

    @unittest.skipUnless(SC.have(SC.BETTERLEAKS), "needs Betterleaks")
    def test_a_service_url_betterleaks_reports_whole_is_counted_once(self):
        """generic-credential-uri reports a service's address from its scheme to past its host. An escaped character
        in the password leaves both rules' findings in the report: the one of the login stays (redact._to_login)."""
        for escaped in ("%3f", "%23"):
            text = "see %s://rose:%s%s%s@10.0.0.2 now\n" % ("smtp", rnd(6), escaped, rnd(6))
            with self.subTest(escaped=escaped), SC.use(SC.BETTERLEAKS):
                both = whole_file_findings(self, text)
                self.assertEqual({r for _s, _e, r in both}, {RULE, "generic-credential-uri"})
                out = X.scan_and_redact([("a", text)], self.staging)["a"]
                self.assert_redacted_once(out, text, text[text.index("rose:") + 5:text.index("@")])
        self.assert_nothing_staged()

    @with_gitleaks
    def test_a_token_a_default_rule_reports_inside_the_part_is_one_redaction(self):
        """A GitHub token as the password, or as the user with a password that isn't a placeholder: github-pat
        reports the token as it does without the rule, and the rule the whole part around it; one redaction of the
        part, both rules named, the token gone."""
        items, toks = [], {}
        for key, fmt in (("as-password", "git clone https://x-access-token:%s@github.com/org/repo.git\n"),
                         ("as-user", "git clone https://%s:x-oauth-basic@github.com/org/repo.git\n")):
            toks[key] = fake_pat()
            items.append((key, fmt % toks[key]))
        out = X.scan_and_redact(items, self.staging)
        alone = self.scan_without_the_rule(items)
        for key, text in items:
            with self.subTest(item=key):
                red, n, ids = out[key]
                self.assertNotIn(toks[key], red)
                self.assertEqual((n, sorted(ids)), (1, sorted(["github-pat", RULE])))
                self.assertEqual(red.count("[redacted: "), 1)
                self.assertTrue(red.startswith("git clone https[redacted: "), red)
                self.assertTrue(red.endswith("]github.com/org/repo.git\n"), red)
                self.assertEqual((alone[key][1], sorted(alone[key][2])),
                                 (1, ["github-pat"] + ["ls-url-user-token"] * (key == "as-user")))
                self.assertNotIn(toks[key], alone[key][0])
        self.assert_nothing_staged()

    def test_a_percent_encoded_password_is_one_redaction(self):
        """A password with an @ written %40: the rule reports it in the raw text and gitleaks again in the decoded
        text, at the same span; the decoded copy is dropped: one redaction, the rule named once."""
        a, b = "Q" + rnd(10), rnd(10)
        text = "postgres://app:%s%%40%s@db.example.com/app\n" % (a, b)
        out = X.scan_and_redact([("pct", text)], self.staging)["pct"]
        self.assertEqual(out, (redacted(text, "%s%%40%s" % (a, b)), 1, [RULE]))
        self.assert_nothing_staged()

    def test_a_url_on_a_line_with_percent_escapes_keeps_its_host_and_counts_once(self):
        """Escapes in the password and later in the query; escapes before and after a URL whose password has none;
        an escaped user and a later escape; a Markdown line with escaped links around a psql command. gitleaks reports
        the rule in the raw text and again in the line's decoded text, as the match joined with the whole escaped
        stretch, which would take the host and the rest of the stretch: the copy is dropped, so each line keeps
        everything but the :// to the @, counted once."""
        p = [pw() for _ in range(4)]
        a, b = "Q" + rnd(8), rnd(8)
        enc = "%s%%40%s" % (a, b)
        texts = [("in-password", enc, "DATABASE_URL=postgres://app:%s@db.example.com:5432/app"
                                      "?options=-c%%20statement_timeout%%3D5000\n" % enc),
                 ("around", p[0], "see https://example.com/a%%20b then postgres://app:%s@db.example.com/app and "
                                  "https://example.com/c%%20d for more\n" % p[0]),
                 ("in-user", p[1], "postgres://me%%40example.com:%s@db.example.com/app?x=my%%20app\n" % p[1]),
                 ("markdown", p[2], "- [Runbook](https://wiki.example.com/Runbook%%20Prod): connect with `psql "
                                    "postgres://app:%s@db.example.com/app`, owner Alice, see "
                                    "[Notes](https://docs.example.com/Team%%20Notes).\n" % p[2]),
                 ("after-only", p[3], "postgres://app:%s@db.example.com/app?x=a%%20b&y=c%%20d\n" % p[3])]
        raw = whole_file_findings(self, texts[1][2])
        self.assertEqual([r for _s, _e, r in raw], [RULE, RULE])        # the raw finding and its decoded copy
        self.assertEqual(sorted(e - s for s, e, _r in raw)[0], len("://app:%s@" % p[0]))
        out = X.scan_and_redact([(k, t) for k, _p, t in texts], self.staging)
        for key, password, text in texts:
            with self.subTest(item=key):
                self.assert_redacted_once(out[key], text, password)
        self.assert_nothing_staged()

    def test_an_escaped_url_in_the_same_escaped_stretch_withholds_its_item(self):
        """A plain URL password, then a URL whose :// and @ are escaped, on one line: the second's password is found
        only in the decoded text, as a copy that overlaps the first URL's raw finding and is dropped, so the second
        pass finds it in the redacted text and the item is withheld; nothing of it is stored. An escaped URL on a line
        of its own is redacted as gitleaks reports it, the whole escaped stretch, counted once."""
        p1, p2 = pw(), pw()
        both = ("postgres://a:%s%%40x@h1.example.com next=https%%3A%%2F%%2Fb%%3A%s%%40h2.example.com%%2F end\n"
                % (p1, p2))
        alone = "next=https%%3A%%2F%%2Fadmin%%3A%s%%40db.example.com%%2Fapp done\n" % p2
        out = X.scan_and_redact([("both", both), ("alone", alone)], self.staging)
        self.assertIsNone(out["both"][0])
        self.assertIn(RULE, out["both"][2])
        self.assertEqual(out["alone"], ("next=https" + MARK + "app done\n", 1, [RULE]))
        self.assert_nothing_staged()

    @with_gitleaks
    def test_every_finding_without_the_rule_is_still_made(self):
        """On 400 invented items mixing URLs (passwords real, placeholder or none), tokens of gitleaks' own
        formats, curl commands with -u values and plain words: every rule id the scan reports without the rule it
        reports with it, the same number of times; an item where the rule reports nothing comes back as without
        it, the same text, count and rule ids; and every real URL password is gone."""
        rng = random.Random(83)
        schemes = ("https", "postgres", "redis", "ftp", "mongodb+srv")

        def piece(secrets_out):
            k = rng.randrange(11)
            if k == 9:
                p = pw()
                secrets_out.append(p)
                return "x=%%20 %s://app:%s@db.example.com/x?y=a%%20b" % (rng.choice(schemes), p)
            if k == 10:
                return "a%%20b token %s c%%20d" % fake_pat()
            if k == 0:
                p = pw()
                secrets_out.append(p)
                return "%s://%s:%s@db.example.com/x" % (rng.choice(schemes), rng.choice(("app", "", "me@x.org")), p)
            if k == 1:
                return "%s://user:%s@db.example.com/x" % (rng.choice(schemes), rng.choice(ALLOWED))
            if k == 2:
                return rng.choice(KEPT).strip()
            if k == 3:
                return "token %s" % fake_pat()
            if k == 4:
                return "curl https://api.example.com -u admin:%s" % pw()
            if k == 5:
                return "curl https://api.example.com -u admin:x"
            if k == 6:
                return "git clone https://x-access-token:%s@github.com/o/r.git" % fake_pat()
            if k == 7:
                return "aws_access_key_id = AKIA%s" % rnd(16, string.ascii_uppercase + "234567")
            return " ".join(rng.choice(("garden", "river", "lamp", "table")) for _ in range(rng.randint(1, 8)))

        items, planted = [], {}
        for i in range(400):
            got = []
            text = "\n".join(piece(got) for _ in range(rng.randint(1, 5))) + "\n"
            items.append(("c%d" % i, text))
            planted["c%d" % i] = got
        out = X.scan_and_redact(items, self.staging)
        alone = self.scan_without_the_rule(items)
        fired = 0
        for key, text in items:
            with self.subTest(item=key):
                red, n, ids = out[key]
                self.assertIsNotNone(red)
                self.assertEqual(sorted(i for i in ids if i != RULE), sorted(alone[key][2]))
                if RULE in ids:
                    fired += 1
                else:                                   # gitleaks reports its findings in no fixed order
                    self.assertEqual((red, n, sorted(ids)), alone[key][:2] + (sorted(alone[key][2]),))
                for p in planted[key]:
                    self.assertNotIn(p, red)
        self.assertGreater(fired, 100)
        self.assert_nothing_staged()

    @with_gitleaks
    def test_in_a_sliced_item_each_password_is_redacted_once(self):
        """A 240 KB item of word lines staged as three slices, with a URL password inside the first slice, across
        the second slice's start (a long line with no blank, so that slice starts inside the URL's user:password@
        part, which only the first slice holds whole), in the first two slices' overlap, across the first slice's
        end, across byte 125,000 (where gitleaks would cut the item staged whole), across the second slice's end and
        inside the last slice, one of each of the eight shapes: each comes back redacted, counted once; without the
        rule every password survives."""
        base = word_lines(240000)
        overlap = 6 * X.LONGEST_BOUNDED_MATCH + 2
        self.assertEqual(max(X.SLICE_OVERLAP_MIN, 2 * X._window_bound(base) + 2), overlap)
        e0 = X.SLICE_BYTES                                      # the first slice's end (ASCII: bytes are characters)
        a1 = e0 - overlap                           # where the second slice starts, cut in a long line
        e1 = a1 + X.SLICE_BYTES
        shapes = iter(SHAPES)
        pws, places = [], []

        def plant(text, scheme_at, long_line=False):
            """The next shape's line written so that its :// starts at scheme_at."""
            _key, fmt = next(shapes)
            p = pw()
            line = fmt % p
            if long_line:                                       # no blank within 5,000 characters before scheme_at,
                line = line.replace(" ", ";")                   # and no run of RUN_CHARS: ";" is in neither
                lead = "\n" + ";" * (5000 - line.index("://"))
                line = lead + line[:-1] + ";" * 1000 + "\n"
            else:
                line = "\n" + line
            at = scheme_at - line.index("://")
            pws.append(p)
            places.append(scheme_at)
            return put(text, at, line)

        t = plant(base, 30000)
        t = plant(t, a1 - 5, long_line=True)
        t = plant(t, a1 + 3000)
        t = plant(t, e0 - 10)
        t = plant(t, 125000 - 10)
        t = plant(t, e1 - 10)
        t = plant(t, 230000)
        t = plant(t, 235000)
        self.assertEqual(len(t), 240000)
        plan = X._slice_plan(t)
        self.assertIsInstance(plan, list)
        self.assertEqual([(a, e) for a, e, _s, _p in plan], [(0, e0), (a1, e1), (plan[2][0], 240000)])
        self.assertTrue(e1 - overlap - X.SLICE_CUT_SEARCH <= plan[2][0] < 230000)
        for p, at in zip(pws, places):
            self.assertEqual(t[at:at + 3], "://")
            self.assertEqual(t[t.index(p, at) + len(p)], "@")
        self.assertTrue(places[1] < a1 < t.index(pws[1]))      # the second slice starts inside the part
        self.assertTrue(a1 < places[2] and t.index(pws[2]) + 30 < e0)
        self.assertTrue(places[3] < e0 < t.index(pws[3]) + 21 and places[5] < e1 < t.index(pws[5]) + 21)
        self.assertTrue(places[4] < 125000 < t.index(pws[4]) + 21)
        self.assertTrue(e1 < places[6])
        red, n, ids = X.scan_and_redact([("big", t)], self.staging)["big"]
        self.assertIsNotNone(red)
        for p in pws:
            self.assertNotIn(p, red)
        self.assertEqual((n, ids), (8, [RULE] * 8))
        self.assertEqual(red.count(MARK), 8)
        want = t
        for p in pws:
            want = redacted(want, p)
        self.assertEqual(red, want)
        red, n, ids = self.scan_without_the_rule([("big", t)])["big"]
        self.assertEqual((n, ids), (0, []))
        for p in pws:
            self.assertIn(p, red)
        self.assert_nothing_staged()

    def test_in_a_sliced_item_a_url_on_an_escaped_line_is_one_redaction(self):
        """A 260 KB item staged as slices, with a URL password between two escaped links on one line inside the first
        slice, in the first two slices' overlap and inside the last slice: each slice that holds a line drops the
        decoded copy, so each comes back as one redaction from the :// to the @, the host and links kept, counted
        once."""
        t = word_lines(260000)
        pws = []
        for at in (30000, X.SLICE_BYTES - X.SLICE_OVERLAP_MIN + 3000, 250000):
            p = pw()
            pws.append(p)
            t = put(t, at, "\nsee https://example.com/a%%20b then postgres://app:%s@db.example.com/app and "
                           "https://example.com/c%%20d ok\n" % p)
        self.assertEqual(len(t), 260000)
        plan = X._slice_plan(t)
        self.assertIsInstance(plan, list)
        self.assertTrue(plan[1][0] < t.index(pws[1]) and t.index(pws[1]) + 100 < plan[0][1])    # in the overlap
        red, n, ids = X.scan_and_redact([("big", t)], self.staging)["big"]
        want = t
        for p in pws:
            want = redacted(want, p)
        self.assertEqual((red, n, ids), (want, 3, [RULE] * 3))
        self.assert_nothing_staged()


if __name__ == "__main__":
    unittest.main()
