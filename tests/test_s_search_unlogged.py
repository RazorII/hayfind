"""test_s_search_unlogged.py: a search the command line can't classify never enters the log.

    scripts/run-tests.sh test_s_search_unlogged

The command line (on /usr/bin/python3) reads the owner's initiator from the search log module. When that module
can't load there, it can't tell whose search it is, so it must not let the server log it under "unknown": the
request goes out with log=False and the answer carries the note "not logged: searchlog unavailable". With the
module present, the request asks to be logged as before.

stdlib only; runs on /usr/bin/python3 3.9. The server is never reached: client.request is replaced.
"""
from __future__ import annotations

import atexit
import contextlib
import io
import os
import shutil
import tempfile
import unittest
from unittest import mock

from _harness import SWEEP_DIR, require_temp_home, stub_module  # noqa: E402
import sys                                                      # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-su-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("test_s_search_unlogged")

from hayfind import cli                 # noqa: E402
from hayfind import client             # noqa: E402
from hayfind import common as C        # noqa: E402

NOTE = "not logged: searchlog unavailable"


class TestUnloggedSearch(unittest.TestCase):
    def setUp(self):
        idx = C.P.index_db
        self.made = not idx.exists()
        if self.made:
            idx.parent.mkdir(parents=True, exist_ok=True)
            idx.write_bytes(b"")                     # cmd_search only checks that an index exists
            self.addCleanup(lambda: idx.unlink() if idx.exists() else None)

    def search(self, *args):
        calls, shown = [], []

        def fake_request(op, **kw):
            calls.append(dict(kw, op=op))
            return {"ok": True, "results": [], "notes": [], "mode_used": kw.get("mode")}

        def fake_format(resp, as_json):
            shown.append(resp)
            return ""
        handlers = {}
        p = cli.parser(handlers)
        a = p.parse_args(["search"] + list(args))
        err = io.StringIO()
        with mock.patch.object(client, "request", fake_request), \
                mock.patch.object(client, "format_results", fake_format), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(io.StringIO()):
            handlers["search"](a)
        self.assertEqual(len(calls), 1)
        return calls[0], shown[0], err.getvalue()

    def test_without_the_log_module_the_search_goes_unlogged_and_says_so(self):
        for stub in (None, type(sys)("hayfind.searchlog")):     # missing, or without OWNER_INITIATOR
            with self.subTest(stub=stub), stub_module("hayfind.searchlog", stub):
                req, resp, err = self.search("descale", "the", "kettle")
                self.assertIs(req["log"], False)
                self.assertIn(NOTE, resp.get("notes", []))
                self.assertNotIn("logged as initiator", err)

    def test_with_the_log_module_it_is_logged_as_before(self):
        req, resp, err = self.search("descale", "the", "kettle")
        self.assertIs(req["log"], True)
        self.assertNotIn(NOTE, resp.get("notes", []))

    def test_no_log_stays_unlogged_without_the_note(self):
        req, resp, err = self.search("--no-log", "descale")
        self.assertIs(req["log"], False)
        self.assertNotIn(NOTE, resp.get("notes", []))


if __name__ == "__main__":
    unittest.main()
