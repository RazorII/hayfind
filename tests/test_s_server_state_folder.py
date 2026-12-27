"""test_s_server_state_folder.py: the search server's locks make nothing when the state folder is gone, on
/usr/bin/python3.

    scripts/run-tests.sh test_s_server_state_folder

The server takes run/collect.lock, and for a page run/pages.lock, while it answers a forget (_try_lock). The run
folder is made through statefolder.make(), as the other commands make theirs: never the state folder itself. So a
state folder removed while a forget holds the server isn't made again, and the forget is answered as an internal
error in the one wording for a missing state folder; with the state folder there, run/ is made 0700, and closed to
0700 when it was left open, and a lock another process holds is still None.
Every path here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import fcntl
import json
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from _harness import SRC as _SRC, require_temp_home  # noqa: E402,F401  (puts the package on sys.path)

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-ss-", dir="/tmp"))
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
os.environ.pop("HAYFIND_FAKE_PEER_UID", None)
require_temp_home("test_s_server_state_folder")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

from hayfind import common as C            # noqa: E402
from hayfind import removal                # noqa: E402
from hayfind import server                 # noqa: E402
from hayfind import statefolder as SF      # noqa: E402

OWNER = os.geteuid()
SHED = "file:yard/shed.md"
PAGE = "page:https://example.com/garden"


def mode(path):
    return stat.S_IMODE(os.lstat(str(path)).st_mode)


def add_doc(db, doc_id, source, path):
    now = C.now_iso()
    text = "The heron lantern hangs behind the violet shed."
    db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key, "
               "state, first_seen, last_seen, n_chunks, extra) VALUES (?,?,'shed','2026-05-10',?,'2026-05-10',?,?,"
               "'k','live',?,?,1,'{}')", (doc_id, source, "2026-05-10T10:00:00+00:00", path, C.sha256_text(doc_id),
                                         now, now))
    cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,0,'2026-05-10',NULL,?,?)",
                     (doc_id, text, C.sha256_text(text)))
    db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(text)))


class TestServerStateFolder(unittest.TestCase):
    def setUp(self):
        if os.path.isdir(str(C.HOME)):
            shutil.rmtree(str(C.HOME))
        os.makedirs(str(C.HOME), mode=0o700)
        self.addCleanup(os.makedirs, str(C.HOME), 0o700, True)
        self.parent = os.path.dirname(str(C.HOME))
        self.siblings = sorted(os.listdir(self.parent))

    def assertGone(self):
        self.assertFalse(os.path.lexists(str(C.HOME)), "the state folder was made again")
        self.assertEqual(sorted(os.listdir(self.parent)), [n for n in self.siblings if n != C.HOME.name])

    def test_a_lock_without_the_state_folder_makes_nothing(self):
        shutil.rmtree(str(C.HOME))
        for path in (C.P.collect_lock, C.P.run / "pages.lock"):
            with self.subTest(lock=path.name):
                with self.assertRaises(SF.Missing) as cm:
                    removal.try_lock(path)
                self.assertEqual(str(cm.exception), SF.missing_text(C.HOME))
                self.assertGone()

    def test_a_forget_whose_state_folder_goes_makes_nothing(self):
        real = removal.try_lock
        for doc_id, nth in ((SHED, 1), (PAGE, 1), (PAGE, 2)):
            with self.subTest(doc=doc_id, at_lock=nth):
                if os.path.lexists(str(C.HOME)):                # each subtest from a fresh state folder and index
                    shutil.rmtree(str(C.HOME))
                os.makedirs(str(C.HOME), mode=0o700)
                db = C.open_index()
                add_doc(db, SHED, "file", "yard/shed.md")
                add_doc(db, PAGE, "page", "https://example.com/garden")
                db.commit()
                db.close()
                srv = server.Server("bind", None, None, 600, 5, 0, 0)
                calls = []

                def stand_in(path, _nth=nth):
                    """The forget holds the server; the state folder goes before its `_nth` lock."""
                    calls.append(path.name)
                    if len(calls) == _nth:
                        shutil.rmtree(str(C.HOME))
                    return real(path)

                with mock.patch.object(removal, "try_lock", stand_in):
                    resp = json.loads(json.dumps(srv.dispatch({"v": 1, "op": "forget", "doc_id": doc_id}, OWNER)))
                self.assertEqual(len(calls), nth, calls)
                self.assertEqual((resp.get("ok"), resp.get("error")), (False, "internal"), resp)
                self.assertEqual(resp.get("detail"), "Missing: " + SF.missing_text(C.HOME))
                self.assertGone()

    def test_with_the_state_folder_run_is_made_0700_and_closed_when_left_open(self):
        old = os.umask(0o022)
        try:
            fd = removal.try_lock(C.P.collect_lock)
        finally:
            os.umask(old)
        self.assertIsNotNone(fd)
        removal.release(fd)
        self.assertEqual(mode(C.P.run), 0o700)
        os.chmod(str(C.P.run), 0o755)
        fd = removal.try_lock(C.P.run / "pages.lock")
        self.assertIsNotNone(fd)
        removal.release(fd)
        self.assertEqual(mode(C.P.run), 0o700)
        self.assertEqual(mode(C.HOME), 0o700)

    def test_a_lock_another_holder_has_is_none(self):
        fd = removal.try_lock(C.P.collect_lock)
        try:
            self.assertIsNone(removal.try_lock(C.P.collect_lock))
        finally:
            removal.release(fd)
        again = removal.try_lock(C.P.collect_lock)
        self.assertIsNotNone(again)
        removal.release(again)
        with open(str(C.P.collect_lock), "rb") as f:            # released: anyone may take it now
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


if __name__ == "__main__":
    unittest.main()
