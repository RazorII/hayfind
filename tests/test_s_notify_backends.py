"""test_s_notify_backends.py: the notifier backends (notify.py) and how an alert reaches them.

Which backend the profile names (none, log, macos, smtp, a plug-in, the in-place mailer), the subject prefix,
the dry record every backend writes under HAYFIND_DRY_MAIL=1 (the same for all of them but the prefix), the
macos backend posting nothing under test (only a stand-in ever runs, and it is shown each attachment's path),
the smtp backend reading its one named Keychain item through a stand-in only, plug-in backends through the
plug-in loader, and what collect does with an alert that didn't go out.

No real notification, mail or Keychain read, ever: under HAYFIND_FAKE_MODELS=1 the Mac's tools run only as
stand-ins (/usr/bin/false when unnamed), and the SMTP connection is replaced in every test that sends.
"""
from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True                           # never a __pycache__ in the work tree
from _harness import LIBEXEC, PKG, SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir():
    sys.path.insert(1, str(SWEEP_DIR))                   # the guard's lists, for importing collect

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_notify_backends")

from hayfind import config               # noqa: E402
from hayfind import notify               # noqa: E402
import _owner                            # noqa: E402

# A plug-in mailer with a subject prefix of its own: the owner's (a plug-in since the split) when the private folder
# is here, else a stand-in plug-in written below, which records nothing it sends (every test here is a dry run).
OWN = _owner.plugin("owner_hooks") if _owner.HAVE else None
STAND_IN = """from hayfind import notify

NOTIFY_BACKEND = notify.NotifyBackend("pigeon", lambda *a: "sent", subject_prefix="Pigeon post: ")
"""


def _stand_in_folder():
    import atexit
    d = os.path.realpath(tempfile.mkdtemp(prefix="hf-nb-plug-", dir="/tmp"))
    atexit.register(shutil.rmtree, d, True)
    with open(os.path.join(d, "pigeon.py"), "w", encoding="utf-8") as f:
        f.write(STAND_IN)
    return d


MAIL, MAIL_PREFIX = (OWN.MAIL_NAME, OWN.MAIL_PREFIX) if OWN else ("pigeon", "Pigeon post: ")
OWNED = {"plugin_paths": [str(_owner.PLUGINS) if OWN else _stand_in_folder()]}

PY = "/usr/bin/python3"
RECORDER = """#!/usr/bin/python3 -I
import json, os, sys
with open(os.environ["_REC"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.write(os.environ.get("_OUT", ""))
sys.exit(int(os.environ.get("_RC", "0")))
"""


def profile(**over):
    """A profile built by hand: the defaults with `over` merged in (keys the file loader may not know yet)."""
    return config.Profile(config.merge(config.defaults(), over))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-nb-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        self.home = self.dir / "state"
        self.home.mkdir(mode=0o700)
        self.rec = self.dir / "calls.jsonl"
        self.env(HAYFIND_HOME=str(self.home), _REC=str(self.rec), _HAYFIND_OSASCRIPT="", _HAYFIND_SECURITY="")

    def env(self, **kv):
        p = mock.patch.dict(os.environ, kv)
        p.start()
        self.addCleanup(p.stop)

    def stand_in(self, name):
        p = self.dir / name
        p.write_text(RECORDER)
        p.chmod(0o755)
        return str(p)

    def calls(self):
        return [json.loads(x) for x in self.rec.read_text().splitlines()] if self.rec.exists() else []

    def dry(self):
        p = self.home / "state" / "alerts-dry.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def logged(self):
        p = self.home / "logs" / "alerts.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


