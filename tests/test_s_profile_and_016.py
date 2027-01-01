"""test_s_profile_and_016.py: the profile between this version and the real 0.1.6, there and back, and a mistyped folder
followed by a command that writes the profile.

HAYFIND_TEST_OLD_WHEEL names the published 0.1.6 wheel; without it the tests that need it skip. Everything is in a
throwaway home, with invented files.

    scripts/run-tests.sh test_s_profile_and_016
"""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import subprocess
import unittest
import zipfile

from _harness import SRC, require_temp_home       # noqa: E402

require_temp_home("test_s_profile_and_016")
from hayfind import config                        # noqa: E402
from hayfind import profile_store as S            # noqa: E402
from test_s_cmd_tier import PY, World             # noqa: E402

WHEEL = os.environ.get("HAYFIND_TEST_OLD_WHEEL")
NEW_KEYS = {"schedule.big": "night", "schedule.new": "now", "schedule.night": "01:00-05:00", "scans.answer": "pdf",
            "names.search": True, "archives": False, "suggest.share": "names", "order.first": ["~/Papers", "notes"]}


class Both(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        self.home = str(self.w.home)
        self.papers = os.path.join(self.home, "Papers")
        os.makedirs(self.papers)
        self.path = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "small",
                                          "roots": [self.papers], "later": {"a": 1}})

    def run_(self, src, code, ok=True):
        head = "import json, os, sys; sys.path[:0] = [%r]\n" % str(src)
        env = self.w.env(self.path)
        env.pop("HAYFIND_FIRST_ROOT", None)              # the runner's: here the profile's roots count
        r = subprocess.run([PY, "-I", "-B", "-c", head + code], env=env, timeout=180, capture_output=True, text=True)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return r

    def data(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def ids(self):
        with sqlite3.connect(str(self.w.state / "index.db")) as db:
            return {r[0] for r in db.execute("SELECT path FROM documents WHERE state = 'live'")}

    def says_yes(self):
        return json.loads(self.run_(SRC, "from hayfind import profile_store as S\n"
                                         "print(json.dumps(S.accepted() == S.rules_now()))").stdout)


@unittest.skipUnless(WHEEL, "HAYFIND_TEST_OLD_WHEEL names no 0.1.6 wheel")
class TestWithTheReal016(Both):
    def setUp(self):
        Both.setUp(self)
        self.old = os.path.join(str(self.w.base), "old")
        with zipfile.ZipFile(WHEEL) as z:
            z.extractall(self.old)
        out = self.run_(self.old, "import hayfind; print(hayfind.__version__, hayfind.__file__)").stdout.split()
        self.assertEqual(out[0], "0.1.6")
        self.assertTrue(out[1].startswith(self.old), out)
        self.rows = [{"path": "~", "index": True}, {"path": "~/Library/Mobile Documents", "index": True},
                     {"path": "~/Papers/no", "index": False}]

    def move(self):
        """The folders become rows, and every new key gets a value, through this version's writer."""
        self.run_(SRC, "from hayfind import profile_store as S\n"
                       "def change(d):\n"
                       "    d.pop('roots'); d.update(locations=%r, id_roots=['~'], sources={'apple_notes': True})\n"
                       "    for k, v in %r.items(): S._put_in(d, k, v)\n"
                       "    return d\n"
                       "assert S.mutate(change, 'test', seen=S.read(), yes=True).old_form\n" % (self.rows, NEW_KEYS))
        return self.data()

    def load(self, src):
        return json.loads(self.run_(src, "from hayfind import config as c\np = c.load()\nprint(json.dumps([p.data if "
                                         "not callable(getattr(p, 'data', None)) else p.data(), list(p.warnings)]))"
                                    ).stdout)

    def test_the_old_version_refuses_rows_and_reads_the_file_for_going_back(self):
        was = self.move()
        r = self.run_(self.old, "from hayfind import config; config.load()", ok=False)
        self.assertIn("newer_version", r.stderr)
        os.replace(str(self.w.state / S.OLD_FORM), str(self.path))
        data, warnings = self.load(self.old)
        self.assertEqual((data["schedule"]["policy"], [os.path.realpath(p) for p in data["roots"]]),
                         ("idle", [os.path.realpath(self.home)]))
        self.assertTrue(any("going_back" in w for w in warnings), warnings)
        for k in NEW_KEYS:
            self.assertEqual(config.at(self.data(), k), NEW_KEYS[k])
        # every setting this version has and 0.1.6 doesn't was tried, but for the folder keys
        out = self.run_(self.old, "from hayfind import config as c\nprint(json.dumps(list(c.SCHEMA)))").stdout
        had = json.loads(out)
        new = {k for k, f in config.SCHEMA.items() if k not in had and "object" not in f.types}
        self.assertEqual(new - set(config.FOLDER_KEYS), set(NEW_KEYS))
        self.assertEqual(self.load(SRC)[0]["locations"], was["locations"])

    def test_the_old_versions_own_writes_come_along_and_nothing_else_changes(self):
        was = self.move()
        os.replace(str(self.w.state / S.OLD_FORM), str(self.path))
        self.run_(self.old, "from hayfind import cmd_tier as X; X.set_tier('medium')")
        self.run_(self.old, "from hayfind import setup as X; from pathlib import Path\n"
                            "print(X.add_roots(Path(os.environ['HAYFIND_PROFILE']), ['/Volumes/Box/New']))")
        self.assertIn(S.MARK, self.data())
        before = self.data()
        got = self.load(SRC)[0]
        self.assertEqual(self.data(), before)
        self.assertEqual(got["locations"], was["locations"] + [{"path": "/Volumes/Box/New", "index": True}])
        self.assertEqual((got["tier"], got["sources"]["apple_notes"]), ("medium", True))
        self.assertFalse(self.says_yes())
        self.run_(SRC, "from hayfind import cmd_tier as X; X.set_tier('small')")
        now = self.data()
        self.assertEqual({k: now[k] for k in ("contract_version", "locations", "id_roots", "sources", "later")},
                         dict({k: was[k] for k in ("contract_version", "id_roots", "sources", "later")},
                              locations=got["locations"]))
        self.assertFalse(set(now) & {S.MARK, "roots"})

    def collect(self):
        self.run_(self.old, "from hayfind import collect; sys.exit(collect.main(['--incremental']) or 0)")

    def forget(self, name):
        """What the server of either version writes for a file."""
        with contextlib.closing(sqlite3.connect(str(self.w.state / "index.db"))) as db:
            db.execute("DELETE FROM chunks WHERE doc_id = ?", ("file:" + name,))
            db.execute("DELETE FROM documents WHERE doc_id = ?", ("file:" + name,))
            db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, 'then')", (name, "file:" + name))
            db.commit()

    def test_a_forgotten_file_stays_forgotten_there_and_back(self):
        work = os.path.join(self.papers, "Work")
        os.makedirs(work)
        for name in ("a", "b", "c"):
            p = os.path.join(work, name + ".md")
            with open(p, "w") as f:
                f.write("# %s\n\nThe copper kettle hums.\n" % name)
            os.utime(p, (1.7e9, 1.7e9))
        self.collect()
        self.assertEqual(self.ids(), {"Work/a.md", "Work/b.md", "Work/c.md"})
        self.run_(SRC, "from hayfind import profile_store as S\n"
                       "def change(d):\n"
                       "    r = d.pop('roots')\n"
                       "    d.update(locations=[{'path': r[0] + '/Work', 'index': True}], id_roots=r)\n"
                       "    return d\n"
                       "S.mutate(change, 'test', seen=S.read(), yes=True)")
        self.forget("Work/a.md")
        renew = "from hayfind import profile_store as S; assert S.renew_old_form()[:2] == (True, True)"
        told = ("from hayfind import profile_store as S; got = S.forgotten_in_016(); "
                "print(json.dumps(got and got.names))")
        self.run_(SRC, renew)
        os.replace(str(self.w.state / S.OLD_FORM), str(self.path))
        self.collect()
        self.assertEqual(self.ids(), {"b.md", "c.md"})   # read under new names, and the forgotten one isn't
        self.forget("b.md")
        self.collect()
        self.assertEqual(self.ids(), {"c.md"})
        self.assertEqual(json.loads(self.run_(SRC, told).stdout), {"b.md": "Work/b.md"})
        # what the index gets for it, and once more to 0.1.6
        with contextlib.closing(sqlite3.connect(str(self.w.state / "index.db"))) as db:
            db.execute("UPDATE forgotten SET path = 'Work/b.md', doc_id = 'file:Work/b.md' WHERE path = 'b.md'")
            db.commit()
        self.run_(SRC, renew)
        os.replace(str(self.w.state / S.OLD_FORM), str(self.path))
        self.collect()
        self.assertEqual(self.ids(), {"c.md"})
        self.assertEqual(json.loads(self.run_(SRC, told).stdout), {})

    def test_an_unmoved_profile_stays_one_it_reads(self):
        self.run_(SRC, "from hayfind import cmd_tier as X; X.set_tier('medium')")
        data, _w = self.load(self.old)
        self.assertEqual((data["tier"], data["roots"]), ("medium", [self.papers]))


