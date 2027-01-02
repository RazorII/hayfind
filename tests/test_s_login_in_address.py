"""test_s_login_in_address.py: of an address with a login only the login is redacted, or all of it, never a piece.

    scripts/run-tests.sh test_s_login_in_address

Two of Betterleaks' rules report the whole address of a database or a server (redact.LOGIN_RULES). What stays of it is
the scheme, the host, the path and the query, as with ls-url-userinfo, where it is certain which @ ends the password;
else the address goes as far as a piece of the password can stand. Passwords are invented, of capitals only, so that one
letter left of them shows. stdlib only.
"""
from __future__ import annotations

import collections
import math
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("test_s_login_in_address")

import _scanners as SC          # noqa: E402
from _removal_checks import Base, yes          # noqa: E402
from hayfind import common as C, redact as X          # noqa: E402

URI, OWN, MONGO = "generic-credential-uri", "ls-url-userinfo", "mongodb-connection-string"
E_ACUTE = chr(0xe9)
QUERY_KEY = "kettle7" + "blue4rose" + "9lamp2"
# (what stands before the login, the login, what follows it, the rule). `%s` is a random piece of a password.
CUT = (("postgresql", "mira:secret", "h1.net/shop", URI),
       ("postgresql", "mira:%s#%s", "h1.net/shop", URI),
       ("https", "mir" + E_ACUTE + ":secret", "h1.net/shop", URI),
       ("postgresql", "mir%%C3%%A9:%s%%23%s", "h1.net/shop%%20b", OWN),
       ("postgresql", "mira:%s%%40%s", "h1.net/shop", OWN),
       ("postgresql", "mira:%s%%2F%s", "h1.net/a and%%20more", OWN),
       ("q%%20r postgresql", "mira:secret", "h1.net/shop%%20b", URI),
       ("postgresql", "mira:%s@%s", "h1.net/shop", OWN),
       ("postgresql", "mira:%s@%s#%s", "h1.net/shop", OWN),
       ("postgresql", "mira:%s@%s?%s", "h1.net/shop", OWN),
       ("redis", ":%s#%s", "h1.net:6379/0", URI),
       ("redis", ":secret", "[::1]:6379/0", None),
       ("redis", ":%s%s", "[fe80::1]:6379/0", OWN),
       ("amqp", "mira:%s#%s", "h1:5672,h2:5672/x", URI),
       ("mongodb", "mira:%s%s", "h1:27017,h2:27017/x?w=1", None),
       ("mongodb", "mira:secret", "h1:27017,h2:27017/x?w=1", None),
       ("mongodb+srv", "mira:%s#%s", "h1.net/x", None),
       ('{"a": "redis', "mira:%s#%s", 'h1.net", "b": "me@example.net"}', URI))
# Addresses where the password's end can't be told: how each may begin and end in the stored text.
WHOLE = (("postgresql://mira:ro@%s#%s@h1.net/shop", "", "h1.net/shop"),
         ("postgresql://mira:ro@%s?%s@h1.net/shop", "", ""),
         ("postgresql%%3A%%2F%%2Fmira%%3Asecret%%40h1.net%%2Fdb", "", ""),
         ("postgresql://mira:secret@h1.net/a?next=https://rose:1234@h2.net/", "", ""),
         ("postgresql://mira:secret@h1.net/a?to=rose%%40h2.net", "", ""),
         ("postgresql://mira:%s%%23%s@h1.net/a?to=rose%%40h2.net", "", ""),
         ("mysql%%3A%%2F%%2Frose%%3Asecret%%40h2.net/b%%20postgresql://mira:%s%%23%s@h1.net/a", "", ""))


def piece():
    """Six different letters, so that it is always random enough for ls-url-userinfo."""
    return "".join(secrets.SystemRandom().sample("BCDFGHJKMNPQRSTVWXZ", 6))


def key(make):
    """What make() gives, once it is random enough: ls-url-user-token wants an entropy over 3.5, measured with the sign
    after the key, and about one random key in eighty has less."""
    while True:
        k = make()
        size = len(k) + 1
        if -sum(n / size * math.log2(n / size) for n in collections.Counter(k + "@").values()) > 3.5:
            return k


def letters_and_digits():
    return "".join(secrets.choice("BCDFGHJKMNPQRSTVWXZ") + secrets.choice("23456789") for _ in range(12))


def filled(form):
    n = form.replace("%%", "").count("%s")
    ps = [piece() for _ in range(n)]
    return form % tuple(ps)