class TestDryRecord(Base):
    def test_the_in_place_mailers_dry_text_is_todays(self):
        """The owner's backend, chosen by name, writes the record the mailer always wrote: the backend's own prefix,
        the same body (capped, then the log hint) and the same attachment triples, in the same key order."""
        prof = profile(notify={"backend": MAIL}, **OWNED)
        res = notify.alert("job", "  hourly  job\nfailed ", "step collect exit 1", attachments=[("r.pdf", b"pdf", "application/pdf")],
                           profile=prof)
        self.assertEqual(res, "dry run")
        rec = self.dry()[0]
        self.assertEqual(list(rec), ["at", "kind", "subject", "body", "attachments"])
        self.assertEqual(rec["kind"], "job")
        self.assertEqual(rec["subject"], MAIL_PREFIX + "hourly job failed")
        self.assertEqual(rec["body"], "step collect exit 1\n\n" + notify.LOG_HINT)
        self.assertEqual(rec["attachments"], [["r.pdf", 3, "application/pdf"]])
        big = notify.alert("job", "big", "x" * 5000, profile=prof)
        self.assertEqual(big, "dry run")
        self.assertEqual(self.dry()[1]["body"], "x" * notify.MAX_BODY + "\n…\n\n" + notify.LOG_HINT)
        self.assertEqual(self.calls(), [], "a dry run runs nothing")

    def test_every_backend_writes_the_same_record_but_the_prefix(self):
        bodies, subjects = set(), {}
        for name in ("none", "log", "macos", "smtp", MAIL):
            self.assertEqual(notify.alert("job", "deploy failed", "x", debounce_s=0,
                                          profile=profile(notify={"backend": name}, **OWNED)), "dry run")
            rec = self.dry()[-1]
            bodies.add((rec["body"], json.dumps(rec["attachments"])))
            subjects[name] = rec["subject"]
        self.assertEqual(len(bodies), 1)
        for name in ("none", "log", "macos", "smtp"):
            self.assertEqual(subjects[name], "hayfind: deploy failed", name)
        self.assertNotEqual(subjects[MAIL], "hayfind: deploy failed")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.logged(), [], "a dry run logs nothing either")

    def test_the_profiles_prefix_wins_and_debounce_follows_the_subject(self):
        prof = profile(notify={"backend": MAIL, "subject_prefix": "[idx] "}, **OWNED)
        self.assertEqual(notify.alert("job", "s", "b", profile=prof), "dry run")
        self.assertEqual(self.dry()[-1]["subject"], "[idx] s")
        self.assertEqual(notify.alert("job", "s", "b2", profile=prof), "debounced")
        self.assertEqual(notify.alert("job", "s", "b", profile=profile()), "dry run")   # another subject, another signature
        self.assertEqual(self.dry()[-1]["subject"], "hayfind: s")

    def test_a_profile_that_cant_be_read_still_alerts_and_says_so(self):
        self.env(HAYFIND_PROFILE=str(self.dir / "missing.json"))
        self.assertEqual(notify.alert("freshness", "x", "y"), "dry run")
        rec = self.dry()[-1]
        self.assertEqual(rec["subject"], "hayfind: x")
        self.assertIn("couldn't be read (unreadable)", rec["body"])
        self.assertTrue(rec["body"].startswith("y\n\n" + notify.LOG_HINT))

    def test_the_profile_file_picks_the_backend(self):
        p = self.dir / "profile.json"
        p.write_text(json.dumps(dict({"contract": "profile", "contract_version": 1, "notify": {"backend": MAIL}},
                                     **OWNED)))
        self.env(HAYFIND_PROFILE=str(p))
        notify.alert("job", "a", "b")
        self.assertEqual(self.dry()[-1]["subject"], MAIL_PREFIX + "a")
        p.write_text(json.dumps({"contract": "profile", "contract_version": 1}))
        notify.alert("job", "a", "b")
        self.assertEqual(self.dry()[-1]["subject"], "hayfind: a")


