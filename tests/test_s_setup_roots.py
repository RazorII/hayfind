"""test_s_setup_roots.py: setup's --root, the reranker floor it leaves to the contract, and the one memory hook it
shares with the tier commands, on the system Python (3.9).

    scripts/run-tests.sh test_s_setup_roots

- `setup --root PATH` (repeatable) writes the folders into a new profile as its roots, in order and once each,
  and says which sit where macOS protects (~/Documents, ~/Desktop, ~/Downloads, iCloud Drive, a cloud storage
  folder, another volume), or hold such a place (the home folder holds ~/Documents, the root other volumes), so
  the index job needs Full Disk Access to read what is there; an existing profile, named or
  not, gains those it doesn't hold yet after its own, every other key and its mode kept; a path that is no folder,
  or the state folder, is refused (exit 2) before anything is made; --plan names them and writes nothing.
- A new profile holds no memory.reranker_min_free_gib: on tier 3 the contract's null rule gives the floor (the
  larger of the tier's 24 and 3/8 of the memory: 24 at 64 GiB, 48 at 128).
- setup's tier and `models show`'s "this Mac" come from one hook, HAYFIND_FAKE_MEMSIZE_GB; the old
  _HAYFIND_MEMSIZE is read by nothing.

Every run is a subprocess on this interpreter with a temp HOME and temp state; tmutil is a stand-in. stdlib only;
runs on /usr/bin/python3 3.9 and the venv (test_v_setup_steps).
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import unittest
from unittest import mock

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_setup_roots")

from test_s_setup import World                     # noqa: E402
from hayfind import config                         # noqa: E402
from hayfind import setup as S                     # noqa: E402
from hayfind import tiers                          # noqa: E402


class Roots(World):
    def folder(self, rel):
        p = os.path.join(self.home, rel)
        os.makedirs(p, exist_ok=True)
        return p

    @property
    def prof(self):
        return os.path.join(self.home, ".config", "hayfind", "profile.json")

    def data(self, path=None):
        with open(path or self.prof, encoding="utf-8") as f:
            return json.load(f)


def rows(*folders):
    return [{"path": p, "index": True} for p in folders]


class TestRoots(unittest.TestCase):
    def setUp(self):
        self.w = Roots(self)

    def test_a_new_profile_gets_them_and_setup_says_which_need_full_disk_access(self):
        w = self.w
        notes, docs = w.folder("notes"), w.folder("Documents/papers")
        r = w.setup("--no-deploy", "--root", notes, "--root", docs, "--root", notes + "/",
                    HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(w.data()["locations"], rows(notes, docs), "in order, once each")
        self.assertIn("  %s: %s\n" % S.NAMES_ON, r.stdout)
        self.assertEqual((w.data()["id_roots"], w.data()["contract_version"]), ([notes], 2))
        self.assertNotIn("roots", w.data())
        self.assertIn("root %s: no Full Disk Access needed" % notes, r.stdout)
        self.assertIn("root %s: in ~/Documents, which macOS protects" % docs, r.stdout)
        self.assertIn("Full Disk Access", r.stdout)

    def test_a_relative_or_home_path_is_written_absolute(self):
        w = self.w
        notes = w.folder("notes")
        r = w.setup("--no-deploy", "--root", "~/notes", "--root", "notes")      # the second relative to the cwd
        self.assertEqual(r.returncode, 2, "the cwd is the temp tree, which holds no notes folder")
        self.assertFalse(os.path.exists(w.state))
        r = subprocess.run([sys.executable, "-I", "-B", os.path.join(w.libexec, "hayfind"), "setup", "--no-deploy",
                            "--root", "~/notes", "--root", "notes"], env=w.env(HAYFIND_FAKE_MEMSIZE_GB="16"),
                           capture_output=True, text=True,
                           timeout=300, stdin=subprocess.DEVNULL, cwd=w.home)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(w.data()["locations"], rows(notes))

    def test_an_existing_profile_gains_the_roots_it_lacks(self):
        w = self.w
        old, new = w.folder("old"), w.folder("new")
        self.assertEqual(w.setup("--no-deploy", "--root", old, "--prefix", "org.example.mine",
                                 HAYFIND_FAKE_MEMSIZE_GB="16").returncode, 0)
        os.chmod(w.prof, 0o640)
        before = w.data()
        r = w.setup("--no-deploy", "--root", new, "--root", old)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("roots added: %s" % new, r.stdout)
        after = w.data()
        self.assertEqual(after["locations"], rows(old, new))
        self.assertEqual({k: v for k, v in after.items() if k != "locations"},
                         {k: v for k, v in before.items() if k != "locations"}, "every other key as written")
        self.assertEqual(stat.S_IMODE(os.stat(w.prof).st_mode), 0o640)
        with open(w.prof) as f:
            text = f.read()
        r = w.setup("--no-deploy", "--root", new)                      # nothing new: the file isn't touched
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("kept as it is", r.stdout)
        with open(w.prof) as f:
            self.assertEqual(f.read(), text)

    def test_a_profile_made_without_one_is_named_by_the_first_it_gets(self):
        w = self.w
        first, later = w.folder("first"), w.folder("later")
        self.assertEqual(w.setup("--no-deploy", HAYFIND_FAKE_MEMSIZE_GB="16").returncode, 0)
        self.assertEqual((w.data()["locations"], w.data().get("id_roots"), "roots" in w.data()), ([], None, False))
        for add, now in ((first, [first]), (later, [first, later])):
            r = w.setup("--no-deploy", "--root", add)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual((w.data()["locations"], w.data()["id_roots"]), (rows(*now), [first]))

    def test_a_named_profile_gains_them_too(self):
        w = self.w
        named = os.path.join(w.root, "named.json")
        with open(named, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "roots": ["~/kept"], "tier": "exact"}, f)
        notes = w.folder("notes")
        r = w.setup("--no-deploy", "--root", notes, HAYFIND_PROFILE=named)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(w.data(named), {"contract": "profile", "contract_version": 1, "roots": ["~/kept", notes],
                                         "tier": "exact"})
        self.assertFalse(os.path.exists(w.prof), "the default place is left alone")

    def test_what_isnt_a_folder_or_is_the_state_folder_is_refused_first(self):
        w = self.w
        afile = os.path.join(w.root, "a-file")
        with open(afile, "w") as f:
            f.write("x")
        for bad in (os.path.join(w.home, "nowhere"), afile, w.state, os.path.join(w.state, "stores")):
            with self.subTest(bad=bad):
                if bad.startswith(w.state):
                    os.makedirs(bad, exist_ok=True)
                r = w.setup("--no-deploy", "--root", bad)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("--root", r.stderr)
        self.assertFalse(os.path.exists(w.prof))
        self.assertEqual(w.lines("tmutil.txt"), [])

    def test_one_that_would_never_be_read_is_refused_first(self):
        w = self.w
        quiet = w.folder("Quiet")
        with open(os.path.join(quiet, ".hayfind-ignore"), "w"):
            pass
        for bad, said in ((w.folder(".ssh"), "never reads"), (quiet, ".hayfind-ignore")):
            with self.subTest(bad=bad):
                r = w.setup("--no-deploy", "--root", bad)
                self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                self.assertIn(said, r.stderr)
        self.assertFalse(os.path.exists(w.prof))
        self.assertEqual(w.lines("tmutil.txt"), [])

    def test_plan_names_them_and_writes_nothing(self):
        w = self.w
        docs = w.folder("Desktop/x")
        before = w.listing()
        r = w.setup("--plan", "--root", docs, HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("root %s: in ~/Desktop" % docs, r.stdout)
        self.assertEqual(w.listing(), before)

    def test_where_macos_protects_a_root(self):
        env = {"HOME": self.w.home}
        for rel, want in (("Documents/a", "in ~/Documents"), ("Downloads", "in ~/Downloads"),
                          ("Library/Mobile Documents/com~apple~CloudDocs/a", "in ~/Library/Mobile Documents"),
                          ("Library/CloudStorage/x", "in ~/Library/CloudStorage"), ("plain", None)):
            with self.subTest(rel=rel):
                self.assertEqual(S.root_access(os.path.join(self.w.home, rel), env), want)
        self.assertEqual(S.root_access("/Volumes/Shared Drive/x", env), "on another volume")

    def test_a_root_that_holds_a_protected_place_needs_full_disk_access(self):
        w = self.w
        env = {"HOME": w.home}
        self.assertIsNone(S.root_access(w.home, env), "a home folder holding nothing macOS protects")
        w.folder("Documents/papers")
        w.folder("Desktop")
        self.assertEqual(S.root_access(w.home, env), "holds ~/Documents and ~/Desktop")
        lib = w.folder("Library")
        self.assertIsNone(S.root_access(lib, env))
        w.folder("Library/Mobile Documents/com~apple~CloudDocs")
        self.assertEqual(S.root_access(lib, env), "holds ~/Library/Mobile Documents")
        self.assertEqual(S.root_access("/", env), "holds ~/Documents, ~/Desktop, ~/Library/Mobile Documents and "
                                                  "other volumes")
        r = w.setup("--no-deploy", "--root", w.home, HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("root %s: holds ~/Documents, ~/Desktop and ~/Library/Mobile Documents, which macOS protects: "
                      "the index job reads them only once /bin/bash has Full Disk Access (8.)" % w.home, r.stdout)
        self.assertNotIn("no Full Disk Access needed", r.stdout)


class TestTheFloorAndTheMemoryHook(unittest.TestCase):
    def written(self, gib):
        w = World(self)
        r = w.setup("--no-deploy", HAYFIND_FAKE_MEMSIZE_GB=str(gib))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        path = os.path.join(w.home, ".config", "hayfind", "profile.json")
        with open(path, encoding="utf-8") as f:
            return w, path, json.load(f)

    def test_tier_3_leaves_the_floor_to_the_null_rule(self):
        for gib, floor, src in ((64, 24.0, "tier"), (128, 48.0, "scaled")):
            with self.subTest(gib=gib):
                w, path, data = self.written(gib)
                self.assertEqual(data["tier"], "large")
                self.assertNotIn("memory", data)
                with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": str(gib)}):
                    sel = tiers.select(config.load(path, env={"HOME": w.home}))
                self.assertEqual((sel["reranker_min_free_gib"], sel["reranker_floor_from"]), (floor, src))

    def test_one_hook_for_setup_and_models_show(self):
        for gib, tier in ((16, 1), (32, 2), (64, 3)):
            with self.subTest(gib=gib):
                w, path, data = self.written(gib)
                self.assertEqual(data["tier"], tiers.tier_of(tier)["name"])
                r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "models", "show", "--json"],
                                   env=w.env(HAYFIND_FAKE_MEMSIZE_GB=str(gib), HAYFIND_PROFILE=path),
                                   capture_output=True, text=True, timeout=120, cwd=w.root)
                self.assertEqual(r.returncode, 0, r.stderr)
                mac = json.loads(r.stdout)["this_mac"]
                self.assertEqual((mac["memsize_gib"], mac["picks_tier"]), (float(gib), tier))

    def test_the_old_hook_is_read_by_nothing(self):
        w = World(self)
        r = w.setup("--no-deploy", HAYFIND_FAKE_MEMSIZE_GB="64", _HAYFIND_MEMSIZE=str(16 << 30))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(w.home, ".config", "hayfind", "profile.json")) as f:
            self.assertEqual(json.load(f)["tier"], "large")
        for name in ("setup.py", "tiers.py", "cmd_tier.py", "doctor.py"):
            text = (LIBEXEC.parent / name).read_text(encoding="utf-8")
            self.assertNotIn("_HAYFIND_MEMSIZE", text, name)


if __name__ == "__main__":
    unittest.main()