@unittest.skipUnless(SC.have(SC.BETTERLEAKS), "needs Betterleaks")
class Addresses(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="hf-login-")
        self.addCleanup(shutil.rmtree, self.d, True)
        scanner = SC.use(SC.BETTERLEAKS)
        scanner.start()
        self.addCleanup(scanner.stop)

    def test_only_the_login_goes(self):
        items, want = [], {}
        for i, (scheme, login, rest, rule) in enumerate(CUT):
            scheme, rest = scheme % (), rest % ()
            items.append((i, "the db is %s://%s@%s now\n" % (scheme, filled(login), rest)))
            want[i] = ("the db is %s" % scheme, "%s now\n" % rest, rule)
        out = X.scan_and_redact(items, self.d)
        for i, text in items:
            head, tail, rule = want[i]
            with self.subTest(text=text):
                got, n, rules = out[i]
                self.assertEqual((n, len(rules)), (1, 1), (got, rules))
                self.assertEqual(got, "%s[redacted: %s]%s" % (head, rules[0], tail))
                self.assertIn(rules[0], (rule,) if rule else (URI, OWN, MONGO))

    def test_all_of_it_goes_where_the_end_of_the_password_cant_be_told(self):
        items = [(i, "the db is %s now\n" % filled(form)) for i, (form, _a, _z) in enumerate(WHOLE)]
        out = X.scan_and_redact(items, self.d)
        for i, text in items:
            with self.subTest(text=text):
                head, tail = WHOLE[i][1:]
                self.assertEqual((out[i][1], set(out[i][2])), (1, {URI}), out[i])        # not ls-url-userinfo as well
                self.assertRegex(out[i][0], "^the db is " + re.escape(head) + r"\[redacted: [a-z+-]+\]" +
                                 re.escape(tail) + " ?now\n$")

    def test_a_key_as_the_user_alone(self):
        """What generic-api-key takes for a key, with no name beside it that says so. A person's name, git, a short
        user and an image before its digest stay."""
        token = key(letters_and_digits)
        digest = secrets.token_hex(32)
        for before, after in (("https", "h1.net/x.git"), ("a%20b https", "h1.net/x%20y"), ("https", "[::1]/x")):
            for scanner in filter(SC.have, (SC.BETTERLEAKS, SC.GITLEAKS)):
                with self.subTest(after=after, scanner=scanner), SC.use(scanner):
                    got = X.scan_and_redact([("a", "see %s://%s@%s now\n" % (before, token, after))], self.d)["a"]
                    self.assertEqual(got, ("see %s[redacted: ls-url-user-token]%s now\n" % (before, after), 1,
                                           ["ls-url-user-token"]))
        stay = ["see ssh://git@h1.net/x now\n", "see https://mira.kettle-spout_blue@h1.net/x now\n",
                "see sftp://mira42@h1.net/x now\n", "see docker://kettle-build-2031x7q@sha256:%s now\n" % digest,
                "see https://h1.net/@mira/x4kettle2spout9blue@7 now\n"]
        self.assertEqual(X.scan_and_redact(list(enumerate(stay)), self.d),
                         {i: (t, 0, []) for i, t in enumerate(stay)})

    def test_a_key_as_the_user_with_a_password_that_is_none(self):
        """Empty, very short or a placeholder; with a real one the login goes once, under that password's rule."""
        keys = (key(letters_and_digits), key(lambda: secrets.token_hex(20)),
                key(lambda: "-".join(secrets.token_hex(n) for n in (4, 2, 2, 2, 6))))
        words = ("", "x", "ab", "password", "changeme", "${PW}", "$PASS", "<password>", "x-oauth-basic", piece() + "7q")
        items = [((k, w), "see https://%s:%s@h1.net/x now\n" % (k, w)) for k in keys for w in words]
        for scanner in filter(SC.have, (SC.BETTERLEAKS, SC.GITLEAKS)):
            with SC.use(scanner):
                out = X.scan_and_redact(items, self.d)
            for (k, word), _t in items:
                with self.subTest(word=word, key=len(k), scanner=scanner):
                    rule = out[k, word][2][0]              # generic-credential-uri knows a login by a plain password
                    self.assertIn(rule, (OWN,) if word in words[-2:] else ("ls-url-user-token", URI))
                    self.assertEqual(out[k, word], ("see https[redacted: %s]h1.net/x now\n" % rule, 1, [rule]))
        stay = ["see https://mira42:@h1.net/x now\n", "see https://mira.kettle-spout_blue:@h1.net/x now\n"]
        self.assertEqual(X.scan_and_redact(list(enumerate(stay)), self.d),
                         {i: (t, 0, []) for i, t in enumerate(stay)})

    def test_an_image_before_its_digest_stays(self):
        stay = ["see %s://kettle-build-2031x7q%s@%s:%s now\n" % (scheme, tag, kind, secrets.token_hex(n))
                for scheme in ("docker", "oci") for tag in ("", ":3.19.1-b7")
                for kind, n in (("sha256", 32), ("sha512", 64))]
        for scanner in filter(SC.have, (SC.BETTERLEAKS, SC.GITLEAKS)):
            with self.subTest(scanner=scanner), SC.use(scanner):
                self.assertEqual(X.scan_and_redact(list(enumerate(stay)), self.d),
                                 {i: (t, 0, []) for i, t in enumerate(stay)})

    def test_what_another_rule_finds_in_the_query_goes_as_well(self):
        for name, left in (("password", "h1.net/shop["), ("sslkey", "h1.net/shop?ssl[")):
            for login in ("mira:secret", "mira:%s%s"):
                text = "the db is postgresql://%s@h1.net/shop?%s=%s\n" % (filled(login), name, QUERY_KEY)
                with self.subTest(name=name, login=login):
                    got, n, _rules = X.scan_and_redact([("a", text)], self.d)["a"]
                    self.assertEqual(n, 2)
                    self.assertIn(left, got)
                    self.assertNotIn(QUERY_KEY, got)
                    self.assertNotRegex(got, "secret@|[A-Z]")

    def test_across_the_slices_of_a_big_text(self):
        """An address over each edge of the slices, moved along in steps, the end of the password certain or not."""
        for form in ("postgresql://mira:%s#%s@h1.net/shop", "postgresql://mira:%s@%s#%s@h1.net/shop",
                     "postgresql://mira:ro@%s#%s@h1.net/shop"):
            base = "the kettle is blue\n" * 12000
            edges = sorted({x for a, e, _s, _p in X._slice_plan(base) for x in (a, e)})[1:-1]
            self.assertGreaterEqual(len(edges), 2)
            for back in (3, 20, 30, 40):
                text = base
                for at in edges:
                    a = at - back
                    line = " " + filled(form) + " "
                    text = text[:a] + line + text[a + len(line):]
                with self.subTest(form=form, back=back):
                    got, n, _rules = X.scan_and_redact([("big", text)], self.d)["big"]
                    self.assertEqual(n, len(edges))
                    self.assertEqual(re.findall("[A-Z]+", got), [])
                    self.assertEqual(got.count("h1.net/shop"), len(edges))

    def test_many_addresses_in_one_line_take_little_memory(self):
        """In a process of its own, whose most memory the system tells."""
        code = ("import resource, sys\nsys.path.insert(0, %r)\nfrom hayfind import redact as X, scanner as S\n"
                "X.SCANNER = S.Scanner(%r, %r)\n"
                "text = ''.join('postgresql://mira:KTL%%d#BLUE@h1.net/x,' %% i for i in range(2100))\n"
                "assert len(text) < X.SLICE_BYTES\n"
                "got, _n, _rules = X.scan_and_redact([('a', text)], %r)['a']\n"
                "print('BLUE' in got, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss >> 20)\n"
                % (str(SRC), SC.BETTERLEAKS.name, SC.BETTERLEAKS.path, self.d))
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        left, peak = r.stdout.split()
        self.assertEqual(left, "False")
        self.assertLess(int(peak), 200)

    def test_across_two_chunks(self):
        """The address moved over the cut between two windows of one text, a few characters at a time."""
        for form, whole in (("postgresql://mira:%s#%s@h1.net/shop", False),
                            ("postgresql://mira:%s@%s#%s@h1.net/shop", False),
                            ("postgresql://mira:ro@%s#%s@h1.net/shop", True)):
            for at in range(0, 60, 4):
                line = " " + filled(form) + " "
                a = C.WINDOW - at
                text = ("the kettle is blue " * 400)[:a] + line + "the lamp is red " * 200
                pieces = C.windows(text)
                self.assertGreater(len(pieces), 1)
                items = [(i, "File: a.txt\n" + p) for i, p in enumerate(pieces)]
                with self.subTest(form=form, at=at):
                    out = X.scan_and_redact(items, self.d, runs=[[i for i, _p in items]])
                    for i, _p in items:
                        self.assertNotRegex(out[i][0].replace("File:", ""), "[A-Z]")
                    self.assertTrue(whole or any("h1.net/shop" in out[i][0] for i, _p in items))


