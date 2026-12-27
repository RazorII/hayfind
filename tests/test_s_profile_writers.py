"""test_s_profile_writers.py: every command that writes the profile, as its own process, through the one writer:
unknown keys stay, a profile that hasn't moved stays version 1, a change made between a command's read and its write is
kept, no command but a shown one says yes, and each write is in the history under its command's name.

    scripts/run-tests.sh test_s_profile_writers
"""
from __future__ import annotations

import json
import os
import subprocess
import unittest

from _harness import SRC, require_temp_home       # noqa: E402

require_temp_home("test_s_profile_writers")
from test_s_cmd_tier import PY, World              # noqa: E402

BASE = {"contract": "profile", "contract_version": 1, "tier": "large", "roots": ["/tmp/nowhere-x"],
        "exclude": {"paths": ["/tmp/nowhere-x/old"], "later": [1]}, "models": {"later": {"a": None}},
        "log": {"later": "x"}, "later": {"deep": [1, {"b": False}]}}
SETUP = "from hayfind import setup as X; print(X.add_roots(PATH, ['/tmp/nowhere-y']))"
WRITERS = {                                        # name in the history: what it runs
    "hayfind profile set-tier": "from hayfind import cmd_tier as X; X.set_tier('medium')",
    "hayfind profile set-reranker": "from hayfind import cmd_tier as X; X.set_reranker('on')",
    "hayfind mcp": "from hayfind import cmd_mcp as X; print(X.add_asker('zed'))",
    "hayfind setup": SETUP,
}
HEAD = "import json, os, sys; sys.path[:0] = [%r]; PATH = os.environ['HAYFIND_PROFILE']\n" % str(SRC)
# another program's write, just before the one under test takes the lock
LATE = """
from hayfind import profile_store as S
real = S._mutate
def late(*a, **k):
    S._mutate = real
    S.mutate(lambda d: dict(d, tags={'depth': 3}, roots=list(d.get('roots') or []) + ['/tmp/nowhere-z']), 'other')
    return real(*a, **k)
S._mutate = late
"""


