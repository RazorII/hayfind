"""test_s_scanner.py: the one place that knows the secret scanners (scanner.py): which one runs, how it is called, how
its report reads.

    scripts/run-tests.sh test_s_scanner

TestWhichOne: the profile's word counts first, then Betterleaks, then gitleaks, and a named one that is missing isn't
replaced. TestTheCall: Betterleaks' whole command and environment, spelt out, so nothing that asks a service or takes a
key back can get in, and neither a proxy, a token nor a variable of its own; and no wall means no scan. TestTheReport:
what a report has to look like to be believed. TestBetterleaks runs it: every finding sits where gitleaks would put it,
line breaks at a match's start and a text that begins like an archive included, and nothing that lies in the folder, in
the home folder, in the environment or in the text changes what is found. What the wall itself refuses is
test_s_scanner_wall's.

The keys are random: never a real secret. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import string
import tempfile
import traceback
import unittest
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-sc-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_scanner")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind import scanner as S           # noqa: E402
import _scanners as SC                     # noqa: E402

ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
SCRIPT = "#!/bin/bash\nexit 0\n"
MARK = "[redacted: github-pat]"


def fake_pat():
    return "ghp_" + "".join(secrets.choice(ALNUM) for _ in range(36))   # GitHub's token shape, random


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="hf-sc-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def write(self, rel, text):
        p = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(text if isinstance(text, bytes) else text.encode("utf-8"))
        return p


class TestWhichOne(Folder):
    def there(self, *names):
        """A folder with these programs, the only one hayfind looks in."""
        for n in names:
            os.chmod(self.write("bin/" + n, SCRIPT), 0o700)
        return os.path.join(self.dir, "bin")

    def pick(self, folder, **named):
        settings = dict(C.SETTINGS, path="")
        for n in (S.GITLEAKS, S.BETTERLEAKS):
            settings.pop("tools." + n, None)
        settings.update({"tools." + k: v for k, v in named.items()})
        with mock.patch.object(C, "SETTINGS", settings), mock.patch.object(C, "TOOL_DIRS", ()), \
                mock.patch.dict(os.environ, {"PATH": folder}):
            return S.pick()

    def test_betterleaks_first_then_gitleaks(self):
        both = self.there("gitleaks", "betterleaks")
        got = self.pick(both)
        self.assertEqual((got.name, got.path), ("betterleaks", both + "/betterleaks"))
        os.unlink(both + "/betterleaks")
        got = self.pick(both)
        self.assertEqual((got.name, got.path), ("gitleaks", both + "/gitleaks"))

    def test_doctor_names_betterleaks_where_neither_is_there(self):
        from hayfind import doctor
        for named, want in (({}, "betterleaks"), ({"tools.gitleaks": "/nonexistent/gitleaks"}, "gitleaks")):
            rows = []
            rep = mock.Mock(add=lambda *row: rows.append(row))
            settings = {k: v for k, v in C.SETTINGS.items() if k not in ("tools.gitleaks", "tools.betterleaks")}
            with mock.patch.object(C, "SETTINGS", dict(settings, path="", **named)), mock.patch.object(C, "TOOL_DIRS", ()), \
                    mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
                doctor.check_tools(rep, C)
            got = [row for row in rows if row[0] == "fail"]
            self.assertEqual([row[1] for row in got], ["tool." + want])
            self.assertIn("brew install " + want, got[0][3])

    def test_the_one_the_profile_names(self):
        both = self.there("gitleaks", "betterleaks")
        other = self.write("else/gitleaks", SCRIPT)
        os.chmod(other, 0o700)
        got = self.pick(both, gitleaks=other)
        self.assertEqual((got.name, got.path), ("gitleaks", other))
        got = self.pick(both, gitleaks=other, betterleaks=both + "/betterleaks")
        self.assertEqual(got.name, "betterleaks")

    def test_a_named_one_that_is_missing_is_not_replaced(self):
        both = self.there("gitleaks", "betterleaks")
        for name in (S.GITLEAKS, S.BETTERLEAKS):
            with self.subTest(named=name):
                gone = os.path.join(self.dir, "gone", name)
                got = self.pick(both, **{name: gone})
                self.assertEqual((got.name, got.path), (name, gone))
                with SC.use(got), self.assertRaises(X.SecretScanError) as cm:
                    X.scan_and_redact([("a", "plain words")], self.dir)
                self.assertIn("%s is missing at %s" % (name, gone), str(cm.exception))

    def test_without_either_nothing_is_stored(self):
        with SC.use(self.pick(self.there())), self.assertRaises(X.SecretScanError):
            X.scan_and_redact([("a", "plain words")], self.dir)


class TestTheCall(Folder):
    # Spelt out, not read from the code: a flag more or less is looked at here.
    FLAGS = ["--no-banner", "--exit-code=77", "--log-level", "error", "--no-allow-signatures",
             "--validate=false", "--analyze=false", "--max-archive-depth=0", "--max-target-megabytes=5"]

    def called(self, do):
        """[(command, environment, folder)] of every program `do` starts; none runs."""
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw["env"], kw.get("cwd")))
            raise OSError("not in this test")
        with mock.patch.object(S.subprocess, "run", run):
            do()
        return calls

    def scan(self):
        os.makedirs(os.path.join(self.dir, "i"))
        with self.assertRaises(S.SecretScanError):
            S.Scanner(S.BETTERLEAKS, "/bin/echo").run(self.dir, os.path.join(self.dir, "i"), "", 5, X._env())

    LOUD = {"BETTERLEAKS_VALIDATE": "true", "BETTERLEAKS_ANALYZE": "true", "BETTERLEAKS_CONFIG": "/x",
            "BETTERLEAKS_CONFIG_TOML": "x", "BETTERLEAKS_IGNORE_FILE": "/x", "BETTERLEAKS_FINGERPRINT_HMAC_KEY": "x",
            "GITLEAKS_CONFIG": "/x", "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
            "ALL_PROXY": "x", "SSL_CERT_FILE": "/x", "GITHUB_TOKEN": "x", "AWS_PROFILE": "x", "SSH_AUTH_SOCK": "/x"}

    def test_a_scans_command_and_environment(self):
        with mock.patch.object(S, "_in_a_sandbox", lambda: (False, False)), mock.patch.dict(os.environ, self.LOUD):
            (cmd, env, cwd), = self.called(self.scan)
        d = self.dir
        self.assertEqual(cmd, ["/usr/bin/sandbox-exec", "-D", "PROGRAM=/bin/echo", "-p", S._WALL, "/bin/echo", "fs",
                               "i", "--config", d + "/rules.toml", "-o", "-", "-s"] + self.FLAGS)
        self.assertEqual((sorted(env), env["HOME"], env["TMPDIR"], cwd), (["HOME", "LANG", "PATH", "TMPDIR"], d, d, d))
        self.assertIn("(deny network*)", S._WALL)

    def test_its_versions_command_and_environment(self):
        one = S.Scanner(S.BETTERLEAKS, "/bin/echo")
        with mock.patch.object(S, "_in_a_sandbox", lambda: (False, False)), mock.patch.dict(os.environ, self.LOUD), \
                mock.patch.dict(S.Scanner._versions, clear=True):
            (cmd, env, _cwd), = self.called(lambda: one.version(X._env()))
        self.assertEqual(cmd[0], "/usr/bin/sandbox-exec")
        self.assertEqual(cmd[-2:], ["/bin/echo", "version"])
        self.assertEqual(sorted(env), ["HOME", "LANG", "PATH", "TMPDIR"])

    def test_in_a_sandbox_that_refuses_the_network_that_one_is_the_wall(self):
        with mock.patch.object(S, "_in_a_sandbox", lambda: (True, True)):
            (cmd, _env, _cwd), = self.called(self.scan)
        self.assertEqual(cmd[:2], ["/bin/echo", "fs"])

    def test_no_wall_no_scan(self):
        """In a sandbox that allows the network no other can be put up, and where nothing can tell, nothing is
        assumed."""
        def cant():
            raise OSError("no")
        for name, answer in (("allows", lambda: (True, False)), ("unknown", cant)):
            with self.subTest(sandbox=name), mock.patch.object(S, "_in_a_sandbox", answer):
                self.assertEqual(self.called(self.scan), [])
                shutil.rmtree(os.path.join(self.dir, "i"))
                with mock.patch.dict(S.Scanner._versions, clear=True):
                    self.assertEqual(S.Scanner(S.BETTERLEAKS, "/bin/echo").version(X._env()), "")


class TestTheReport(Folder):
    def finding(self, **location):
        at = {"path": "/x/0.txt", "start_line": 1, "end_line": 1, "start_column": 3, "end_column": 9}
        at.update(location)
        return {"rule_id": "gl-some-rule", "location": {k: v for k, v in at.items() if v is not None}}

    def read(self, res):
        return dict(S.Scanner._read_betterleaks(res, self.dir))

    def report(self, *findings, **more):
        return dict({"scan": {"state": "complete"}, "findings": list(findings)}, **more)

    def test_a_finding(self):
        self.write("0.txt", "0123456789\n\n\nabc\n")
        at = {"rule": "some-rule", "sl": 1, "sc": 3, "el": 1, "ec": 9}
        self.assertEqual(self.read(self.report(self.finding())), {0: [at]})
        decoded = dict(self.finding(), encodings=["base64"])
        self.assertEqual(self.read(self.report(decoded)), {0: [dict(at, decoded=True)]})
        # Later lines count one more, as gitleaks' do; three line breaks at the start come back into the end, and the
        # finding begins after them.
        breaks = self.finding(start_column=11, end_line=4, end_column=None)
        got = self.read(self.report(breaks))
        self.assertEqual(got, {0: [{"rule": "some-rule", "sl": 4, "sc": 2, "el": 4, "ec": 4}]})
        got = self.read(self.report(dict(breaks, encodings=["base64"])))       # its place isn't the text's own
        self.assertEqual(got, {0: [{"rule": "some-rule", "sl": 1, "sc": 11, "el": 4, "ec": 4, "decoded": True}]})
        self.assertEqual(self.read(self.report()), {})

    def test_one_that_cant_be_read_is_refused(self):
        good = self.finding()
        bad = [None, [], {}, {"findings": []}, self.report(scan={"state": "partial"}), self.report(scan=None),
               self.report(findings=None), self.report(findings={}), self.report(None), self.report({}),
               self.report(good, dict(good, location=None)), self.report(dict(good, rule_id=None)),
               self.report(self.finding(path="/x/a.txt")), self.report(self.finding(path=None)),
               self.report(self.finding(path="/x/0.txt!inner")), self.report(self.finding(start_line=None)),
               self.report(self.finding(start_column="3")), self.report(self.finding(end_line=1.0)),
               self.report(self.finding(end_column=True))]
        for res in bad:
            with self.subTest(report=json.dumps(res)[:90]), self.assertRaises(S.SecretScanError):
                self.read(res)

    def test_a_scan_that_contradicts_itself_is_refused(self):
        """A stand-in that leaves a report and an exit code. Only a report without a find and 0, or with one and 77, is
        a scan that went through."""
        one = self.write("fake", '#!/bin/bash\n[ -f "$HOME/report" ] && /bin/cat "$HOME/report"\n'
                                 'exit "$(<"$HOME/code")"\n')
        os.chmod(one, 0o700)
        self.write("i/0.txt", "0123456789\n")
        for found in (0, 1):
            for code in (0, 1, 2, 77, 126):
                with self.subTest(found=found, code=code), mock.patch.object(S, "_walled", lambda cmd: cmd):
                    self.write("report", json.dumps(self.report(*[self.finding()] * found)))
                    self.write("code", str(code))

                    def scan():
                        return S.Scanner(S.BETTERLEAKS, one).run(self.dir, self.dir + "/i", "", 60, X._env())
                    if code == (77 if found else 0):
                        self.assertEqual(len(scan()), found)
                    else:
                        self.assertRaises(S.SecretScanError, scan)
        os.unlink(os.path.join(self.dir, "report"))
        self.write("code", "0")
        self.assertRaises(S.SecretScanError, scan)

    def test_no_error_holds_what_the_scanner_printed(self):
        """Neither its text nor what a traceback prints with it: a find may be in the report and beside it."""
        words = "kettle-" + "spout"
        one = self.write("fake", '#!/bin/bash\n/bin/cat "$HOME/report"\n/bin/cat "$HOME/report" >&2\n'
                                 'exit "$(<"$HOME/code")"\n')
        os.chmod(one, 0o700)
        self.write("i/0.txt", "0123456789\n")
        good = self.finding()
        whole = json.dumps(self.report(good))
        reports = [(whole + words, 77), (words, 0), (whole + words, 2), (words, 126),
                   (json.dumps({"scan": {"state": words}, "findings": []}), 0), (json.dumps({words: 1}), 0),
                   (json.dumps(self.report(self.finding(start_column=words))), 77),
                   (json.dumps(self.report(self.finding(path=words))), 77), (chr(0xe9) + words, 0)]
        for i, (report, code) in enumerate(reports):
            with self.subTest(report=i), mock.patch.object(S, "_walled", lambda cmd: cmd):
                with open(os.path.join(self.dir, "report"), "wb") as f:
                    f.write(report.encode("latin-1"))
                self.write("code", str(code))
                try:
                    S.Scanner(S.BETTERLEAKS, one).run(self.dir, self.dir + "/i", "", 60, X._env())
                    self.fail("read")
                except S.SecretScanError as e:
                    said = str(e) + "".join(traceback.format_exception(type(e), e, e.__traceback__))
                    self.assertTrue(e.__suppress_context__ or e.__context__ is None)
                self.assertNotIn(words, said)

    def test_a_scan_that_is_ended_leaves_nothing(self):
        """By a signal, halfway in its report or after it, or by the time limit: nothing is stored, and the scan's
        folder, with the texts in it, is gone. The report was never a file."""
        whole = json.dumps(self.report())
        staging = os.path.join(self.dir, "staging")
        for name, says, end in (("half", whole[:20], "kill -TERM $$"), ("whole", whole, "kill -TERM $$"),
                                ("time", whole[:20], "exec /bin/sleep 60")):
            one = self.write("fake", "#!/bin/bash\n/bin/ls -R . > ../../seen\nprintf %%s '%s'\n%s\n" % (says, end))
            os.chmod(one, 0o700)
            with self.subTest(ended=name), mock.patch.object(S, "_walled", lambda cmd: cmd), \
                    SC.use(S.Scanner(S.BETTERLEAKS, one)), X.time_limit(2), \
                    mock.patch.dict(S.Scanner._versions, {one: "2.0.3"}):
                with self.assertRaises(S.SecretScanError):
                    X.scan_and_redact([("a", "my token is %s ok" % fake_pat())], staging)
                self.assertEqual(os.listdir(staging), [])
                with open(os.path.join(self.dir, "seen")) as f:
                    seen = f.read()
                self.assertEqual(sorted(x for x in seen.split() if not x.endswith(":")), ["0.txt", "1.txt", "chunks",
                                                                                          "rules.toml"])

    def test_the_same_find_twice_is_one(self):
        """Betterleaks' rule and the one of gitleaks' kept under its name."""
        mine = dict(self.finding(), rule_id="some-rule.2")
        self.assertEqual(self.read(self.report(mine, self.finding(end_column=12))),
                         {0: [{"rule": "some-rule", "sl": 1, "sc": 3, "el": 1, "ec": 12}]})
        self.assertEqual(len(self.read(self.report(mine, self.finding(start_column=10, end_column=12)))[0]), 2)


@unittest.skipUnless(SC.have(SC.BETTERLEAKS), "needs Betterleaks")
class TestBetterleaks(Folder):
    # A rule whose match may begin with line breaks.
    RULE = ("\n[[rules]]\nid = 'ls-test'\ndescription = 'x'\nregex = '''%s*zq[0-9]{8}'''\nkeywords = ['zq']\n"
            % (chr(92) + "n"))

    def setUp(self):
        super(TestBetterleaks, self).setUp()
        put = SC.use(SC.BETTERLEAKS)
        put.start()
        self.addCleanup(put.stop)

    def test_a_find_that_stands_in_its_files_or_rules_name(self):
        """A short one, or a word: the report still says which file and which rule."""
        rule = "\n[[rules]]\nid = 'ls-test-x'\ndescription = 'x'\nregex = '''zq=(.+)'''\nvalueGroup = 1\n" \
               "keywords = ['zq']\n"
        for word in ("0", "i/", "/0", "0.txt", "test", "ls-test-x", "i/0"):
            with self.subTest(find=word):
                got = self.run_in(["one zq=%s\n" % word], rule)
                self.assertIn(("ls-test-x", 1), [(f["rule"], f["sl"]) for f in got[0]])
                os.unlink(os.path.join(self.dir, "rules.toml"))

    def test_where_the_state_is_changes_nothing(self):
        """Betterleaks skips what lies under some folders."""
        work = os.path.join(self.dir, "node_modules", "test")
        self.write("node_modules/test/i/0.txt", "a token: %s\n" % fake_pat())
        got = SC.BETTERLEAKS.run(work, os.path.join(work, "i"), "", 100, X._env())
        self.assertEqual([f["rule"] for f in got[0]], ["github-pat"])

    def run_in(self, texts, extra="", before=None):
        """The findings in `texts`, staged as 0.txt, 1.txt, ... in a scan's own folder."""
        for i, t in enumerate(texts):
            self.write("i/%d.txt" % i, t)
        if before:
            before()
        return SC.BETTERLEAKS.run(self.dir, os.path.join(self.dir, "i"), extra, 100, X._env())

    def test_it_is_the_version_its_report_was_measured_on(self):
        self.assertEqual(SC.BETTERLEAKS.version(X._env()), "2.0.3")
        self.assertEqual(SC.BETTERLEAKS.measured, "2.0.3")

    def test_the_places_are_gitleaks_places(self):
        """Every finding comes back as the bytes it matched, whatever line breaks and characters stand around it."""
        texts = ["zq12345678", "ab zq12345678 cd", "one\nzq12345678 x", "one\n\n\n\nzq12345678\n\nend",
                 "\n\nzq12345678",
                 "\u00e9\u2192 zq12345678", "one\r\ntwo zq12345678\r\nx", "\u00e9\n\nzq12345678\n\u00e9",
                 "\n" * 9 + "zq12345678",
                 "a\n\nzq12345678 x\n\n\nzq87654321\n"]
        found = self.run_in(texts, self.RULE)
        for i, t in enumerate(texts):
            with self.subTest(text=ascii(t)):
                b = t.encode("utf-8")
                spans = X._spans(b, [f for f in found[i] if f["rule"] == "ls-test"])
                self.assertEqual(len(spans), t.count("zq"))
                for s, e, _r in spans:
                    self.assertRegex(b[s:e].decode("ascii"), "^zq[0-9]{8}$")     # the breaks before it stay

    def test_a_text_that_begins_like_an_archive_is_read(self):
        pat = fake_pat()
        heads = {"zip": "PK\x03\x04", "rar": "Rar!\x1a\x07", "tar": "x" * 257 + "ustar", "pdf": "%PDF-1.7\n",
                 "xar": "xar!", "gzip-like": "\x1f\u008b\x08"}
        out = X.scan_and_redact([(k, h + "\nmy token is %s ok\n" % pat) for k, h in heads.items()], self.dir)
        for k, (text, _n, rules) in out.items():
            with self.subTest(head=k):                      # withheld where it isn't read; never kept with the key
                self.assertTrue(text is None or pat not in text)
                if k in ("zip", "rar"):
                    self.assertEqual(rules, ["github-pat"])
                    self.assertIsNotNone(text)

    def test_nothing_in_a_folder_changes_what_is_found(self):
        """A config or an ignore file in the scanned folder, the working folder or the home folder, by every name either
        program knows."""
        pat = fake_pat()
        texts = ["my token is %s ok\n" % pat]
        want = self.run_in(texts)
        self.assertEqual([f["rule"] for f in want[0]], ["github-pat"])
        finger = "i/0.txt:github-pat:1\n0.txt:github-pat:1\n%s\n" % hashlib.sha256(pat.encode("ascii")).hexdigest()

        def lay():
            os.unlink(os.path.join(self.dir, "rules.toml"))
            for d in ("i", "."):
                for n in (".betterleaks.toml", ".gitleaks.toml", "betterleaks.toml", ".config/betterleaks/config.toml"):
                    self.write(d + "/" + n, "title = 'none'\n[[allowlists]]\nregexes = ['''.*''']\n")
                for n in (".betterleaksignore", ".gitleaksignore"):
                    self.write(d + "/" + n, finger)
        self.assertEqual(self.run_in(texts, before=lay), want)

    def test_nothing_in_the_environment_changes_what_is_found(self):
        none = self.write("none.toml", "title = 'none'\n")
        pat = fake_pat()
        ignore = self.write("ignore", hashlib.sha256(pat.encode("ascii")).hexdigest() + "\n")
        with mock.patch.dict(os.environ, dict(TestTheCall.LOUD, BETTERLEAKS_CONFIG=none, GITLEAKS_CONFIG=none,
                                              BETTERLEAKS_IGNORE_FILE=ignore,
                                              BETTERLEAKS_CONFIG_TOML="title = 'none'\n")):
            out = X.scan_and_redact([("a", "my token is %s ok\n" % pat)], self.dir)
        self.assertEqual(out["a"], ("my token is %s ok\n" % MARK, 1, ["github-pat"]))

    def test_nothing_in_a_text_changes_what_is_found(self):
        """The comments that tell either program to let a line through, and a rule's name after them."""
        for word in ("betterleaks:allow", "gitleaks:allow", "betterleaks:ignore", "betterleaks:allow github-pat",
                     "betterleaks:allow=github-pat", "trufflehog:ignore"):
            pat = fake_pat()
            for line in ("%s # %s", "# %s %s", "x = '%s' // %s"):
                text = line % ((pat, word) if line[0] != "#" else (word, pat)) + "\n"
                with self.subTest(text=line, word=word):
                    got, n, _rules = X.scan_and_redact([("a", text)], self.dir)["a"]
                    self.assertTrue(got is None or pat not in got)
                    self.assertEqual(n, 1)

    def test_a_mark_is_never_found(self):
        marks = ['password = "[redacted: generic-password]"', "pwd: '[redacted: github-pat]'",
                 'secret_key = "[redacted: generic-api-key+generic-password]"',
                 "https://[redacted: ls-url-userinfo]x.org"]
        out = X.scan_and_redact([(m, m + "\n") for m in marks], self.dir)
        self.assertEqual(out, {m: (m + "\n", 0, []) for m in marks})

    def test_a_password_written_like_a_mark_is_found(self):
        """A mark holds rules' names and nothing else."""
        word = "Kettle" + "Spout" + "92xq"
        got, n, _found = X.scan_and_redact([("a", 'password = "[redacted: %s]"\n' % word)], self.dir)["a"]
        self.assertEqual((word in got, n), (False, 1))


if __name__ == "__main__":
    unittest.main()