class TestMacos(Base):
    def setUp(self):
        super().setUp()
        self.env(HAYFIND_DRY_MAIL="")

    def test_unnamed_it_runs_only_usr_bin_false_and_logs_the_alert(self):
        res = notify.alert("job", "hourly job failed", "step collect exit 1", profile=profile())
        self.assertTrue(res.startswith("not sent: the notification failed (exit 1)"), res)
        self.assertIn(str(self.home / "logs" / "alerts.jsonl"), res)
        line = self.logged()[0]
        self.assertEqual((line["backend"], line["subject"]), ("macos", "hayfind: hourly job failed"))
        self.assertTrue(line["body"].startswith("step collect exit 1"))
        self.assertEqual(self.calls(), [])
        self.assertEqual(notify.alert("job", "hourly job failed", "again", profile=profile()).split(":")[0],
                         "not sent", "a notification that failed isn't debounced")

    def test_the_stand_in_gets_the_title_and_each_attachments_path(self):
        self.env(_HAYFIND_OSASCRIPT=self.stand_in("osascript-stand-in"))
        res = notify.alert("report", "the report", "Line one.\nLine two.",
                           attachments=[("report-1.pdf", b"%PDF-1.4 x", "application/pdf"),
                                        ("../odd name.txt", b"t", "text/plain")], profile=profile())
        self.assertEqual(res, "sent")
        (argv,) = self.calls()
        self.assertEqual(argv[:6], ["-e", "on run argv", "-e",
                                    "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run"])
        title, text = argv[6], argv[7]
        self.assertEqual(title, "hayfind: the report")
        saved = [line[len("Attached: "):] for line in text.splitlines() if line.startswith("Attached: ")]
        self.assertEqual(len(saved), 2)
        self.assertEqual(Path(saved[0]).read_bytes(), b"%PDF-1.4 x")
        self.assertEqual(Path(saved[0]).parent, self.home / "state" / "attachments")
        self.assertEqual(Path(saved[1]).name, "odd_name.txt")
        self.assertEqual(oct(os.stat(saved[0]).st_mode & 0o777), "0o600")
        self.assertIn("Line one. Line two.", text)
        line = self.logged()[0]
        self.assertEqual([a[3] for a in line["attachments"]], saved)
        self.assertEqual(notify.alert("report", "the report", "x", profile=profile()), "debounced")

    def test_a_second_attachment_of_the_same_name_never_overwrites(self):
        self.env(_HAYFIND_OSASCRIPT=self.stand_in("osascript-stand-in"))
        for i in range(2):
            notify.alert("report", "r", "b", debounce_s=0, attachments=[("a.pdf", b"v%d" % i, "application/pdf")],
                         profile=profile())
        d = self.home / "state" / "attachments"
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["a-2.pdf", "a.pdf"])
        self.assertEqual((d / "a.pdf").read_bytes(), b"v0")

    def test_the_real_tools_are_never_stand_ins(self):
        link = self.dir / "linked"
        os.symlink("/usr/bin/osascript", str(link))
        for named in ("/usr/bin/osascript", str(link), "osascript", "rel/osascript", ""):
            self.env(_HAYFIND_OSASCRIPT=named)
            self.assertEqual(notify._tool("/usr/bin/osascript", "_HAYFIND_OSASCRIPT"), "/usr/bin/false", named)
        for named in ("/usr/bin/security", "security", ""):
            self.env(_HAYFIND_SECURITY=named)
            self.assertEqual(notify._tool("/usr/bin/security", "_HAYFIND_SECURITY"), "/usr/bin/false", named)
        mine = self.stand_in("s")
        self.env(_HAYFIND_OSASCRIPT=mine)
        self.assertEqual(notify._tool("/usr/bin/osascript", "_HAYFIND_OSASCRIPT"), mine)

    def test_a_title_never_reads_as_an_option(self):
        title, text = notify.notification_text("-x " + "y" * 300, "b " * 400, ["/p/a.pdf"])
        self.assertTrue(title.startswith(" -x"))
        self.assertLessEqual(len(title), notify.NOTE_TITLE_MAX + 1)
        self.assertEqual(text.splitlines()[0], "Attached: /p/a.pdf")
        self.assertLessEqual(len(text.splitlines()[1]), notify.NOTE_TEXT_MAX)


