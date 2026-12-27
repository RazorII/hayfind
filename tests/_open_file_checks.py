"""_open_file_checks.py: a file guard.safe_open hands over is the one its rules said yes to, which test_s_open_file
(/usr/bin/python3) and test_v_open_file (the venv) both run, each on its own interpreter.

A folder on the way changes places with one that is left out, or that the deny list refuses, just before the file is
opened, and is put back just before one of the looks at the disk that follow, each of them in turn: whichever it is,
nothing of the other folder's file is read. (One that stays where it was put is another matter: what's in it lies in the
indexed folder from then on.) Every file and folder here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from unittest import mock

from _harness import require_temp_home  # noqa: E402

require_temp_home("test_s_open_file")

from hayfind import guard as G              # noqa: E402
from hayfind import locations as L          # noqa: E402

LOOKS = ("lstat", "stat", "fstat", "open", "readlink", "scandir", "listdir")


class PutBackChecks(object):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="hf-of-", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.top = self.home + "/Top"
        for rel in ("In/Deep/a.md", "Old/Deep/a.md", "Old/a.md", "Keys/Deep/a.md"):
            os.makedirs(os.path.dirname(self.top + "/" + rel), exist_ok=True)
            with open(self.top + "/" + rel, "w", encoding="utf-8") as f:
                f.write("good" if rel.startswith("In/") else "never")
        self.file = self.top + "/In/Deep/a.md"
        deny = mock.patch.object(G, "CRED_PATHS", list(G.CRED_PATHS) + [self.top + "/Keys"])
        deny.start()
        self.addCleanup(deny.stop)

    def rules(self):
        s = {"locations": [{"path": self.top, "index": True}, {"path": self.top + "/Old", "index": False}],
             "id_roots": [self.top], "contract_version": 2, "exclude.marker_file": ".hayfind-ignore"}
        return L.Rules(L.settings(s.get, {"HOME": self.home}))

    def change_places(self, a, b):
        os.rename(a, self.home + "/aside")
        os.rename(b, a)
        os.rename(self.home + "/aside", b)

    def read(self, way, a, b, back_at):
        """(what a read gives, whether they were put back during it): `a` and `b` change places just before the open
        that reads, and are put back just before the look number `back_at` after it."""
        real, seen = {n: getattr(os, n) for n in LOOKS}, []
        state = {"out": False, "quiet": False}

        def change(out):
            state["quiet"] = True
            self.change_places(a, b)
            state["quiet"], state["out"] = False, out

        def look(n):
            def f(*args, **k):
                if not state["quiet"]:
                    if seen:
                        if len(seen) == back_at:
                            change(False)
                        seen.append(n)
                    elif n == "open" and args[1] == os.O_RDONLY | G._NOFOLLOW and args[0] == self.file:
                        change(True)
                        seen.append(n)
                return real[n](*args, **k)
            return f
        rules = self.rules()
        try:
            with mock.patch.multiple(os, **{n: look(n) for n in LOOKS}):
                with G.safe_open(self.file, "rb", **{way: rules}) as fh:
                    state["quiet"] = True
                    got = fh.read()
        except (G.Refused, G.Changed):
            got = None
        finally:
            state["quiet"] = True
            if state["out"]:
                self.change_places(a, b)
        self.assertTrue(seen, "the open that reads wasn't seen")
        return got, len(seen) > back_at

    def test_nothing_of_the_other_folders_file_is_read(self):
        with mock.patch.object(G.C, "ROOTS", {"file": (self.top,)}):
            for way in ("rules", "out"):
                with G.safe_open(self.file, "rb", **{way: self.rules()}) as fh:
                    self.assertEqual(fh.read(), b"good")
                for a, b in (("In", "Old"), ("In/Deep", "Old/Deep"), ("In", "Keys"), ("In/Deep/a.md", "Old/a.md")):
                    with self.subTest(way=way, a=a, b=b):
                        a, b = self.top + "/" + a, self.top + "/" + b
                        read, at = [], 1
                        while True:
                            got, back = self.read(way, a, b, at)
                            if not back:                 # no look so late: every one before it had its turn
                                break
                            if got is not None:
                                read.append((at, got))
                            at += 1
                        self.assertGreater(at, 5)
                        self.assertEqual(read, [], "of %d looks" % (at - 1))
