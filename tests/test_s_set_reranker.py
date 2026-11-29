"""test_s_set_reranker.py: `profile set-reranker on|off`, and what models show says about the reranker.

    scripts/run-tests.sh test_s_set_reranker

- off writes models.reranker null and keeps every other key as written (the order, the file's mode, the memory
  floor, the challenger); on writes the tier's own reranker (tiers.json) back. A second off or on changes
  nothing and writes nothing. --dry-run reports what the real run does and writes nothing; --json prints it.
- It builds nothing and records nothing: a vector folder and its files stay as they were, and no vec/main.json
  appears. set-tier writes the tier's own reranker again.
- On a tier without a reranker (exact, small, medium, and a profile naming no tier, which is small) on is
  refused (exit 2) with a message naming the tier, and the profile stays as it was; off there leaves a null
  models.reranker alone and clears one a hand edit put in. A word other than on or off is a usage error.
- A link keeps naming its file; a missing default profile is neither made nor needed; an unreadable or missing
  named profile stops before anything changes.
- models show names the reranker's state (on, off or none) and, when it is off, prints how to turn it on.
- reranker_state, reranker_words, reranker_check and reranker_changes, in this process: every state, the
  doctor row's level and hint, and the refusal's words.

The commands run as the CLI does, in a child on /usr/bin/python3 with a temp HOME, state home and profile; every
profile is invented. Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import LIBEXEC, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_set_reranker")

from hayfind import cmd_tier as CT     # noqa: E402
from hayfind import config             # noqa: E402
from hayfind import tiers              # noqa: E402

PY = "/usr/bin/python3"
RERANK = "nemotron35-rerank-8b"
LARGE = {"contract": "profile", "contract_version": 1, "tier": "large",
         "models": {"embedder": "nemotron3-8b", "challenger": "f2llm-v2-4b", "reranker": RERANK},
         "memory": {"reranker_min_free_gib": 30}, "tags": {"depth": 2}, "roots": ["/tmp/hf-sr-nowhere"]}
FAKE_LOCK = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import models as M, tiers as T
key = sys.argv[2]
lock = M.lock_row(key)
print(json.dumps({"folder": "%s-%s" % (key, T.lock8_of(lock)), "lock": dict(lock, key=key)}))
"""