@unittest.skipUnless(SC.have(SC.BETTERLEAKS), "needs Betterleaks")
class Stored(Base):
    def test_no_piece_of_the_password_is_stored_anywhere(self):
        """In a file's text, its title, a link and the name of a file it mentions."""
        ps = [piece() for _ in range(11)]
        self.write("Docs/plan.md", words="""
# The db postgresql://mira:%s#%s@h1.net/shop

It is postgresql://mira:%s@%s#%s@h2.net/shop, or [so](https://mira:%s@h3.net/x), or ssh://mira:%s#x@h4.net:22/a.

![lamp](ftp://mira:%s#%s@h5.net/lamp.jpg) and ftp://mira:%s@%s?a@h5.net/kettle.jpg""" % tuple(ps))
        (self.home / "Docs/lamp.jpg").write_bytes(b"")
        self.rows(yes(self.home / "Docs"), names={"search": True},
                  tools={"betterleaks": SC.BETTERLEAKS.path})
        self.collect()
        self.assertEqual(self.holding(*ps), [])
        text = " ".join(t for t, in self.sql("SELECT text FROM chunks"))
        for host in ("h1.net/shop", "h2.net/shop", "h4.net:22"):
            self.assertIn(host, text)


if __name__ == "__main__":
    unittest.main()
