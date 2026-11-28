"""test_s_profile_notify_pages.py: the notifier's and the page fetcher's settings reach them from a profile FILE.

A Profile built by hand can hold any key; a profile file keeps only what config.SCHEMA knows. These tests write
the keys to a file, load it with config.load and check that each one takes effect: notify.subject_prefix,
notify.smtp (sent through a stand-in server, its one named Keychain item read through a stand-in tool), a plug-in
backend's notify.<name>, pages.user_agent, pages.fetcher and pages.helper_python; that bad values are refused at
load; and that effective() carries them.

No real mail, Keychain read or network: the SMTP connection is replaced, and under HAYFIND_FAKE_MODELS=1 the Mac's
tools run only as stand-ins.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
from _harness import SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir():
    sys.path.insert(1, str(SWEEP_DIR))

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_profile_notify_pages")

from hayfind import config               # noqa: E402
from hayfind import fetch as L           # noqa: E402
from hayfind import notify               # noqa: E402

SECURITY = """#!/usr/bin/python3 -I
import json, os, sys
with open(os.environ["_REC"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.write("pw-from-the-stand-in\\n")
"""

SMTP = {"host": "127.0.0.1", "port": 2525, "security": "starttls", "from": "a@example.org",
        "to": ["b@example.org", "c@example.org"], "user": "a@example.org", "keychain_service": "test-mail-service"}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-pf-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        self.home = self.dir / "state"
        self.home.mkdir(mode=0o700)
        self.rec = self.dir / "calls.jsonl"
        sec = self.dir / "security-stand-in"
        sec.write_text(SECURITY)
        sec.chmod(0o755)
        p = mock.patch.dict(os.environ, {"HAYFIND_HOME": str(self.home), "_REC": str(self.rec),
                                         "_HAYFIND_SECURITY": str(sec), "_HAYFIND_OSASCRIPT": ""})
        p.start()
        self.addCleanup(p.stop)

    def write(self, **data):
        p = self.dir / "profile.json"
        p.write_text(json.dumps(dict({"contract": "profile", "contract_version": 1}, **data)))
        return p

    def load(self, **data):
        prof = config.load(str(self.write(**data)))
        self.assertEqual(prof.warnings, (), "no key was dropped")
        return prof


class FakeSMTP(object):
    def __init__(self, sink, *a):
        self.sink = sink
        sink["opened"] = a

    def login(self, user, password):
        self.sink["login"] = (user, password)

    def send_message(self, msg):
        self.sink["msg"] = msg

    def quit(self):
        pass


class TestNotifyFromAFile(Base):
    def test_smtp_sends_with_the_files_settings(self):
        prof = self.load(notify={"backend": "smtp", "subject_prefix": "[idx] ", "smtp": SMTP})
        sink = {}
        with mock.patch.dict(os.environ, {"HAYFIND_DRY_MAIL": ""}), \
                mock.patch.object(notify, "smtp_connect", lambda *a: FakeSMTP(sink, *a)):
            self.assertEqual(notify.alert("job", "from a file", "b", profile=prof), "sent")
        self.assertEqual(sink["opened"][:3], ("127.0.0.1", 2525, "starttls"))
        self.assertEqual(sink["login"], ("a@example.org", "pw-from-the-stand-in"))
        self.assertEqual(sink["msg"]["Subject"], "[idx] from a file")
        self.assertEqual(sink["msg"]["To"], "b@example.org, c@example.org")
        (argv,) = [json.loads(x) for x in self.rec.read_text().splitlines()]
        self.assertEqual(argv, ["find-generic-password", "-s", "test-mail-service", "-a", "a@example.org", "-w"])

    def test_the_profile_file_reaches_the_notifier_when_loaded_by_itself(self):
        p = self.write(notify={"backend": "log", "subject_prefix": "[idx] "})
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(p), "HAYFIND_DRY_MAIL": ""}):
            self.assertEqual(notify.alert("job", "j", "b"), "sent")
        line = json.loads((self.home / "logs" / "alerts.jsonl").read_text().splitlines()[-1])
        self.assertEqual(line["subject"], "[idx] j")

    def test_a_plugin_backends_settings(self):
        prof = self.load(notify={"backend": "pager", "pager": {"channel": 7, "nested": {"x": [1]}}})
        st, note = notify.settings_from(prof)
        self.assertEqual((st["backend"], st["notify"]["pager"], note), ("pager", {"channel": 7, "nested": {"x": [1]}}, ""))

    def test_bad_values_are_refused_at_load(self):
        for notify_conf in ({"smtp": dict(SMTP, port=0)}, {"smtp": dict(SMTP, security="tls")},
                            {"smtp": dict(SMTP, to=[])}, {"smtp": dict(SMTP, host=" ")},
                            {"smtp": dict(SMTP, keychain_service="")}, {"subject_prefix": 7}, {"pager": "on"}):
            with self.assertRaises(config.ProfileError, msg=notify_conf) as cm:
                config.load(str(self.write(notify=notify_conf)))
            self.assertEqual(cm.exception.code, "bad_value")

    def test_an_unknown_smtp_key_is_dropped_with_a_warning(self):
        prof = config.load(str(self.write(notify={"smtp": dict(SMTP, pasword="x")})))
        self.assertEqual(prof.warnings, ("unknown key notify.smtp.pasword (ignored)",))
        self.assertNotIn("pasword", prof.get("notify.smtp"))


class TestPagesFromAFile(Base):
    def test_user_agent_fetcher_and_helper(self):
        prof = self.load(pages={"fetch": True, "user_agent": "probe-agent/1 (+https://example.org)",
                                "fetcher": "plain", "helper_python": "~/bin/python3"})
        st = L.load_settings(prof)
        self.assertEqual((st.fetch, st.user_agent, st.fetcher), (True, "probe-agent/1 (+https://example.org)", "plain"))
        self.assertEqual(st.helper_python, str(Path(os.environ["HOME"]) / "bin" / "python3"))

    def test_unset_they_are_the_cores_own(self):
        st = L.load_settings(self.load(pages={"fetch": True}))
        self.assertEqual((st.user_agent, st.fetcher, st.helper_python), (L.UA, None, None))

    def test_bad_values_are_refused_at_load(self):
        for pages in ({"user_agent": "two\nlines"}, {"user_agent": ""}, {"user_agent": "x" * 201},
                      {"fetcher": "Plain"}, {"fetcher": "x" * 25}, {"helper_python": "bin/python3"}):
            with self.assertRaises(config.ProfileError, msg=pages) as cm:
                config.load(str(self.write(pages=pages)))
            self.assertEqual(cm.exception.code, "bad_value")


class TestEffective(Base):
    def test_effective_carries_them(self):
        prof = self.load(notify={"subject_prefix": "[idx] "},
                         pages={"user_agent": "probe-agent/1", "fetcher": "plain", "helper_python": "~/bin/python3"})
        eff = config.effective(prof)
        self.assertEqual((eff["notify.subject_prefix"], eff["pages.user_agent"], eff["pages.fetcher"]),
                         ("[idx] ", "probe-agent/1", "plain"))
        self.assertTrue(eff["pages.helper_python"].endswith("/bin/python3"))
        self.assertTrue(os.path.isabs(eff["pages.helper_python"]))
        blank = config.effective(self.load())
        self.assertEqual([blank[k] for k in ("notify.subject_prefix", "pages.user_agent", "pages.fetcher",
                                             "pages.helper_python")], [None] * 4)


if __name__ == "__main__":
    unittest.main()