class TestLogAndNone(Base):
    def setUp(self):
        super().setUp()
        self.env(HAYFIND_DRY_MAIL="")

    def test_log_writes_one_line_and_debounces(self):
        res = notify.alert("job", "j", "b", attachments=[("x.txt", b"abc", "text/plain")], profile=profile(notify={"backend": "log"}))
        self.assertEqual(res, "sent")
        (line,) = self.logged()
        self.assertEqual((line["backend"], line["subject"], line["attachments"][0][:3]), ("log", "hayfind: j", ["x.txt", 3, "text/plain"]))
        self.assertEqual(Path(line["attachments"][0][3]).read_bytes(), b"abc")
        self.assertEqual(notify.alert("job", "j", "b", profile=profile(notify={"backend": "log"})), "debounced")

    def test_without_the_state_folder_the_log_goes_to_library_logs(self):
        fake = self.dir / "other-home"
        fake.mkdir()
        self.env(HAYFIND_HOME=str(self.dir / "gone"))
        with mock.patch.object(Path, "home", return_value=fake):
            self.assertEqual(notify.alert("freshness", "state folder gone", "x", profile=profile(notify={"backend": "log"})),
                             "sent")
        self.assertTrue((fake / "Library" / "Logs" / "hayfind" / "alerts.jsonl").is_file())
        self.assertFalse((self.dir / "gone").exists())

    def test_none_sends_nothing_and_counts_as_delivered(self):
        self.assertEqual(notify.alert("job", "j", "b", profile=profile(notify={"backend": "none"})), "sent")
        self.assertEqual(notify.alert("job", "j", "b", profile=profile(notify={"backend": "none"})), "debounced")
        self.assertEqual((self.logged(), self.dry(), self.calls()), ([], [], []))

    def test_a_backend_answering_another_word_is_not_sent(self):
        odd = notify.NotifyBackend("odd", lambda *a: "logged")
        with mock.patch.dict(notify.BACKENDS, {"odd": odd}):
            res = notify.alert("job", "j", "b", profile=profile(notify={"backend": "odd"}))
            self.assertEqual(res, "not sent: the odd backend answered 'logged'")
            self.assertEqual(notify.alert("job", "j", "b", profile=profile(notify={"backend": "odd"})), res,
                             "not debounced")

    def test_the_in_place_mailers_own_answers_pass_through(self):
        """The in-place mailer answers sent, not sent: … or, in its own dry mode, dry run: not sent."""
        for answer in ("sent", "dry run: not sent", "not sent: no password item"):
            mailer = notify.NotifyBackend("mailer", lambda *a, _answer=answer: _answer)
            with mock.patch.dict(notify.BACKENDS, {"mailer": mailer}):
                self.assertEqual(notify.alert("job", answer, "b", profile=profile(notify={"backend": "mailer"})), answer)

    def test_the_event_names_the_backend(self):
        from hayfind import common as C
        seen = []
        with mock.patch.object(C, "log_event", lambda kind, **f: seen.append((kind, f))):
            notify.alert("job", "j", "b", profile=profile(notify={"backend": "log"}))
            notify.alert("job", "j", "b", profile=profile(notify={"backend": "log"}))
        self.assertEqual([(k, f["result"], f["backend"]) for k, f in seen],
                         [("alert", "sent", "log"), ("alert", "debounced", "log")])
        self.assertEqual(seen[0][1]["subject"], "hayfind: j")

    def test_an_unknown_backend_is_not_sent_but_logged(self):
        res = notify.alert("job", "j", "b", profile=profile(notify={"backend": "nosuch"}))
        self.assertTrue(res.startswith("not sent: no notify backend called nosuch (the alert is in "), res)
        self.assertEqual(self.logged()[0]["backend"], "nosuch")