class TestAMistypedFolder(Both):
    """60 documents, a hand edit that names a folder that isn't there, a command that writes the profile, a collect."""

    def setUp(self):
        Both.setUp(self)
        for i in range(60):
            p = os.path.join(self.papers, "note-%02d.md" % i)
            with open(p, "w") as f:
                f.write("# Note %d\n\nThe copper kettle number %d hums.\n" % (i, i))
            os.utime(p, (1.7e9, 1.7e9))                  # a file just written waits for a later run
        self.collect()
        self.had = self.ids()
        self.assertEqual(len(self.had), 60, self.out)

    def collect(self):
        r = self.run_(SRC, "from hayfind import collect; sys.exit(collect.main(['--incremental']) or 0)", ok=False)
        self.out = (r.returncode, r.stdout[-3000:], r.stderr[-3000:])

    def test_nothing_is_removed_and_no_yes_appears(self):
        for how in ("typed", "an older profile"):
            self.run_(SRC, "from hayfind import profile_store as S\n"
                           "S.mutate(lambda d: dict(d, roots=[%r]), 'test', seen=S.read(), yes=True)" % self.papers)
            self.assertTrue(self.says_yes(), how)
            before = self.data()
            wrong = dict(before, roots=[os.path.join(self.home, "Papres")])
            self.write(wrong)
            if how != "typed":                           # one kept from another time, with its file times
                os.utime(str(self.path), (1.7e9, 1.7e9))
            self.run_(SRC, "from hayfind import cmd_tier as X; X.set_tier('%s')"
                           % ("medium" if before["tier"] != "medium" else "small"))
            self.assertFalse(self.says_yes(), how)
            old = self.w.state / S.OLD_FORM
            self.write(dict(self.data(), later={"by": how}))                 # and once more by hand
            self.collect()
            self.assertEqual(json.loads(old.read_text(encoding="utf-8"))["later"], {"by": how})
            self.assertFalse(self.says_yes(), how)
            self.assertEqual(self.ids(), self.had, how)
            self.write(before)


if __name__ == "__main__":
    unittest.main()