class World(object):
    def __init__(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-sr-", dir="/tmp")))
        self.home, self.state = self.base / "home", self.base / "state"
        for d in (self.home, self.state):
            d.mkdir()
        self.vec = self.state / "vec"

    def close(self):
        shutil.rmtree(str(self.base), True)

    def write_profile(self, data, name="profile.json"):
        p = self.base / name
        p.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.chmod(str(p), 0o640)
        return p

    def env(self, profile, **extra):
        e = dict(os.environ)
        for k in ("HAYFIND_FAKE_MEMSIZE_GB", "HAYFIND_FAKE_FREE_GB", "HAYFIND_PROFILE"):
            e.pop(k, None)
        e.update(HOME=str(self.home), HAYFIND_HOME=str(self.state), HAYFIND_FAKE_MODELS="1",
                 HAYFIND_NO_AUTODEPLOY="1", HAYFIND_NO_LAUNCHD="1", PYTHONDONTWRITEBYTECODE="1",
                 HAYFIND_FAKE_MEMSIZE_GB="64")                      # never this Mac's own memory
        if profile is not None:
            e["HAYFIND_PROFILE"] = str(profile)
        e.update({k: str(v) for k, v in extra.items()})
        return e

    def cli(self, profile, *args, **extra):
        return subprocess.run([PY, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args), env=self.env(profile, **extra),
                              capture_output=True, text=True, timeout=120)

    def json_cli(self, profile, *args, **extra):
        r = self.cli(profile, *args, **extra)
        if r.returncode != 0:
            raise AssertionError("%s exited %d: %s" % (" ".join(args), r.returncode, r.stderr[-2000:]))
        return json.loads(r.stdout)

    def space(self, profile, key):
        """A complete vector folder for `key` under `profile` (fake lock), with a vec.db, model.json and
        coverage.json."""
        r = subprocess.run([PY, "-I", "-B", "-c", FAKE_LOCK, str(SRC), key], env=self.env(profile),
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        info = json.loads(r.stdout)
        d = self.vec / info["folder"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "vec.db").write_bytes(b"vectors of %s" % key.encode())
        (d / "model.json").write_text(json.dumps(info["lock"]))
        (d / "coverage.json").write_text(json.dumps({"key": key, "covered": 12, "missing": 0}))
        return d


def tree_digest(folder):
    out = {}
    for p in sorted(Path(folder).rglob("*")):
        st = os.lstat(str(p))
        out[str(p.relative_to(folder))] = (stat.S_IFMT(st.st_mode), st.st_mtime_ns,
                                           hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def reranker_of(self, p):
        return json.loads(p.read_text(encoding="utf-8")).get("models", {}).get("reranker", "absent")

# ====================================================================== off and on


class TestOffAndOn(Base):
    def test_off_writes_null_and_keeps_the_rest(self):
        p = self.w.write_profile(LARGE)
        out = self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        self.assertEqual((out["ok"], out["tier"], out["tier_name"], out["asked"], out["dry_run"]),
                         (True, 3, "large", "off", False))
        self.assertEqual(out["changes"], {"models.reranker": {"was": RERANK, "now": None}})
        self.assertEqual((out["state"], out["reranker"], out["tier_reranker"]), ("off", None, RERANK))
        self.assertIsNone(out["selection"]["reranker"])
        self.assertEqual(out["selection"]["main"], "nemotron3-8b", "the embedder is as it was")
        got = json.loads(p.read_text(encoding="utf-8"))
        want = json.loads(json.dumps(LARGE))
        want["models"]["reranker"] = None
        self.assertEqual(got, want)
        self.assertEqual(list(got), list(LARGE), "the keys keep their order")
        self.assertEqual(list(got["models"]), list(LARGE["models"]))
        self.assertEqual(os.stat(str(p)).st_mode & 0o777, 0o640, "the file's mode is kept")
        self.assertEqual(sorted(x.name for x in self.w.base.iterdir()), ["home", "profile.json", "state"])
        self.assertEqual(out["notes"], ["a full search answers as a fast one does: no reranker loads (`hayfind "
                                        "profile set-reranker on` turns it back on)",
                                        "while it is off, replay doesn't score it and hayfind report leaves out its "
                                        "\"keep the reranker?\" pair"])

    def test_on_writes_the_tiers_own_reranker_back(self):
        p = self.w.write_profile(LARGE)
        before = p.read_bytes()
        self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        out = self.w.json_cli(p, "profile", "set-reranker", "on", "--json")
        self.assertEqual(out["changes"], {"models.reranker": {"was": None, "now": RERANK}})
        self.assertEqual((out["state"], out["reranker"], out["tier_reranker"]), ("on", RERANK, RERANK))
        self.assertEqual(out["selection"]["reranker"], RERANK)
        self.assertEqual(out["selection"]["reranker_min_free_gib"], 30, "the profile's floor, kept")
        self.assertEqual(json.loads(p.read_text(encoding="utf-8")), json.loads(before.decode("utf-8")))
        self.assertEqual(out["notes"], ["a full search reranks its top 20 results with %s while 30 GiB of memory "
                                        "is available; a fast search never does" % RERANK])

    def test_a_reranker_left_out_counts_as_off(self):
        data = json.loads(json.dumps(LARGE))
        del data["models"]["reranker"]
        p = self.w.write_profile(data)
        before = p.read_bytes()
        r = self.w.cli(p, "profile", "set-reranker", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("the reranker is already off (tier 3, large); nothing changed", r.stdout)
        self.assertEqual(p.read_bytes(), before, "nothing changed, nothing written")
        out = self.w.json_cli(p, "profile", "set-reranker", "on", "--json")
        self.assertEqual(out["changes"], {"models.reranker": {"was": None, "now": RERANK}})
        self.assertEqual(self.reranker_of(p), RERANK)

    def test_a_profile_without_models_gets_only_the_reranker(self):
        p = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "large"})
        out = self.w.json_cli(p, "profile", "set-reranker", "on", "--json")
        self.assertEqual(out["changes"], {"models.reranker": {"was": None, "now": RERANK}})
        self.assertEqual(json.loads(p.read_text(encoding="utf-8")),
                         {"contract": "profile", "contract_version": 1, "tier": "large",
                          "models": {"reranker": RERANK}})

    def test_already_on_and_already_off_write_nothing(self):
        p = self.w.write_profile(LARGE)
        before = p.read_bytes()
        out = self.w.json_cli(p, "profile", "set-reranker", "on", "--json")
        self.assertEqual((out["changes"], out["state"], out["notes"]), ({}, "on", []))
        r = self.w.cli(p, "profile", "set-reranker", "on")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("the reranker is already on (tier 3, large: %s); nothing changed" % RERANK, r.stdout)
        self.assertEqual(p.read_bytes(), before)
        self.w.cli(p, "profile", "set-reranker", "off")
        after_off = p.read_bytes()
        r = self.w.cli(p, "profile", "set-reranker", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("the reranker is already off (tier 3, large); nothing changed", r.stdout)
        self.assertEqual(p.read_bytes(), after_off)

    def test_the_text_says_what_changed(self):
        p = self.w.write_profile(LARGE)
        r = self.w.cli(p, "profile", "set-reranker", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "profile %s: turned the reranker off (tier 3, large)" % p)
        self.assertEqual(lines[1], '  models.reranker: "%s" -> null' % RERANK)
        self.assertTrue(lines[2].startswith("note: a full search answers as a fast one does"), lines)
        r = self.w.cli(p, "profile", "set-reranker", "on")
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "profile %s: turned the reranker on (tier 3, large)" % p)
        self.assertEqual(lines[1], '  models.reranker: null -> "%s"' % RERANK)
        self.assertTrue(lines[2].startswith("note: a full search reranks its top 20 results with %s" % RERANK))

    def test_dry_run_writes_nothing_and_says_what_the_run_would_do(self):
        p = self.w.write_profile(LARGE)
        before = p.read_bytes()
        dry = self.w.json_cli(p, "profile", "set-reranker", "off", "--dry-run", "--json")
        self.assertTrue(dry["dry_run"])
        self.assertEqual(p.read_bytes(), before)
        r = self.w.cli(p, "profile", "set-reranker", "off", "--dry-run")
        self.assertIn("profile %s: would turn the reranker off (tier 3, large)" % p, r.stdout)
        self.assertEqual(p.read_bytes(), before)
        real = self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        self.assertEqual(dict(dry, dry_run=False), real, "the dry run reports what the real run does")
        self.assertIsNone(self.reranker_of(p))
        dry_on = self.w.json_cli(p, "profile", "set-reranker", "on", "--dry-run", "--json")
        self.assertEqual((dry_on["changes"], dry_on["state"]), ({"models.reranker": {"was": None, "now": RERANK}},
                                                                "on"))
        self.assertIsNone(self.reranker_of(p), "still off after the dry run")

    def test_it_builds_and_records_nothing(self):
        p = self.w.write_profile(LARGE)
        self.w.space(p, "nemotron3-8b")
        before = tree_digest(self.w.vec)
        self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        self.w.json_cli(p, "profile", "set-reranker", "on", "--json")
        self.assertEqual(tree_digest(self.w.vec), before, "no folder or file of a vector space changed")
        self.assertFalse((self.w.vec / "main.json").exists(), "no record written (set-tier would)")

    def test_set_tier_writes_the_tiers_reranker_again(self):
        p = self.w.write_profile(LARGE)
        self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        out = self.w.json_cli(p, "profile", "set-tier", "large", "--json")
        self.assertEqual(out["changes"], {"models.reranker": {"was": None, "now": RERANK}})
        self.assertEqual(self.reranker_of(p), RERANK)

# ====================================================================== tiers without a reranker


class TestTiersWithoutOne(Base):
    def test_on_is_refused_naming_the_tier(self):
        for tier, num in (("exact", 0), ("small", 1), ("medium", 2), (None, 1)):
            with self.subTest(tier=tier):
                data = {"contract": "profile", "contract_version": 1}
                if tier:
                    data["tier"] = tier
                p = self.w.write_profile(data, name="p-%s.json" % tier)
                before = p.read_bytes()
                for args in (("on",), ("on", "--json"), ("on", "--dry-run")):
                    r = self.w.cli(p, "profile", "set-reranker", *args)
                    self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
                    self.assertIn("profile set-reranker: tier %d (%s) has no reranker to turn on: only tier 3 "
                                  "(large) has one" % (num, tier or "small"), r.stderr)
                    self.assertEqual(r.stdout, "")
                self.assertEqual(p.read_bytes(), before)

    def test_off_leaves_a_null_reranker_alone(self):
        p = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "small",
                                  "models": {"embedder": "f2llm-v2-0.6b", "reranker": None}})
        before = p.read_bytes()
        r = self.w.cli(p, "profile", "set-reranker", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("profile %s: tier 1 (small) runs no reranker; nothing changed" % p, r.stdout)
        out = self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        self.assertEqual((out["changes"], out["state"], out["tier_reranker"]), ({}, "none", None))
        self.assertEqual(p.read_bytes(), before)

    def test_off_clears_a_reranker_a_hand_edit_put_in(self):
        p = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "medium",
                                  "models": {"embedder": "f2llm-v2-4b", "reranker": RERANK}})
        show = self.w.json_cli(p, "models", "show", "--json")
        self.assertEqual((show["reranker"], show["reranker_state"]), (RERANK, "on"))
        out = self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        self.assertEqual((out["changes"], out["state"]), ({"models.reranker": {"was": RERANK, "now": None}}, "none"))
        self.assertIsNone(self.reranker_of(p))
        self.assertEqual(self.w.cli(p, "profile", "set-reranker", "on").returncode, 2)