class TestReportMailOnce(Base):
    """The report's once-only mail counts as sent through every backend that did its job, so it goes out once."""

    def setUp(self):
        super().setUp()
        self.env(HAYFIND_DRY_MAIL="")
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE reports(report_id INTEGER PRIMARY KEY, at TEXT NOT NULL, n_found INTEGER NOT NULL,"
                        " body TEXT NOT NULL, mailed INTEGER NOT NULL DEFAULT 0)")
        self.pdfs = []

    def run_report(self):
        from hayfind import report
        from hayfind import report_pdf
        db = self.db

        class Log(object):                               # the search log, kept open across runs
            def execute(self, *a):
                return db.execute(*a)

            def close(self):
                db.commit()

            def __enter__(self):
                return db.__enter__()

            def __exit__(self, *a):
                return db.__exit__(*a)

        def pdf(rep, path=None):
            p = self.dir / "report.pdf"
            p.write_bytes(b"%PDF-1.4 test")
            self.pdfs.append(p)
            return p
        rep = {"at": "2026-11-02T09:00:00", "counts": {"replayed": 60}, "ready": True, "_rows": []}
        out = io.StringIO()
        with mock.patch.object(report.searchlog, "open_log", lambda *a, **k: Log()), \
                mock.patch.object(report, "build", lambda *a, **k: dict(rep)), \
                mock.patch.object(report, "render", lambda r: "body"), \
                mock.patch.object(report, "write_pdf", pdf), \
                mock.patch.object(report_pdf, "plain_verdicts", lambda r: ["a verdict"]), \
                contextlib.redirect_stdout(out):
            return report.main(["--mail-once", "--min-found", "50"])

    def mailed(self):
        return [r[0] for r in self.db.execute("SELECT mailed FROM reports ORDER BY report_id")]

    def test_log_backend_mails_once(self):
        p = self.dir / "profile.json"
        p.write_text(json.dumps({"contract": "profile", "contract_version": 1, "notify": {"backend": "log"}}))
        self.env(HAYFIND_PROFILE=str(p))
        self.assertEqual((self.run_report(), self.run_report()), (0, 0))
        self.assertEqual(self.mailed(), [1, 0])
        self.assertEqual(len(self.logged()), 1, "the once-only report went out once")
        self.assertEqual(len(self.pdfs), 1)
        self.assertEqual(len(list((self.home / "state" / "attachments").iterdir())), 1)

    def test_none_backend_mails_once(self):
        p = self.dir / "profile.json"
        p.write_text(json.dumps({"contract": "profile", "contract_version": 1, "notify": {"backend": "none"}}))
        self.env(HAYFIND_PROFILE=str(p))
        for _ in range(3):
            self.assertEqual(self.run_report(), 0)
        self.assertEqual(self.mailed(), [1, 0, 0])
        self.assertEqual((len(self.pdfs), self.logged(), self.calls()), (1, [], []))


class FakeSMTP(object):
    def __init__(self, sink, host, port, security, timeout):
        self.sink = sink
        sink["opened"] = (host, port, security, timeout)

    def login(self, user, password):
        self.sink["login"] = (user, password)

    def send_message(self, msg):
        self.sink["msg"] = msg

    def quit(self):
        self.sink["quit"] = True


class TestSmtp(Base):
    SETTINGS = {"host": "smtp.example.org", "from": "alice@example.org", "to": ["bob@example.org", "c@example.org"],
                "keychain_service": "hayfind-test-smtp"}

    def setUp(self):
        super().setUp()
        self.env(HAYFIND_DRY_MAIL="")
        self.sink = {}
        p = mock.patch.object(notify, "smtp_connect", lambda *a: FakeSMTP(self.sink, *a))
        p.start()
        self.addCleanup(p.stop)

    def prof(self, **over):
        s = dict(self.SETTINGS)
        s.update(over)
        return profile(notify={"backend": "smtp", "smtp": s})

    def test_it_reads_the_one_named_item_at_send_time_and_sends(self):
        self.env(_HAYFIND_SECURITY=self.stand_in("security-stand-in"), _OUT="pw-from-the-stand-in\n")
        res = notify.alert("report", "the report", "body text", attachments=[("r.pdf", b"%PDF", "application/pdf")],
                           profile=self.prof())
        self.assertEqual(res, "sent")
        self.assertEqual(self.calls(), [["find-generic-password", "-s", "hayfind-test-smtp", "-a", "alice@example.org",
                                         "-w"]])
        self.assertEqual(self.sink["opened"], ("smtp.example.org", 587, "starttls", notify.SMTP_TIMEOUT))
        self.assertEqual(self.sink["login"], ("alice@example.org", "pw-from-the-stand-in"))
        msg = self.sink["msg"]
        self.assertEqual((msg["Subject"], msg["From"], msg["To"]),
                         ("hayfind: the report", "alice@example.org", "bob@example.org, c@example.org"))
        parts = list(msg.iter_attachments())
        self.assertEqual([(p.get_filename(), p.get_content_type(), p.get_content()) for p in parts],
                         [("r.pdf", "application/pdf", b"%PDF")])
        self.assertIn("body text", msg.get_body().get_content())
        self.assertTrue(self.sink.get("quit"))
        self.assertNotIn("pw-from-the-stand-in", json.dumps(self.logged()))

    def test_ssl_port_user_and_no_login_without_a_service(self):
        self.env(_HAYFIND_SECURITY=self.stand_in("security-stand-in"))
        self.assertEqual(notify.alert("j", "s", "b", profile=self.prof(security="ssl", keychain_service=None,
                                                                         to="one@example.org")), "sent")
        self.assertEqual(self.sink["opened"][1:3], (465, "ssl"))
        self.assertNotIn("login", self.sink)
        self.assertEqual(self.calls(), [], "no service named, no Keychain read")
        self.sink.clear()
        self.env(_OUT="pw")
        self.assertEqual(notify.alert("j", "s2", "b", profile=self.prof(port=2525, user="mailer")), "sent")
        self.assertEqual(self.sink["opened"][1], 2525)
        self.assertEqual(self.calls()[-1][4], "mailer")

    def test_without_a_stand_in_no_password_and_nothing_sent(self):
        res = notify.alert("j", "s", "b", profile=self.prof())
        self.assertEqual(res, "not sent: no password in the Keychain item notify.smtp.keychain_service names")
        self.assertEqual(self.sink, {})

    def test_bad_settings_are_reported(self):
        for over, want in (({"host": None}, "needs host, from and to"), ({"to": []}, "needs host, from and to"),
                           ({"security": "plain"}, "starttls or ssl"), ({"port": "25"}, "a port number"),
                           ({"keychain_service": 5}, "must be a name")):
            res = notify.alert("j", "s-%s" % sorted(over)[0], "b", profile=self.prof(**over))
            self.assertTrue(res.startswith("not sent") and want in res, (over, res))
        self.assertEqual(self.sink, {})

    def test_a_server_error_is_not_sent_and_not_debounced(self):
        import smtplib

        def boom(*a):
            raise smtplib.SMTPAuthenticationError(535, b"no")
        with mock.patch.object(notify, "smtp_connect", boom):
            self.assertTrue(notify.alert("j", "s", "b", profile=self.prof(keychain_service=None)).startswith(
                "not sent: SMTPAuthenticationError"))
        self.assertEqual(notify.alert("j", "s", "b", profile=self.prof(keychain_service=None)), "sent")



