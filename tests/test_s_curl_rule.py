"""test_s_curl_rule.py: every curl -u or --user password is redacted, whatever word it starts with and whatever
comes after it, and a value that is a placeholder whole is stored as it is.

    scripts/run-tests.sh test_s_curl_rule

gitleaks 8.30.1's curl-auth-user takes a curl command up to its last -u or --user flag and matches its allowlist
regexes anywhere in that value (user:password, with its quotes when quoted): it lets through every password that
merely starts with x, test, pwd, token or pass or with a placeholder's form ($VAR, <word>, [word], $(...), {{...}}),
every password on a command whose last -u value is a placeholder or too plain to report, and the forms its regex
never takes. redact_rules' ls-curl-user takes each -u or --user flag on its own, with curl-auth-user's value forms
widened and its allowlist regexes anchored to the whole value (a user part of at most 19 characters where they took
any); redact._drop_twins drops an ls-curl-user finding inside a curl-auth-user one, so what curl-auth-user catches is
stored and counted as before.

TestTheRuleFromThePinnedConfig reads the default config from the gitleaks binary, whichever of the two the package runs:
ls-curl-user's entropy is curl-auth-user's and its flags are curl-auth-user's, each on its own, its keyword in every
match; wherever curl-auth-user's regex takes a value, ls-curl-user's takes the same one; its allowlist is curl-auth-user's, each
regex anchored, allowing no value the original doesn't; the original allows every password with an allowlisted start
and the anchored one none; curl-auth-header has no allowlist of its own (only the global one every rule has, which
the module's notes name), so it stays gitleaks' rule as it is; and the window bound holds a long ls-curl-user match.
TestTheFlagBound: _user_flag_bound answers as a plain search per flag does, is never shorter than a match the rule's
regex makes at a flag, and takes time that grows with the item. TestRender: the allowlist is rendered after the
rule's keywords, and an allowlist regex not anchored to the whole value is refused. TestCurlPasswords, with
gitleaks: invented passwords starting with x, test, pwd, token or pass (and gitleaks' other allowlisted words) come
back redacted in every form, in a short item, a multi-line command and a big item staged as slices (inside a
slice, across a slice's start and end, across byte 125,000 and in an overlap), each counted once; so do a password
before a later placeholder or plain -u value, a token in the user part, the forms curl-auth-user's regex never takes
and a password in an angle bracket's place; without ls-curl-user they come back as they were (the gap the rule
closes); placeholders come back unchanged; a password curl-auth-user reports too is stored and counted as without
ls-curl-user; and a header's Basic, Bearer or key credentials, whatever they start with, are redacted by
curl-auth-header. The classes that run or read gitleaks skip without it, as the other gitleaks tests do. The texts
are invented and the passwords random: never a real secret.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import base64
import os
import random
import re
import secrets
import shutil
import string
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-cr-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_curl_rule")

from hayfind import redact as X            # noqa: E402
from hayfind import redact_rules as R      # noqa: E402

import _scanners as SC                     # noqa: E402

REAL = SC.SCANNER.path                     # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
# Random passwords leave out l and L, so none can hold "false" or "null", which gitleaks' global allowlist lets
# through in any rule's secret: a test's password is then always reported.
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
HEX = "0123456789abcdef"
RULE = "ls-curl-user"
THEIRS = "curl-auth-user"                  # gitleaks' own
URL = "https://api.example.com/v1/items"
# The words curl-auth-user's allowlist takes for a placeholder password, the five shortest first: a password that
# starts with any of them gets through it. "****" only quoted: unquoted, curl-auth-user's regex takes no * at all.
STARTS = ("x", "test", "pwd", "token", "pass")
MORE_STARTS = ("xx", "password", "changeme", "changeit")
FORMS = ("-u admin:%s", "--user admin:%s", "--user=admin:%s", '-u "admin:%s"', "-u 'admin:%s'")
QUOTED = ('-u "admin:%s"', "-u 'admin:%s'")
# Values that are a placeholder whole: curl-auth-user allows them and ls-curl-user must too.
PLACEHOLDERS = ("admin:x", "admin:xxx", "admin:changeme", "admin:changeit", "admin:password", "admin:pass",
                "admin:pwd", "admin:test", "admin:token", "'admin:****'", '"admin:password"', "'admin:changeme'",
                "$USER:$PASS", '"$USER:$PASS"', "admin:${PASS}", "'<user>:<password>'", '"<user:password>"',
                "'admin:[password]'", "'$(cat u):$(cat p)'", "'{{user}}:{{pass}}'",
                '"${{ secrets.USER }}:${{ secrets.PASS }}"')
# More placeholders whole, in forms only ls-curl-user's regex takes: they stay as they are too.
MORE_PLACEHOLDERS = ("admin:****", "${USER}:${PASS}", "<user>:<password>", "'$USER:$PASS'", "you@example.com:x",
                     "YOUR_API_KEY:x", '"admin":"$PASS"', "admin:$1")
HEADER = "[[rules]]"
CONFIG_HEADER = b"# This file has been auto-generated. Do not edit manually."
WORDS = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud",
         "harbor", "meadow", "copper", "violet", "thunder", "basket", "lantern", "pebble", "willow")


def rnd(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def word_lines(size, seed=7):
    rng = random.Random(seed)
    out, n = [], 0
    while n < size:
        line = " ".join(rng.choice(WORDS) for _ in range(rng.randint(3, 30)))
        out.append(line)
        n += len(line) + 1
    return "\n".join(out)[:size]


def put(text, at, s):
    """text with s written over it from character `at` (same length)."""
    return text[:at] + s + text[at + len(s):]


def mkdtemp(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


def default_config():
    """The default config embedded in gitleaks, as text, or None."""
    with open(SC.GITLEAKS.path, "rb") as f:
        data = f.read()
    i = data.find(CONFIG_HEADER)
    if i < 0:
        return None
    j = i
    while j < len(data) and (32 <= data[j] < 127 or data[j] in (9, 10, 13)):
        j += 1
    return data[i:j].decode("ascii")


def default_block(rid):
    """The text of one rule's block in the default config, or None."""
    text = default_config()
    for block in (text or "").split("\n" + HEADER + "\n")[1:]:
        if re.search(r'^id = "%s"$' % re.escape(rid), block, re.M):
            return block
    return None