# ====================================================================== the profile file


class TestTheProfileFile(Base):
    def test_usage_errors(self):
        p = self.w.write_profile(LARGE)
        before = p.read_bytes()
        for args in ((), ("maybe",), ("ON",), ("off", "--embedder", "f2llm-v2-4b"), ("off", "on")):
            r = self.w.cli(p, "profile", "set-reranker", *args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
        self.assertEqual(p.read_bytes(), before)

    def test_a_link_keeps_naming_its_file(self):
        real = self.w.write_profile(LARGE, name="real.json")
        link = self.w.base / "link.json"
        os.symlink(str(real), str(link))
        self.w.json_cli(link, "profile", "set-reranker", "off", "--json")
        self.assertTrue(os.path.islink(str(link)))
        self.assertIsNone(self.reranker_of(real))
        self.assertEqual(os.stat(str(real)).st_mode & 0o777, 0o640)

    def test_a_missing_default_profile_is_not_made(self):
        made = self.w.home / ".config" / "hayfind" / "profile.json"
        r = self.w.cli(None, "profile", "set-reranker", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("tier 1 (small) runs no reranker; nothing changed", r.stdout)
        r = self.w.cli(None, "profile", "set-reranker", "on")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("tier 1 (small) has no reranker to turn on", r.stderr)
        self.assertFalse(made.exists())
        self.assertFalse((self.w.home / ".config").exists())

    def test_a_missing_named_profile_or_an_unreadable_one_stops(self):
        r = self.w.cli(self.w.base / "nope.json", "profile", "set-reranker", "off")
        self.assertNotEqual(r.returncode, 0)                 # the profile in use can't load: nothing runs
        self.assertFalse((self.w.base / "nope.json").exists())
        p = self.w.write_profile(LARGE)
        p.write_text("{not json")
        r = self.w.cli(p, "profile", "set-reranker", "off")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(p.read_text(), "{not json")

# ====================================================================== models show


class TestModelsShow(Base):
    def test_the_state_on_off_and_none(self):
        p = self.w.write_profile(LARGE)
        on = self.w.json_cli(p, "models", "show", "--json")
        self.assertEqual((on["reranker"], on["reranker_state"], on["tier_reranker"]), (RERANK, "on", RERANK))
        self.assertIn("reranker", on["spaces"])
        self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        off = self.w.json_cli(p, "models", "show", "--json")
        self.assertEqual((off["reranker"], off["reranker_state"], off["tier_reranker"]), (None, "off", RERANK))
        self.assertNotIn("reranker", off["spaces"])
        text = self.w.cli(p, "models", "show").stdout
        self.assertIn("  reranker   off (tier 3's %s; hayfind profile set-reranker on)" % RERANK, text)
        small = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "small"}, name="s.json")
        none = self.w.json_cli(small, "models", "show", "--json")
        self.assertEqual((none["reranker"], none["reranker_state"], none["tier_reranker"]), (None, "none", None))
        self.assertNotIn("reranker", self.w.cli(small, "models", "show").stdout)