class TestSmtpConnection(Base):
    def test_under_fake_models_the_real_connection_refuses_another_host(self):
        import smtplib
        with mock.patch("smtplib.SMTP", side_effect=AssertionError("connected")), \
                mock.patch("smtplib.SMTP_SSL", side_effect=AssertionError("connected")):
            for sec in ("starttls", "ssl"):
                with self.assertRaises(OSError):
                    notify.smtp_connect("smtp.example.org", 587, sec, 5)
        for host in ("127.0.0.1", "127.9.9.9", "localhost", "[::1]"):
            self.assertTrue(notify._loopback(host), host)
        for host in ("127.example.org", "smtp.example.org", "10.0.0.5", "::ffff:8.8.8.8", ""):
            self.assertFalse(notify._loopback(host), host)
        self.assertTrue(smtplib)


PLUGIN = '''
from hayfind import notify
SENT = []


def _send(subject, body, attachments, settings):
    SENT.append((subject, body, [a[0] for a in attachments], dict(settings)))
    return "sent"


NOTIFY_BACKEND = notify.NotifyBackend("pager", _send, subject_prefix="[pager] ")
NOTIFY_BACKENDS = [notify.NotifyBackend("macos", _send), notify.NotifyBackend("Bad Name", _send)]
'''


class TestPlugins(Base):
    def setUp(self):
        super().setUp()
        self.env(HAYFIND_DRY_MAIL="")
        self.plugins = self.dir / "plugins"
        self.plugins.mkdir()
        (self.plugins / "pager_backend.py").write_text(PLUGIN)

    def sent(self):
        from hayfind import registry
        (mod, _), = registry.load_plugin_modules([str(self.plugins)])
        return mod.SENT

    def test_a_plugin_backend_is_found_and_gets_its_settings(self):
        prof = profile(notify={"backend": "pager", "pager": {"channel": 7}}, plugin_paths=[str(self.plugins)])
        self.assertEqual(notify.alert("job", "j", "b", attachments=[("a.txt", b"x", "text/plain")], profile=prof), "sent")
        self.assertEqual(self.sent()[-1][0], "[pager] j")
        self.assertEqual(self.sent()[-1][2:], (["a.txt"], {"channel": 7}))

    def test_a_plugin_cant_take_a_built_in_name(self):
        self.env(_HAYFIND_OSASCRIPT=self.stand_in("osascript-stand-in"))
        prof = profile(notify={"backend": "macos"}, plugin_paths=[str(self.plugins)])
        self.assertEqual(notify.alert("job", "j", "b", profile=prof), "sent")
        self.assertEqual(len(self.calls()), 1, "the built-in macos backend ran")
        _, problems = notify.find_backend("pager", [str(self.plugins)])
        self.assertTrue(any("refused: macos is a built-in" in p for p in problems), problems)
        self.assertTrue(any("lowercase name" in p for p in problems), problems)

    def test_a_plugin_that_fails_to_import_leaves_the_alert_logged(self):
        (self.plugins / "broken.py").write_text("raise RuntimeError('boom')\n")
        prof = profile(notify={"backend": "pager"}, plugin_paths=[str(self.plugins)])
        self.assertEqual(notify.alert("job", "j", "b", profile=prof), "sent")       # pager still loads
        (self.plugins / "pager_backend.py").unlink()
        res = notify.alert("job", "k", "b", profile=prof)
        self.assertTrue(res.startswith("not sent: ") and "failed to import" in res and "no notify backend called pager" in res, res)