def own_rule():
    (rule,) = [r for r in R.RULES if r["id"] == RULE]
    return rule


def go(rx):
    """A Go RE2 regex as Python reads it for these tests: \\w and \\d are ASCII in Go, and \\z is \\Z."""
    return re.compile(rx.replace(r"\z", r"\Z"), re.ASCII)


def secret_of(m):
    """The secret gitleaks reports for a match of a rule without a secretGroup, its first group that isn't empty, and
    where it lies: (start, end, text)."""
    return next(((m.start(i), m.end(i), g) for i, g in enumerate(m.groups(), 1) if g), None)


class Staging(object):
    def setUp(self):
        self.staging = mkdtemp("hf-cr-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


def whole_file_findings(test, text):
    """gitleaks' findings in text staged whole, one file with the canary tail: [(start byte, end byte, rule)]."""
    work = tempfile.mkdtemp(prefix="scan-cr-", dir=str(test.staging))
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


def curl_lines(rng, n):
    """n invented curl commands with -u values of every form: bare, quoted, the parts quoted apart, = or blanks, users
    and passwords of all kinds of characters, several flags on a command, continuation lines."""
    users = ("admin", "al", "$USER", "${USER}", "<user>", "you@example.com", rnd(24, HEX), "{{u}}", "a.b-c")
    starts = ("", "x", "pass", "$", "<", "[", "Q", "7", "-", "{{", "****")
    chars = ALNUM + "$@.-{}+/=%,^~#!&;*:"
    forms = ("-u {u}:{p}", "--user {u}:{p}", "--user={u}:{p}", '-u "{u}:{p}"', "-u '{u}:{p}'", "-u{u}:{p}",
             '-u "{u}":"{p}"', "-u '{u}':'{p}'", "--user   {u}:{p}", "-u {u}:'{p}'")
    out = []
    for _ in range(n):
        parts = []
        for _k in range(rng.randint(1, 3)):
            p = rng.choice(starts) + "".join(rng.choice(chars) for _c in range(rng.choice((0, 2, 5, 20))))
            parts.append(rng.choice(forms).format(u=rng.choice(users), p=p))
        sep = rng.choice((" ", " \\\n  ", " -o out "))
        out.append("curl %s %s%s" % (URL, sep.join(parts), rng.choice(("\n", " -d '{}'\n", "", "\nok\n"))))
    return out


# ------------------------------------------------------------------ the rule and gitleaks' own


@unittest.skipUnless(SC.have(SC.GITLEAKS), "the original rule is gitleaks' own")
class TestTheRuleFromThePinnedConfig(Staging, unittest.TestCase):
    def setUp(self):
        super(TestTheRuleFromThePinnedConfig, self).setUp()
        with_gitleaks = SC.use(SC.GITLEAKS)
        with_gitleaks.start()
        self.addCleanup(with_gitleaks.stop)
        self.user = default_block("curl-auth-user")
        self.header = default_block("curl-auth-header")
        if self.user is None or self.header is None:
            self.skipTest("this gitleaks holds no default config this test can read")
        rx = re.search(r"^regex = '''(.*?)'''$", self.user, re.M).group(1)
        allow = re.search(r"^\[\[rules\.allowlists\]\]\nregexes = \[\n(.*?)\n\]", self.user, re.M | re.S)
        self.default_regex = rx
        self.default_allow = re.findall(r"^    '''(.*?)''',$", allow.group(1), re.M)

    def test_its_flags_and_entropy_are_curl_auth_users_and_its_keyword_is_in_every_match(self):
        """curl-auth-user's flags, = or blanks and value start where ls-curl-user's do, after its curl word and the
        lines before the last flag; ls-curl-user matches at each flag on its own, at a line's start or after a blank,
        with curl-auth-user's entropy. Its keyword, -u, is in both flags, so every match holds it and a slice runs
        the rule wherever the item would."""
        self.assertTrue(self.default_regex.startswith(r"\bcurl\b(?:.*|.*(?:[\r\n]{1,2}.*){1,5})[ \t\n\r]"
                                                      r"(?:-u|--user)(?:=|[ \t]{0,5})"))
        self.assertTrue(own_rule()["regex"].startswith(r"(?:(?m:^)|[ \t\r`])(?:-u|--user)(?:=|[ \t]*)"))
        self.assertEqual(re.search(r"^entropy = (\S+)$", self.user, re.M).group(1), "2")
        self.assertEqual(own_rule()["entropy"], 2)
        self.assertEqual(re.search(r"^keywords = \[(.*?)\]$", self.user, re.M).group(1), '"curl"')
        self.assertEqual(own_rule()["keywords"], ["-u"])
        self.assertTrue(all("-u" in flag for flag in ("-u", "--user")))
        self.assertIn(RULE, X.MEASURED_RULES)

    def test_it_takes_the_value_curl_auth_user_takes(self):
        """On 3,000 invented curl commands: every secret curl-auth-user's regex reports, ls-curl-user's reports too,
        the same text at the same place."""
        theirs, mine = go(self.default_regex), go(own_rule()["regex"])
        rng = random.Random(41)
        seen = 0
        for text in curl_lines(rng, 3000):
            got = set(secret_of(m) for m in mine.finditer(text))
            for m in theirs.finditer(text):
                seen += 1
                self.assertIn(secret_of(m), got, text)
        self.assertGreater(seen, 1000)

    def test_its_allowlist_is_the_originals_anchored(self):
        """Six regexes in curl-auth-user's allowlist; ls-curl-user's seven are them in order, the second's two
        alternatives apart, each anchored to the whole secret: on every value below each allows, the original it
        comes from allows it too, so ls-curl-user reports all curl-auth-user does. Every one of the seven allows
        some placeholder, and every placeholder is allowed."""
        self.assertEqual(len(self.default_allow), 6)
        ours = own_rule()["allowlist"]
        self.assertEqual(len(ours), 7)
        source = (0, 1, 1, 2, 3, 4, 5)
        theirs = [go(r) for r in self.default_allow]
        mine = [go(r) for r in ours]
        for rx in ours:
            self.assertTrue(R._anchored(rx), rx)
        values = set(PLACEHOLDERS + MORE_PLACEHOLDERS)
        for p in PLACEHOLDERS + MORE_PLACEHOLDERS:
            values.update([p + rnd(12), p[:-1] + rnd(12) + p[-1:], "'" + p + "'", '"' + p + '"', rnd(20) + p])
        values.update("admin:%s%s" % (s, rnd(16)) for s in STARTS + MORE_STARTS)
        values.update("%s:%s" % (rnd(6), rnd(18)) for _ in range(50))
        values.update("%s:%s" % (rnd(n, HEX), s) for n in (19, 20, 32) for s in ("x", "password", "$PASS"))
        values.update(("'admin:$7!%s'" % rnd(12), "'admin:[pw]%s'" % rnd(12), "'<user>:<p>%s'" % rnd(12),
                       "'$(cat u):$(cat p)%s'" % rnd(12), "'{{u}}:{{p}}%s'" % rnd(12), "admin:$PASS-%s" % rnd(12),
                       "'<user>:%s>'" % rnd(12), "admin:$Q%s" % rnd(12), '":password"', '"svc bot:token"'))
        used = set()
        for v in sorted(values):
            for k, rx in enumerate(mine):
                if rx.search(v):
                    used.add(k)
                    self.assertTrue(theirs[source[k]].search(v), (k, v))
        self.assertEqual(used, set(range(7)))
        for p in PLACEHOLDERS + MORE_PLACEHOLDERS:
            self.assertTrue(any(rx.search(p) for rx in mine), p)

    def test_the_original_lets_an_allowlisted_start_through_and_the_anchored_one_doesnt(self):
        """The flaw itself, on the regexes alone: a password that merely starts with an allowlisted word or a
        placeholder's form, one that ends like an angle-bracket placeholder, and a token in the user part are
        allowed by curl-auth-user's allowlist and by none of ls-curl-user's."""
        theirs = [go(r) for r in self.default_allow]
        mine = [go(r) for r in own_rule()["allowlist"]]
        values = ["admin:%s%s" % (s, rnd(20)) for s in STARTS + MORE_STARTS]
        values += ["'admin:****%s'" % rnd(20), '"admin:x%s"' % rnd(20), "'admin:$7!%s'" % rnd(20),
                   "'admin:[pw]%s'" % rnd(20), "'<user>:<p>%s'" % rnd(20), "'$(cat u):$(cat p)%s'" % rnd(20),
                   "'{{u}}:{{p}}%s'" % rnd(20), "admin:$PASS-%s" % rnd(20), "'<user>:%s>'" % rnd(20),
                   '"<api>:%s>"' % rnd(20), "'admin:$Q%s'" % rnd(20), "%s:x" % rnd(32, HEX),
                   "%s:password" % rnd(32, HEX), '"%s:x"' % rnd(32, HEX), "%s:$PASS" % rnd(20, HEX)]
        for v in values:
            with self.subTest(value=v[:12]):
                self.assertTrue(any(rx.search(v) for rx in theirs))
                self.assertFalse(any(rx.search(v) for rx in mine))

    def test_curl_auth_header_has_no_allowlist_of_its_own(self):
        """curl-auth-header carries no [[rules.allowlists]] in 8.30.1, only the global allowlist every rule has, so
        nothing of its own lets a header's credentials through by their start: it stays gitleaks' rule as it is
        (TestCurlPasswords redacts its values whatever they start with)."""
        self.assertIn("curl", self.header)
        self.assertNotIn("allowlist", self.header)
        self.assertNotIn("stopwords", self.header)
        self.assertEqual([r["id"] for r in R.RULES if "allowlist" in r],
                         [RULE, "ls-url-userinfo", "ls-url-user-token"])

    def test_the_global_allowlist_is_the_one_the_module_names(self):
        """The global allowlist every rule has, ls-curl-user included, holds (?i)^true|false|null$, which is
        anchored at its ends only, and the stopword a to z: redact_rules' notes say what they let through."""
        text = default_config()
        allow = text[text.index("\n[allowlist]\n"):text.index("\n" + HEADER + "\n")]
        self.assertIn("'''(?i)^true|false|null$'''", allow)
        self.assertIn('"%s"' % string.ascii_lowercase, allow)
        self.assertIn("(?i)^true|false|null$", R.__doc__)
        self.assertIn("alphabet a to z", R.__doc__.replace("\n", " "))

    def test_the_window_bound_holds_a_long_match(self):
        """A curl command over several lines whose quoted password starts with x and runs over two lines: only
        ls-curl-user reports it (curl-auth-user allows it), as one finding longer than any rule with a bound can
        make, and within _window_bound, so slicing holds it whole."""
        text = ("curl %s \\\n" % URL + ("  -X POST %s \\\n" % ("z" * 900)) * 4
                + "  -u 'alice:x%s\n%s'\n" % (rnd(3000), rnd(3000)))
        self.assertLess(len(text.encode("utf-8")) + 43, X.FRAGMENT_MIN_BYTES)
        found = whole_file_findings(self, text)
        self.assertEqual([r for _s, _e, r in found], [RULE])
        (s, e, _r), = found
        self.assertGreater(e - s, X.LONGEST_BOUNDED_MATCH)
        self.assertLessEqual(e - s, X._user_flag_bound(text))
        self.assertLessEqual(e - s, X._window_bound(text))
        self.assert_nothing_staged()


# ------------------------------------------------------------------ the bound


def plain_flag_bound(t):
    """_user_flag_bound as a plain search per flag: what the linear one must give."""
    best = 0
    for m in re.finditer(r"(?:(?m:^)|[ \t\r`])(?:-u|--user)", t):
        fe, ends = m.end(), []
        vs = fe
        while vs < len(t) and t[vs] in " \t":
            vs += 1
        for v in [vs] + ([fe + 1] if t[fe:fe + 1] == "=" else []):
            if v >= len(t):
                continue
            ps = -1
            if t[v] in "\"'":
                j = t.find(t[v], v + 1)
                if j < 0:
                    continue
                ends.append(j + 1)
                if t[j + 1:j + 2] == ":":
                    ps = j + 2
            else:
                u = v
                while u < len(t) and t[u] not in "\t\n\f\r '\"`:":
                    u += 1
                if t[u:u + 1] == ":":
                    ps = u + 1
            if 0 <= ps < len(t):
                if t[ps] in "\"'":
                    j = t.find(t[ps], ps + 1)
                    if j >= 0:
                        ends.append(j + 1)
                else:
                    q = ps
                    while q < len(t) and t[q] not in "\t\n\f\r '\"`":
                        q += 1
                    if q > ps:
                        ends.append(q)
        if ends:
            best = max(best, len(t[m.start():max(ends)].encode("utf-8")))
    return best


class TestTheFlagBound(unittest.TestCase):
    PIECES = (" -u ", " --user", "-u", "=", '"', "'", ":", "\n", "\r\n", "\t", " ", "admin", "x", "curl ", "$",
              "{", "}", "\\", ";", "`", chr(0xE9), chr(0x2192), chr(0x1D400), "\f", "\v", "@", "/", "  ", "-")

    def texts(self, seed, n):
        rng = random.Random(seed)
        for _ in range(n):
            yield "".join(rng.choice(self.PIECES + (rnd(rng.randint(1, 30)),)) for _k in range(rng.randint(1, 80)))

    def test_it_answers_as_a_search_per_flag(self):
        for t in self.texts(17, 4000):
            self.assertEqual(X._user_flag_bound(t), plain_flag_bound(t), t)

    def test_no_match_of_the_rule_at_a_flag_is_longer(self):
        """The rule's regex, run by Python (its classes written out, so it reads them as Go does) at every place a
        match can start: never longer than the bound."""
        rx = re.compile(own_rule()["regex"])
        n = 0
        for t in list(self.texts(23, 3000)) + curl_lines(random.Random(5), 1000):
            w = X._user_flag_bound(t)
            for i in range(len(t)):
                if not (t[i] in " \t\r`" or i == 0 or t[i - 1] == "\n"):
                    continue
                m = rx.match(t, i)
                if m:
                    n += 1
                    self.assertLessEqual(len(t[m.start():m.end()].encode("utf-8")), w, (t, i))
        self.assertGreater(n, 1000)

    def test_the_window_bound_holds_a_far_quoted_value(self):
        """A -u flag with no curl word before it, its quoted value running 40,000 bytes on: the window bound holds
        it, so the item is withheld rather than sliced across it."""
        t = word_lines(150000)
        t = put(t, 50000, " -u 'alice:p")
        t = put(t, 90000, "'")
        self.assertGreaterEqual(X._window_bound(t), 40000)
        self.assertIs(X._slice_plan(t), X.UNSLICEABLE)

    def test_the_bound_takes_time_that_grows_with_the_item(self):
        """A megabyte on one line of ` -u `, of ` -u a:b`, of ` -u "a:` and of ` --user=` : _slice_plan reads
        each in under two seconds."""
        for unit in (" -u ", " -u a:b", ' -u "a:', " --user=", " -u 'x':"):
            with self.subTest(unit=unit):
                text = (unit * (1000000 // len(unit) + 1))[:1000000]
                start = time.monotonic()
                X._slice_plan(text)
                self.assertLess(time.monotonic() - start, 2.0)


class TestRender(unittest.TestCase):
    def test_the_allowlist_follows_the_rules_keywords(self):
        toml = R.render_toml()
        block = toml.split("id = '''%s'''" % RULE, 1)[1].split(HEADER, 1)[0]
        lines = block.strip("\n").split("\n")
        self.assertEqual(lines[3:5], ["keywords = ['''-u''']", "[[rules.allowlists]]"])
        self.assertEqual(lines[5], "regexes = [%s]" % ", ".join("'''%s'''" % r for r in own_rule()["allowlist"]))
        self.assertEqual(lines[6:], [])
        self.assertEqual(toml.count("[[rules.allowlists]]"), 3)

    def test_an_allowlist_not_anchored_whole_is_refused(self):
        for rx in ("admin:x", "^admin:x", "admin:x$", "^true|false|null$", "(?i)^true$", "^admin:x\\$", "(?m)^a$",
                   "^(?im:a)$", "^a(?s:b)|c$"):
            with self.subTest(rx=rx):
                self.assertFalse(R._anchored(rx))
                bad = dict(own_rule(), id="ls-test-bad", allowlist=[rx])
                with mock.patch.object(R, "RULES", R.RULES + [bad]):
                    with self.assertRaises(ValueError):
                        R.render_toml()
        for rx in ("^(a|b$", "^[ab$"):                         # not even well-formed: not anchored either
            self.assertFalse(R._anchored(rx), rx)
        for rx in ("^a$", "^(?:a|b)$", "^[|]$", "^[^]|]+$", "^a\\\\$", "^$"):
            with self.subTest(rx=rx):
                self.assertTrue(R._anchored(rx))

    def test_an_allowlist_regex_go_cant_compile_is_refused(self):
        bad = dict(own_rule(), id="ls-test-bad", allowlist=["^a(?=b)$"])
        with mock.patch.object(R, "RULES", R.RULES + [bad]):
            with self.assertRaises(ValueError):
                R.render_toml()


# ------------------------------------------------------------------ through the scan


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestCurlPasswords(Staging, unittest.TestCase):
    def assert_redacted_once(self, got, text, pw, rules=(RULE,)):
        red, n, ids = got
        self.assertIsNotNone(red, "withheld, not redacted")
        self.assertNotIn(pw, red)
        self.assertEqual((n, sorted(ids)), (1, sorted(rules)))
        self.assertEqual(red.count("[redacted: "), 1)
        self.assertIn("[redacted: %s]" % "+".join(sorted(rules)), red)
        self.assertNotEqual(red, text)

    def scan_without_the_rule(self, items):
        without = [r for r in R.RULES if r["id"] != RULE]
        with mock.patch.object(R, "RULES", without):
            return X.scan_and_redact(items, self.staging)

    def test_a_password_starting_with_an_allowlisted_word_is_redacted(self):
        """Every start, every form: one redaction by ls-curl-user alone (curl-auth-user's allowlist lets each
        through), the password gone, the line before the command and the command up to its flag kept."""
        items, pws = [], {}
        for start in STARTS + MORE_STARTS + ("****",):
            for form in (QUOTED if start == "****" else FORMS):
                for i in range(2):
                    pw = start + rnd(20)
                    key = "%s|%s|%d" % (start, form, i)
                    items.append((key, "notes on the api\ncurl %s %s\n" % (URL, form % pw)))
                    pws[key] = pw
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            with self.subTest(item=key):
                self.assert_redacted_once(out[key], text, pws[key])
                self.assertTrue(out[key][0].startswith("notes on the api\ncurl %s" % URL))
        self.assert_nothing_staged()

    def test_without_the_rule_those_passwords_are_stored_as_they_are(self):
        """The gap the rule closes: with gitleaks' defaults alone, every one of the five starts comes back
        unredacted."""
        items = [("%s|%s" % (s, f), "curl %s %s\n" % (URL, f % (s + rnd(20)))) for s in STARTS for f in FORMS]
        out = self.scan_without_the_rule(items)
        for key, text in items:
            self.assertEqual(out[key], (text, 0, []), key)
        self.assert_nothing_staged()

    def test_a_placeholder_whole_is_stored_as_it_is(self):
        items = [("p%d" % i, "curl %s -u %s\n" % (URL, p)) for i, p in enumerate(PLACEHOLDERS + MORE_PLACEHOLDERS)]
        items += [("star", "curl %s -u admin:****\n" % URL), ("user", "curl %s --user=admin:x\n" % URL),
                  ("long", "curl %s --user admin:password -d '{}'\n" % URL),
                  ("plain", "docker run -u 1000:1000 image\nsudo -u www:www true\n"),
                  ("inline", "Run `curl %s -u admin:password` or pass `-u $USER:$TOKEN`.\n" % URL)]
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            self.assertEqual(out[key], (text, 0, []), (key, text))
        self.assert_nothing_staged()

    def test_a_password_curl_auth_user_reports_is_stored_and_counted_as_without_the_rule(self):
        """curl-auth-user and ls-curl-user both report these; the ls-curl-user finding lies inside curl-auth-user's
        and is dropped: one redaction under curl-auth-user alone, the text exactly what gitleaks' defaults alone
        give, on one line, over several, and with two passwords on one command."""
        items, pws = [], {}
        for start in ("Q", "7", "X", "a"):
            for form in FORMS:
                pw = start + rnd(20)
                key = "%s|%s" % (start, form)
                items.append((key, "curl %s %s\n" % (URL, form % pw)))
                pws[key] = [pw]
        a, b = "Q" + rnd(20), "Q" + rnd(20)
        items.append(("multi", "curl %s \\\n  -X POST \\\n  -u admin:%s\nok\n" % (URL, a)))
        pws["multi"] = [a]
        items.append(("two", "curl %s -u admin:%s -o out --user bob:%s\n" % (URL, a, b)))
        pws["two"] = [a, b]
        out = X.scan_and_redact(items, self.staging)
        alone = self.scan_without_the_rule(items)
        for key, text in items:
            with self.subTest(item=key):
                self.assertEqual(out[key], alone[key])
                red, n, ids = out[key]
                self.assertEqual((n, ids), (1, ["curl-auth-user"]))
                for pw in pws[key]:
                    self.assertNotIn(pw, red)
        self.assert_nothing_staged()

    def test_a_later_placeholder_or_plain_value_hides_no_password(self):
        """curl-auth-user takes a command up to its last -u value, and drops the whole match when that value is a
        placeholder or too plain: a password before it, on the same line or within its five lines, went with it.
        ls-curl-user reports it, and the later value is kept."""
        cases = {
            "same-line": ("curl %s -u admin:%%s -o out.txt --user admin:x\n" % URL, "--user admin:x"),
            "next-curl": ("curl %s \\\n  -u admin:%%s\ncurl %s \\\n  -u $USER:$PASS\n" % (URL, URL), "-u $USER:$PASS"),
            "blank-line": ("curl %s \\\n  -u admin:%%s\n\ncurl %s \\\n  -u admin:x\n" % (URL, URL), "-u admin:x"),
            "plain-after": ("curl %s \\\n  -u admin:%%s\nsudo -u www:www true\n" % URL, "sudo -u www:www true"),
            "x-then-placeholder": ("curl %s -u admin:x%%s\ncurl %s -u admin:changeme\n" % (URL, URL),
                                   "-u admin:changeme"),
        }
        items, pws = [], {}
        for key, (fmt, _kept) in sorted(cases.items()):
            pws[key] = "Q" + rnd(20)
            items.append((key, fmt % pws[key]))
        out = X.scan_and_redact(items, self.staging)
        alone = self.scan_without_the_rule(items)
        for key, text in items:
            with self.subTest(item=key):
                self.assertIn(pws[key], alone[key][0])                    # gitleaks' defaults alone store it
                self.assert_redacted_once(out[key], text, pws[key])
                self.assertIn(cases[key][1], out[key][0])
        self.assert_nothing_staged()

    def test_a_token_in_the_user_part_is_redacted(self):
        """An API token given as the user, with a placeholder password (the convention some APIs use): a user part
        of 20 characters or more is never a placeholder's."""
        items, toks = [], {}
        for i, form in enumerate(("-u %s:x", "--user %s:password", '-u "%s:x"', "-u %s:$PASS", "-u %s:x-oauth-basic",
                                  "-u '%s:changeme'")):
            tok = rnd(rnd_len(i), HEX)
            items.append(("t%d" % i, "curl %s %s\n" % (URL, form % tok)))
            toks["t%d" % i] = tok
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            with self.subTest(item=key):
                self.assert_redacted_once(out[key], text, toks[key])
        self.assert_nothing_staged()

    def test_the_forms_curl_auth_users_regex_never_takes(self):
        """A ${USER} user, a password with any character a shell word holds, six blanks after the flag, a quoted
        user of two characters, CURL in capitals, a value a semicolon or quote follows, a -u more than five
        lines after its curl word, no user at all, a colon in the password, and a quoted value with text glued after
        it: each redacted by ls-curl-user alone, which gitleaks' defaults alone store as it is."""
        forms = ["curl %s -u ${USER}:%%s\n" % URL, "curl %s -u      admin:%%s\n" % URL, "curl %s -u 'ab:%%s'\n" % URL,
                 "CURL %s -u admin:%%s\n" % URL, "curl %s -u admin:%%s; echo done\n" % URL,
                 'os.system("curl %s -u admin:%%s")\n' % URL,
                 "curl %s \\\n" % URL + "  -d x \\\n" * 6 + "  -u admin:%s\n", "curl %s -u :%%s\n" % URL,
                 'curl %s -u "admin:%%s"x\n' % URL, "Run `curl %s -u admin:%%s` first.\n" % URL,
                 "Pass `-u admin:%s` to it.\n"]
        forms += ["curl %s -u admin:Q%%s%sQ\n" % (URL, ch.replace("%", "%%")) for ch in "!#%&*+/=,;^~:"]
        items, pws = [], {}
        for i, form in enumerate(forms):
            pws["f%d" % i] = "Q" + rnd(20)
            items.append(("f%d" % i, form % pws["f%d" % i]))
        out = X.scan_and_redact(items, self.staging)
        alone = self.scan_without_the_rule(items)
        for key, text in items:
            with self.subTest(item=key, text=text):
                self.assertIn(pws[key], alone[key][0])
                self.assert_redacted_once(out[key], text, pws[key])
        self.assert_nothing_staged()

    def test_a_password_where_an_angle_bracket_placeholder_ends_is_redacted(self):
        """<user>:<password> and <user:password> are placeholders; a value whose user part is in angle brackets and
        whose password merely ends with > isn't."""
        items, pws = [], {}
        for i, form in enumerate(("-u '<user>:%s>'", '-u "<admin>":"%s>"', "-u '<user>':'%s>'", '-u "<api>:%s>"',
                                  "-u <user>:%s>")):
            pws["a%d" % i] = "Q" + rnd(20) + "7"             # a digit: gitleaks' own rule wants one
            items.append(("a%d" % i, "curl %s %s\n" % (URL, form % pws["a%d" % i])))
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            with self.subTest(item=key):         # in quotes, gitleaks' own rule takes them on the second reading
                self.assert_redacted_once(out[key], text, pws[key], (RULE,) if key == "a4" else (THEIRS, RULE))
        self.assert_nothing_staged()

    def test_a_backslash_right_after_the_password(self):
        """At the end of a line: gitleaks' own rule takes it on the second reading, ours on the first, once in all."""
        pw = "Q" + rnd(20) + "7"
        text = "curl %s -u admin:%s\\\n  -X POST\n" % (URL, pw)
        self.assert_redacted_once(X.scan_and_redact([("b", text)], self.staging)["b"], text, pw, (THEIRS, RULE))
        self.assert_nothing_staged()

    def test_a_multi_line_command(self):
        pws = [s + rnd(20) for s in STARTS]
        items = [("m%d" % i, "curl %s \\\n  -H 'Accept: application/json' \\\n  -X POST \\\n  -u admin:%s\nok\n"
                  % (URL, pw)) for i, pw in enumerate(pws)]
        out = X.scan_and_redact(items, self.staging)
        for (key, text), pw in zip(items, pws):
            self.assert_redacted_once(out[key], text, pw)
            self.assertTrue(out[key][0].endswith("\nok\n"))
        self.assert_nothing_staged()

    def test_a_headers_credentials_are_redacted_whatever_they_start_with(self):
        """curl-auth-header, gitleaks' rule as it is: Basic credentials (encoded or written as they start), a
        bearer token and an API key header, each starting with an allowlisted word of curl-auth-user's."""
        b64 = string.ascii_letters + string.digits
        items, vals = [], {}
        for start in STARTS:
            for kind, line in (
                    ("basic", '-H "Authorization: Basic %s"'),
                    ("encoded", "-H 'Authorization: Basic %s'"),
                    ("bearer", '--header "Authorization: Bearer %s"'),
                    ("key", "-H 'X-Api-Key: %s'")):
                if kind == "encoded":
                    val = base64.b64encode(("admin:%s%s" % (start, rnd(16))).encode("ascii")).decode("ascii")
                else:
                    val = start + rnd(24, b64.replace("l", "").replace("L", ""))
                key = "%s|%s" % (start, kind)
                items.append((key, "curl %s %s\n" % (URL, line % val)))
                vals[key] = val
        out = X.scan_and_redact(items, self.staging)
        for key, text in items:
            with self.subTest(item=key):
                red, n, ids = out[key]
                self.assertIsNotNone(red)
                self.assertNotIn(vals[key], red)
                self.assertEqual(n, 1)
                self.assertIn("curl-auth-header", ids)
                self.assertNotIn(RULE, ids)
        self.assert_nothing_staged()

    def test_in_a_sliced_item_each_password_is_redacted_once(self):
        """A 240 KB item of word lines staged as three slices: a header's credentials first, then passwords with
        allowlisted starts inside the first slice, in a multi-line command across the second slice's start (whose
        curl word only the first slice holds), wholly in the first two slices' overlap, across the first slice's end,
        across byte 125,000 (where gitleaks would cut the item staged whole), across the second slice's end and inside
        the last slice. Each comes back redacted, counted once; without ls-curl-user every password survives. Every
        -u value is unquoted and the only quotes come first: _curl_bound runs a -u flag's possible quoted value on to
        the next quote after it, so a quote further on would make the overlap too long for any slice."""
        base = word_lines(240000)
        overlap = 6 * X.LONGEST_BOUNDED_MATCH + 2
        self.assertEqual(max(X.SLICE_OVERLAP_MIN, 2 * X._window_bound(base) + 2), overlap)
        e0 = X.SLICE_BYTES                                      # the first slice's end (ASCII: bytes are characters)
        a1 = e0 - overlap                           # where the second slice is made to start
        e1 = a1 + X.SLICE_BYTES
        starts = iter(STARTS * 2)
        pws, places = [], []

        def line_at(text, pw_at, flag):
            pw = next(starts) + rnd(20)
            pre = "\ncurl %s %s" % (URL, flag)
            pws.append(pw)
            places.append(pw_at)
            return put(text, pw_at - len(pre), pre + pw + "\n")

        hdr = "x" + rnd(30)
        t = put(base, 10000, '\ncurl %s -H "Authorization: Bearer %s"\n' % (URL, hdr))
        t = line_at(t, 30000, "-u admin:")
        lead = "\ncurl %s \\\n" % URL                           # its "  -u" line starts at a1
        pw = next(starts) + rnd(20)
        t = put(t, a1 - len(lead), lead + "  -u admin:%s\n" % pw)
        pws.append(pw)
        places.append(a1 + len("  -u admin:"))
        t = line_at(t, a1 + 3000, "--user admin:")
        t = line_at(t, e0 - 10, "-u admin:")
        t = line_at(t, 125000 - 10, "--user=admin:")
        t = line_at(t, e1 - 10, "-u admin:")
        t = line_at(t, 230000, "--user admin:")
        self.assertEqual(len(t), 240000)
        plan = X._slice_plan(t)
        self.assertIsInstance(plan, list)
        self.assertEqual([(a, e) for a, e, _s, _p in plan], [(0, e0), (a1, e1), (plan[2][0], 240000)])
        self.assertTrue(e1 - overlap - X.SLICE_CUT_SEARCH <= plan[2][0] < 230000)
        for pw, at in zip(pws, places):
            self.assertEqual(t[at:at + len(pw)], pw)
        self.assertTrue(places[0] + 30 < a1)                    # the first slice's alone
        self.assertEqual(t[a1 - 1:a1 + 4], "\n  -u")            # the second slice starts at its -u line
        self.assertTrue(a1 < places[2] and places[2] + 30 < e0)  # in both
        self.assertTrue(places[3] < e0 < places[3] + 20 and places[5] < e1 < places[5] + 20)
        self.assertTrue(places[4] < 125000 < places[4] + 20)
        self.assertTrue(e1 < places[6])                         # the last slice's alone
        out = X.scan_and_redact([("big", t)], self.staging)
        red, n, ids = out["big"]
        self.assertIsNotNone(red)
        for pw in pws:
            self.assertNotIn(pw, red)
        self.assertNotIn(hdr, red)
        self.assertEqual(n, 8)
        self.assertEqual(ids.count(RULE), 7)
        self.assertEqual(red.count("[redacted: %s]" % RULE), 7)
        self.assertIn("curl-auth-header", ids)
        red, n, ids = self.scan_without_the_rule([("big", t)])["big"]
        self.assertEqual(n, 1)
        self.assertIn("curl-auth-header", ids)
        self.assertNotIn(RULE, ids)
        for pw in pws:
            self.assertIn(pw, red)
        self.assert_nothing_staged()

    def test_in_a_sliced_item_a_later_value_hides_no_password(self):
        """A 240 KB item staged as three slices, with a password before a later placeholder or plain value across the
        first slice's end, across byte 125,000 and across the second slice's end, and a -u value given to another tool
        with no curl word within 2,000 bytes: each password comes back redacted, counted once, the later values kept;
        gitleaks' defaults alone store every one of them."""
        base = word_lines(240000)
        (_a0, e0, _s, _p), (a1, e1, _s, _p), _last = X._slice_plan(base)
        pws = []
        t = base
        for at, pre, tail in ((e0 - 10, "\ncurl %s -u admin:" % URL, " -o out --user admin:x"),
                              (125000 - 10, "\ncurl %s \\\n  -u admin:" % URL, "\ncurl %s \\\n  -u $USER:$PASS" % URL),
                              (e1 - 10, "\ncurl %s \\\n  -u admin:" % URL, "\nsudo -u www:www true")):
            pw = "Q" + rnd(20)
            t = put(t, at - len(pre), pre + pw + tail + "\n")
            pws.append(pw)
        pw = "Q" + rnd(20)
        t = put(t, 235000, "\ndocker run -u svc:%s image\n" % pw)
        pws.append(pw)
        self.assertEqual(len(t), 240000)
        self.assertNotIn("curl", t[235000 - 2000:235100])
        plan = X._slice_plan(t)
        self.assertEqual([(a, e) for a, e, _s, _p in plan][:2], [(0, e0), (a1, e1)])
        self.assertEqual(len(plan), 3)
        self.assertTrue(a1 < 125000 - 10 and 125000 + 30 < e1 and e0 < e1 < plan[2][1])
        red, n, ids = X.scan_and_redact([("big", t)], self.staging)["big"]
        self.assertIsNotNone(red)
        for pw in pws:
            self.assertNotIn(pw, red)
        self.assertEqual((n, ids), (4, [RULE] * 4))
        for kept in ("--user admin:x", "-u $USER:$PASS", "sudo -u www:www true"):
            self.assertIn(kept, red)
        red, n, ids = self.scan_without_the_rule([("big", t)])["big"]
        for pw in pws:
            self.assertIn(pw, red)
        self.assert_nothing_staged()


def rnd_len(i):
    """The token lengths the user-part test cycles through: 20 (the shortest reported), 32 and 40."""
    return (20, 32, 40)[i % 3]


if __name__ == "__main__":
    unittest.main()