# ====================================================================== the helpers, in this process


def sel_of(data):
    return tiers.select(config.loads(json.dumps(data)))


class TestHelpers(unittest.TestCase):
    def test_reranker_state(self):
        cases = [({"tier": 3, "reranker": RERANK}, ("on", RERANK, RERANK, 3, "large")),
                 ({"tier": 3, "reranker": None}, ("off", None, RERANK, 3, "large")),
                 ({"tier": 3, "reranker": None, "exact_only": True}, ("none", None, RERANK, 3, "large")),
                 ({"tier": 1, "reranker": None}, ("none", None, None, 1, "small")),
                 ({"tier": 2, "reranker": RERANK}, ("on", RERANK, None, 2, "medium")),
                 ({"tier": 0}, ("none", None, None, 0, "exact")),
                 ({}, ("none", None, None, 1, "small")),
                 (None, ("none", None, None, 1, "small")),
                 ({"tier": 9}, ("none", None, None, 0, "exact"))]
        for sel, want in cases:
            with self.subTest(sel=sel):
                st = CT.reranker_state(sel)
                self.assertEqual((st["state"], st["reranker"], st["tier_reranker"], st["tier"], st["tier_name"]), want)

    def test_reranker_words(self):
        self.assertEqual(CT.reranker_words(CT.reranker_state({"tier": 3, "reranker": RERANK})),
                         "reranker on (%s)" % RERANK)
        self.assertEqual(CT.reranker_words(CT.reranker_state({"tier": 3})),
                         "reranker off (tier 3's %s; hayfind profile set-reranker on)" % RERANK)
        self.assertEqual(CT.reranker_words(CT.reranker_state({"tier": 1})), "no reranker")

    def test_the_selection_of_a_profile(self):
        on = dict(LARGE)
        off = dict(LARGE, models=dict(LARGE["models"], reranker=None))
        self.assertEqual(CT.reranker_state(sel_of(on))["state"], "on")
        self.assertEqual(CT.reranker_state(sel_of(off))["state"], "off")
        unknown = dict(LARGE, models=dict(LARGE["models"], reranker="no-such-reranker"))
        self.assertEqual(CT.reranker_state(sel_of(unknown))["state"], "off", "an unknown key runs no reranker")
        no_embedder = dict(LARGE, models=dict(LARGE["models"], embedder=None))
        self.assertEqual(CT.reranker_state(sel_of(no_embedder))["state"], "none", "exact search only")

    def test_reranker_check(self):
        level, msg, hint = CT.reranker_check(config.loads(json.dumps(LARGE)))
        self.assertEqual((level, hint), ("ok", None))
        self.assertEqual(msg, "on: a full search reranks its top 20 results with %s while 30 GiB of memory is "
                              "available" % RERANK)
        off = dict(LARGE, models=dict(LARGE["models"], reranker=None))
        level, msg, hint = CT.reranker_check(config.loads(json.dumps(off)))
        self.assertEqual(level, "info")
        self.assertEqual(msg, "off: tier 3 (large) has a reranker, %s, and the profile turns it off, so a full "
                              "search answers as a fast one does" % RERANK)
        self.assertEqual(hint, "`hayfind profile set-reranker on` turns it back on")
        for data, want in (({"tier": "small"}, "none: tier 1 (small) runs no reranker"),
                           ({"tier": "medium"}, "none: tier 2 (medium) runs no reranker"),
                           ({"tier": "exact"}, "none: exact search only"),
                           ({"tier": "large", "models": {"embedder": None}}, "none: exact search only")):
            with self.subTest(data=data):
                self.assertEqual(CT.reranker_check(config.loads(json.dumps(dict(data, contract="profile",
                                                                                contract_version=1)))),
                                 ("ok", want, None))
        level, msg, hint = CT.reranker_check(object())
        self.assertEqual((level, hint), ("warn", None))
        self.assertTrue(msg.startswith("can't tell whether the reranker runs: "), msg)

    def test_reranker_changes(self):
        large, small = tiers.tier_of("large"), tiers.tier_of("small")
        new, ch = CT.reranker_changes({"tier": "large"}, large, "on")
        self.assertEqual((new["models"], ch), ({"reranker": RERANK}, {"models.reranker": {"was": None, "now": RERANK}}))
        raw = {"tier": "large", "models": {"reranker": RERANK}}
        new, ch = CT.reranker_changes(raw, large, "off")
        self.assertEqual((new["models"], ch), ({"reranker": None}, {"models.reranker": {"was": RERANK, "now": None}}))
        self.assertEqual(raw["models"]["reranker"], RERANK, "the raw object stays as it was")
        new, ch = CT.reranker_changes({"tier": "small"}, small, "off")
        self.assertEqual((ch, "models" in new), ({}, False))
        for tier in ("exact", "small", "medium"):
            with self.subTest(tier=tier):
                with self.assertRaises(ValueError) as e:
                    CT.reranker_changes({}, tiers.tier_of(tier), "on")
                t = tiers.tier_of(tier)
                self.assertEqual(str(e.exception), "tier %d (%s) has no reranker to turn on: only tier 3 (large) has "
                                                   "one" % (t["tier"], t["name"]))
        with self.assertRaises(ValueError):
            CT.reranker_changes({}, large, "maybe")

    def test_the_refusal_names_every_tier_with_a_reranker(self):
        two = tiers.tiers()
        two[2]["reranker"] = RERANK
        with mock.patch.object(tiers, "tiers", lambda: two):
            msg = CT._no_reranker(tiers.tier_of("small"))
        self.assertEqual(msg, "tier 1 (small) has no reranker to turn on: only tier 2 (medium) and tier 3 (large) "
                              "have one")
        with mock.patch.object(tiers, "tiers", lambda: [dict(t, reranker=None) for t in two]):
            self.assertEqual(CT._no_reranker(tiers.tier_of("small")), "tier 1 (small) has no reranker to turn on")


if __name__ == "__main__":
    unittest.main()