class TestCommandLine(Base):
    def run_notify(self, prof, subject, **env):
        p = self.dir / "profile.json"
        p.write_text(json.dumps(dict({"contract": "profile", "contract_version": 1}, **prof)))
        e = {"HOME": str(self.dir), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "HAYFIND_HOME": str(self.home), "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "",
             "HAYFIND_PROFILE": str(p), "PYTHONDONTWRITEBYTECODE": "1"}
        e.update(env)
        return subprocess.run([PY, "-I", "-B", str(LIBEXEC / "hayfind-run"), "notify", "job", subject, "body"], env=e,
                              capture_output=True, text=True, timeout=60)

    def test_exit_codes_through_hayfind_run(self):
        r = self.run_notify({"notify": {"backend": "none"}}, "one")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "sent"), r.stderr)
        r = self.run_notify({"notify": {"backend": "log"}}, "two")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "sent"), r.stderr)
        self.assertEqual(self.logged()[-1]["subject"], "hayfind: two")
        r = self.run_notify({}, "three")                                 # the default: macos, nothing posted
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the notification failed", r.stdout)
        self.assertEqual(self.logged()[-1]["backend"], "macos")
        r = self.run_notify({"notify": {"backend": "log"}}, "four", HAYFIND_DRY_MAIL="1")
        self.assertEqual(r.stdout.strip(), "dry run")
        r = self.run_notify({"notify": {"backend": "log"}}, "two")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "debounced"))


class TestCollectAndFreshness(unittest.TestCase):
    def test_collect_notes_an_alert_that_didnt_go_out(self):
        try:
            from hayfind import collect
        except ImportError as e:                         # no guard lists here (as in a deploy without them)
            self.skipTest(str(e))
        from hayfind import common as C
        seen = []
        with mock.patch.object(C, "log_event", lambda kind, **f: seen.append((kind, f))), \
                mock.patch.object(notify, "alert", return_value="not sent: no route"):
            collect._alert("collect", "a subject", "a body")
        self.assertEqual([k for k, _ in seen], ["alert", "alert-failed"])
        self.assertEqual(seen[1][1]["error"], "not sent: no route")
        seen.clear()
        with mock.patch.object(C, "log_event", lambda kind, **f: seen.append((kind, f))), \
                mock.patch.object(notify, "alert", return_value="sent"):
            collect._alert("collect", "a subject", "a body")
        self.assertEqual([k for k, _ in seen], ["alert"])

    def test_the_freshness_check_materialises_what_notify_imports(self):
        tree = ast.parse((PKG / "notify.py").read_text())
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "hayfind"
                for a in n.names}
        self.assertTrue({"common", "config", "registry"} <= mods, mods)
        text = (LIBEXEC / "freshness_check.sh").read_text()
        loop = text[text.index("\nfor f in "):text.index('  materialise "$f"')]
        for m in sorted(mods):
            self.assertIn('"$PKG/%s.py"' % m, loop, m)


if __name__ == "__main__":
    unittest.main()