class TestEveryWriter(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        self.path = self.w.write_profile(BASE)

    def run_(self, code, **extra):
        r = subprocess.run([PY, "-I", "-B", "-c", HEAD + code], env=self.w.env(self.path, **extra), timeout=120,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def store(self, expression):
        code = "from hayfind import profile_store as S; print(json.dumps(%s))" % expression
        return json.loads(self.run_(code).stdout)

    def data(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def unknown(self, d):
        return d["exclude"]["later"], d["models"]["later"], d["log"]["later"], d["later"]

    def test_unknown_keys_and_version_1_stay_and_the_history_names_the_command(self):
        for who, code in WRITERS.items():
            self.path.write_text(json.dumps(BASE), encoding="utf-8")
            self.run_(code)
            now = self.data()
            self.assertNotEqual(now, BASE, who)
            self.assertEqual((self.unknown(now), now["contract_version"]), (self.unknown(BASE), 1), who)
            last = self.store("S.history()")[-1]
            self.assertEqual((last["who"], last["done"], last["yes"]), (who, True, False))
            self.assertIsNone(self.store("S.accepted()"), who)

    def test_the_reranker_is_the_one_of_the_tier_that_stands_when_it_is_written(self):
        self.path.write_text(json.dumps(BASE), encoding="utf-8")
        late = LATE.replace("dict(d, tags={'depth': 3}, roots=list(d.get('roots') or []) + ['/tmp/nowhere-z'])",
                            "dict(d, tier='small')")
        self.assertNotEqual(late, LATE)
        r = subprocess.run([PY, "-I", "-B", "-c", HEAD + late + WRITERS["hayfind profile set-reranker"]],
                           env=self.w.env(self.path), timeout=120, capture_output=True, text=True)
        self.assertIn("has no reranker to turn on", r.stderr)
        self.assertEqual((self.data()["tier"], self.data()["models"]), ("small", BASE["models"]))

    def test_a_write_between_the_read_and_the_write_is_kept(self):
        for who, code in WRITERS.items():
            self.path.write_text(json.dumps(BASE), encoding="utf-8")
            self.run_(code)
            alone = self.data()
            self.path.write_text(json.dumps(BASE), encoding="utf-8")
            self.run_(LATE + code)
            both = self.data()
            self.assertEqual(both.pop("tags"), {"depth": 3}, who)
            self.assertIn("/tmp/nowhere-z", both["roots"], who)
            both["roots"].remove("/tmp/nowhere-z")
            self.assertEqual(both, alone, who)

    def test_the_first_profile_is_never_written_over(self):
        self.path.unlink()
        code = ("from hayfind import setup as X\nprint(X.write_profile(PATH, {'contract': 'profile', "
                "'contract_version': 1, 'tier': 'small'}))")
        self.assertEqual(self.run_(code).stdout, "True\n")
        self.assertEqual((self.data()["tier"], os.stat(str(self.path)).st_mode & 0o777), ("small", 0o600))
        self.path.write_text(json.dumps(BASE), encoding="utf-8")
        self.assertEqual((self.run_(code).stdout, self.data()), ("False\n", BASE))

    def test_setup_says_why_settings_dont_go_together(self):
        check = ("from hayfind import profile_store as S, setup as X\nS.CHECKS = ((('roots',), "
                 "'hayfind.profile_store:no'),)\nS.no = lambda prof: 'these two do not go together'\n"
                 "try: %s\nexcept X.SetupError as e: print(e, e.code == X.EXIT_REFUSED)\n")
        self.assertEqual(self.run_(check % "X.add_roots(PATH, ['/tmp/nowhere-y'])").stdout,
                         "these two do not go together True\n")
        self.assertEqual(self.data(), BASE)
        self.path.unlink()
        self.assertEqual(self.run_(check % ("X.write_profile(PATH, %r)" % BASE)).stdout,
                         "these two do not go together True\n")
        self.assertFalse(self.path.exists())

    def test_a_profile_with_locations(self):
        new = dict(BASE, contract_version=2, locations=[{"path": "/tmp/nowhere-x", "index": True}],
                   id_roots=["/tmp/nowhere-x"])
        for k in ("roots", "exclude"):
            new.pop(k)
        for who, code in WRITERS.items():
            self.path.write_text(json.dumps(new), encoding="utf-8")
            self.run_(code)
            now = self.data()
            self.assertNotEqual(now, new)
            self.assertNotIn("roots", now, who)      # beside the rows it would be read by nobody
            rows = now.pop("locations")
            self.assertEqual(rows[:1], new["locations"], who)
            self.assertEqual([r["index"] for r in rows[1:]], [True] if who == "hayfind setup" else [], who)
            self.assertEqual([now[k] for k in ("contract_version", "id_roots", "later")],
                             [new[k] for k in ("contract_version", "id_roots", "later")], who)

    def test_an_app_that_cant_be_added_never_raises(self):
        code = "from hayfind import cmd_mcp as X; print(X.add_asker('zed'))"
        self.run_(code)
        self.assertEqual(self.run_(code).stdout, "False\n")
        lock = "from hayfind import profile_store as S; S.LOCK_WAIT = 0.1; c = S._locked(PATH); c.__enter__()\n"
        r = self.run_(lock + code.replace("zed", "other"))
        self.assertEqual(r.stdout, "None\n")
        self.assertIn("another program is changing the profile", r.stderr)
        before = self.path.read_bytes()
        os.chmod(str(self.path.parent), 0o500)
        try:
            self.assertEqual(self.run_(code.replace("zed", "other")).stdout, "None\n")
        finally:
            os.chmod(str(self.path.parent), 0o700)
        self.assertEqual(self.path.read_bytes(), before)

    def test_undo_and_history_run_on_a_profile_that_cant_be_used(self):
        for bad in ('{"contract": "profile",', '{"contract": "profile", "contract_version": 9}',
                    '{"contract": "profile", "contract_version": 2}',
                    # the three whose text names `hayfind config undo`: no rows, and no or no usable list for the names
                    '{"contract": "profile", "contract_version": 2, "id_roots": ["~"]}',
                    '{"contract": "profile", "contract_version": 2, "locations": [{"path": "~", "index": true}]}',
                    '{"contract": "profile", "contract_version": 2, "id_roots": 5, '
                    '"locations": [{"path": "~", "index": true}]}'):
            self.path.write_text(bad, encoding="utf-8")
            for word in ("undo", "history"):
                code = ("from hayfind import cli, newcommands as N\nN.UNFINISHED.pop('config %s', None)\n"
                        "N.BODIES['config %s'] = '__main__:body'\n"
                        "def body(a): print(N.line(a), 'hayfind.common' in sys.modules); return 0\n"
                        "sys.exit(cli.main(['config', '%s']))" % (word, word, word))
                self.assertEqual(self.run_(code).stdout, "config %s False\n" % word)
            if '"locations"' in bad or "id_roots" in bad:
                self.path.write_text(json.dumps(BASE), encoding="utf-8")
                self.run_(WRITERS["hayfind profile set-tier"])
                good = self.data()
                self.path.write_text(bad, encoding="utf-8")
                r = self.w.cli(self.path, "config", "set", "tier=small")
                self.assertIn("`hayfind config undo` brings back your settings", " ".join(r.stderr.split()))
                # what that command does: the last profile that worked, over one that doesn't
                self.run_("from hayfind import profile_store as S\nseen = S.read()\nk, good = S.last_good()\n"
                          "S.mutate(lambda d: good.data, 'hayfind config undo', seen=seen, broken=True)")
                self.assertEqual(self.data(), good)
                self.path.write_text(bad, encoding="utf-8")
            r = self.w.cli(self.path, "config", "set", "tier=small")
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("the profile can't be used", r.stderr)


if __name__ == "__main__":
    unittest.main()
