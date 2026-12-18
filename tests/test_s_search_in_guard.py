"""test_s_search_in_guard.py: what the command line and the server do with an `--in` folder near a credential store,
on the standard library alone.

    scripts/run-tests.sh test_s_search_in_guard

The command line sends each folder made absolute and normalised as text (no disk, no guard): `<root>/lnk/../x` goes
as `<root>/x`, never a path the kernel would follow through a link into a store, and the "no such folder now" note
asks the disk about that sent folder only, after an ok answer. The server's judgement of a folder (the guard, links,
case, the roots) is tested in test_s_infolder; here, only the server's refusal with no roots.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import is_temp, require_temp_home   # noqa: E402

require_temp_home("test_s_search_in_guard")

from hayfind import common as C             # noqa: E402
from hayfind import cli, client, cmd_search, guard, server   # noqa: E402

if not is_temp(guard.HOME_DIR):                 # the tests below make and remove $HOME/.ssh: only in a temp home
    raise SystemExit("test_s_search_in_guard refuses to run with the guard's home %s outside the temp folders: "
                     "give HOME a temp folder" % guard.HOME_DIR)


def make_store(case, *subs):
    """$HOME/.ssh with `subs` made under it, removed again at the end only when this test created it (a .ssh that
    was there before is never touched; the folders made inside it are removed one by one)."""
    store = Path(guard.HOME_DIR) / ".ssh"
    if not store.exists():
        store.mkdir()
        case.addCleanup(shutil.rmtree, str(store), True)
    for sub in subs:
        d = store
        for part in Path(sub).parts:
            d = d / part
            if not d.exists():
                d.mkdir()
                case.addCleanup(shutil.rmtree, str(d), True)
    return store


class Base(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ing-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.r1 = self.base / "one"
        self.r1.mkdir()
        idx = C.P.index_db
        if not idx.exists():
            idx.parent.mkdir(parents=True, exist_ok=True)
            idx.write_bytes(b"")
            self.addCleanup(lambda: idx.unlink() if idx.exists() else None)
        for p in (mock.patch.object(C, "ROOT_PATHS", (self.r1,)), mock.patch.object(C, "FIRST_ROOT", self.r1)):
            p.start()
            self.addCleanup(p.stop)


class TestMissingFolderNote(Base):
    """The "no such folder now" note stats the folder the command line sent, never the folder as typed."""

    def run_search(self, folder, answer):
        handlers = {}
        a = cli.parser(handlers).parse_args(["search", "quokka", "--exact", "--no-log", "--in", str(folder)])
        touched, err, sent = [], io.StringIO(), []
        real_stat, real_lstat = os.stat, os.lstat

        def spy(real):
            def f(p, *x, **k):
                touched.append(str(p))
                return real(p, *x, **k)
            return f

        def request(op, **kw):
            sent.append(kw["scope"]["paths"])
            return dict(answer)
        with mock.patch("os.stat", spy(real_stat)), mock.patch("os.lstat", spy(real_lstat)), \
                mock.patch.object(client, "request", request), \
                mock.patch.object(client, "format_results", lambda resp, j: "shown"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            try:
                handlers["search"](a)
            except SystemExit:
                pass
        return touched, err.getvalue(), sent

    def ok(self, folder):
        return {"ok": True, "results": [], "notes": [], "mode_used": "exact", "paths": [str(folder)]}

    def test_dotdot_after_a_link_into_a_store_touches_nothing_in_the_store(self):
        store = make_store(self, "keys", "id_rsa")            # id_rsa: what the typed path would reach through the link
        (self.r1 / "lnk").symlink_to(store / "keys")
        sent_folder = self.r1 / "id_rsa"                      # the text, dots folded: what the server is sent
        touched, err, sent = self.run_search(self.r1 / "lnk" / ".." / "id_rsa", self.ok(sent_folder))
        self.assertEqual(sent, [[str(sent_folder)]])
        self.assertEqual([t for t in touched if t.startswith(str(store))], [])
        self.assertEqual([t for t in touched if "/lnk/.." in t], [])
        self.assertIn("no such folder now", err)              # judged as <root>/id_rsa, which is not there

    def test_a_missing_folder_under_a_root_is_noted_once(self):
        gone = self.r1 / "Shared" / "gone"
        touched, err, sent = self.run_search(gone, self.ok(gone))
        self.assertEqual(err.count("note: --in %s: no such folder now" % gone), 1, err)

    def test_an_existing_folder_is_not_noted(self):
        (self.r1 / "Shared").mkdir()
        self.assertNotIn("no such folder", self.run_search(self.r1 / "Shared", self.ok(self.r1 / "Shared"))[1])

    def test_an_existing_file_is_not_noted(self):
        (self.r1 / "a.md").write_text("quokka\n", encoding="utf-8")     # --in naming a file: that one document
        self.assertNotIn("no such folder", self.run_search(self.r1 / "a.md", self.ok(self.r1 / "a.md"))[1])

    def test_nothing_is_noted_after_a_refusal(self):
        gone = self.r1 / "Shared" / "gone"
        touched, err, sent = self.run_search(gone, {"ok": False, "error": "refused", "detail": "--in x is refused"})
        self.assertNotIn("no such folder", err)
        self.assertEqual([t for t in touched if t == str(gone)], [])


class TestNoRoots(Base):
    def test_the_refusal_never_names_the_placeholder(self):
        srv = server.Server("bind", None, None, 600, 5, 0, 0)
        with mock.patch.object(C, "ROOT_PATHS", ()), mock.patch.object(C, "FIRST_ROOT", C.NO_ROOT):
            r = srv._search({"v": 1, "op": "search", "query": "q", "mode": "exact",
                             "scope": {"paths": [str(self.base / "elsewhere")]}})
        self.assertEqual((r["ok"], r["error"]), (False, "refused"), r)
        self.assertNotIn("/nonexistent", r["detail"])
        self.assertIn("none in the profile", r["detail"])


if __name__ == "__main__":
    unittest.main()
