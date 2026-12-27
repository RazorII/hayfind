"""test_s_cmd_tier.py: `profile set-tier`, `models show`, `models challenger-ready`, and what status shows.

    scripts/run-tests.sh test_s_cmd_tier

- set-tier writes the tier and its models into the profile in use and keeps every other key as written (and
  the file's mode; a link keeps pointing at the file it names); --embedder takes one of the tier's options only;
  the exact tier writes only the tier; --dry-run writes nothing; a challenger equal to the new embedder goes;
  a missing named profile is refused, a missing default one is made (0600). Usage errors exit 2.
- Tier small's embedder by memory: without --embedder, set-tier small (and auto) writes F2LLM-v2-0.6B on an
  8 GiB Mac and voyage-4-nano from 12 GiB (a 16 GiB one too), as setup does; --embedder writes either on both.
  A profile that names F2LLM-v2-0.6B on a 16 GiB Mac keeps it: models show and status leave it as it is, and
  only set-tier changes it, saying so, with the new space built beside the old one.
- It builds beside, never in place, and never moves searches to an incomplete space: the space searches use is
  recorded first (vec/main.json) when it holds vectors, complete or not, so after the change it is still `main`,
  the new embedder is `next`, and the old folder is untouched (every file's bytes) while no folder of the new one
  exists yet. Only with no vectors anywhere is the new embedder `main` at once. --dry-run reports the same
  selection the real run makes, the record it would write first included, and writes nothing.
- models show and challenger-ready (exit 0 only when a challenger is named and its folder holds a vec.db whose
  model.json matches the row's lock).
- status names the tier and every vector space, says `exact search only` on tier 0, and shows `next`.

Each command runs as the CLI does, in a child on /usr/bin/python3 with a temp HOME, state home and profile.
Standard library only; runs on /usr/bin/python3 3.9.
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

from _harness import LIBEXEC, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_cmd_tier")

PY = "/usr/bin/python3"
RERANK = "nemotron35-rerank-8b"
SMALL_8, SMALL_16 = "f2llm-v2-0.6b", "voyage-4-nano"   # tier small's embedder on an 8 GiB Mac, and from 12 GiB
OWNER_SHAPED = {"contract": "profile", "contract_version": 1, "tier": "large",
                "models": {"embedder": "nemotron3-8b", "challenger": "f2llm-v2-4b", "reranker": RERANK},
                "memory": {"reranker_min_free_gib": 24}, "tags": {"depth": 2}, "roots": ["/tmp/nowhere-x"]}
FAKE_LOCK = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import models as M, tiers as T
key = sys.argv[2]
lock = M.lock_for(key, sys.argv[3]) if len(sys.argv) > 3 else M.lock_row(key)
print(json.dumps({"folder": "%s-%s" % (key, T.lock8_of(lock)), "lock": dict(lock, key=key)}))
"""


class World(object):
    def __init__(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ct-", dir="/tmp")))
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
                 HAYFIND_FAKE_MEMSIZE_GB="64")                      # not this Mac's own; every tier's model runs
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

    def space(self, profile, key, complete=True, dtype=None):
        """The vector folder embed would make for `key` under `profile` (fake lock; in `dtype` instead of the
        profile's when given), with a vec.db, model.json and coverage.json; complete or with chunks missing."""
        r = subprocess.run([PY, "-I", "-B", "-c", FAKE_LOCK, str(SRC), key] + ([dtype] if dtype else []),
                           env=self.env(profile), capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        info = json.loads(r.stdout)
        d = self.vec / info["folder"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "vec.db").write_bytes(b"vectors of %s" % key.encode())
        (d / "model.json").write_text(json.dumps(info["lock"]))
        (d / "coverage.json").write_text(json.dumps({"key": key, "covered": 12, "missing": 0 if complete else 5}))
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

# ====================================================================== set-tier


class TestSetTier(Base):
    def test_writes_the_tier_and_its_models_and_keeps_the_rest(self):
        p = self.w.write_profile(OWNER_SHAPED)
        out = self.w.json_cli(p, "profile", "set-tier", "medium", "--json")
        self.assertEqual((out["tier"], out["tier_name"], out["dry_run"]), (2, "medium", False))
        self.assertEqual(out["changes"], {"tier": {"was": "large", "now": "medium"},
                                          "models.embedder": {"was": "nemotron3-8b", "now": "f2llm-v2-4b"},
                                          "models.reranker": {"was": RERANK, "now": None},
                                          "models.challenger": {"was": "f2llm-v2-4b", "now": None}})
        got = json.loads(p.read_text(encoding="utf-8"))
        want = json.loads(json.dumps(OWNER_SHAPED))
        want["tier"] = "medium"
        want["models"].update(embedder="f2llm-v2-4b", reranker=None, challenger=None)
        self.assertEqual(got, want)
        self.assertEqual(list(got), list(OWNER_SHAPED), "the keys keep their order")
        self.assertEqual(os.stat(str(p)).st_mode & 0o777, 0o640, "the file's mode is kept")
        self.assertEqual(sorted(x.name for x in self.w.base.iterdir()), ["home", "profile.json", "state"])

    def test_numbers_and_names(self):
        p = self.w.write_profile({"contract": "profile", "contract_version": 1})
        for word, name, emb, rr in (("3", "large", "nemotron3-8b", RERANK), ("1", "small", SMALL_16, None),
                                    ("LARGE", "large", "nemotron3-8b", RERANK), ("2", "medium", "f2llm-v2-4b", None)):
            self.w.json_cli(p, "profile", "set-tier", word, "--json")
            got = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual((got["tier"], got["models"]["embedder"], got["models"]["reranker"]), (name, emb, rr), word)
        r = self.w.cli(p, "profile", "set-tier", "medium")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already tier 2 (medium); nothing changed", r.stdout)
        q = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "small",
                                  "models": {"embedder": SMALL_16}}, name="q.json")
        before = q.read_bytes()
        self.assertEqual(self.w.json_cli(q, "profile", "set-tier", "small", "--json")["changes"], {},
                         "a reranker left out is null already")
        self.assertEqual(q.read_bytes(), before, "nothing changed, nothing written")

    def test_auto_with_memory_that_cant_be_read(self):
        p = self.w.write_profile({"contract": "profile", "contract_version": 1})
        out = self.w.json_cli(p, "profile", "set-tier", "auto", "--json", HAYFIND_FAKE_MEMSIZE_GB="0")
        self.assertEqual(out["tier_name"], "exact")
        self.assertIn("can't be read", out["notes"][0])

    def test_the_embedder_option_and_no_note_about_code(self):
        p = self.w.write_profile({"contract": "profile", "contract_version": 1})
        out = self.w.json_cli(p, "profile", "set-tier", "small", "--embedder", "voyage-4-nano", "--json")
        self.assertEqual(json.loads(p.read_text())["models"]["embedder"], "voyage-4-nano")
        self.assertFalse([n for n in out["notes"] if "code" in n], out["notes"])
        q = self.w.write_profile({"contract": "profile", "contract_version": 1}, name="q.json")
        r = self.w.cli(q, "profile", "set-tier", "small", "--embedder", "voyage-4-nano")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse([x for x in (r.stdout + r.stderr).splitlines() if x.startswith("note:") and "code" in x])
        before = p.read_bytes()
        for args in (("large", "--embedder", "voyage-4-nano"), ("small", "--embedder", "nemotron3-8b"),
                     ("exact", "--embedder", "f2llm-v2-0.6b"), ("huge",), ("4",)):
            r = self.w.cli(p, "profile", "set-tier", *args)
            self.assertEqual(r.returncode, 2, (args, r.stderr))
            self.assertIn("profile set-tier:", r.stderr)
        self.assertEqual(p.read_bytes(), before)

    def test_the_exact_tier_writes_only_the_tier(self):
        p = self.w.write_profile(OWNER_SHAPED)
        out = self.w.json_cli(p, "profile", "set-tier", "exact", "--json")
        self.assertEqual(out["changes"], {"tier": {"was": "large", "now": "exact"}})
        self.assertTrue(out["selection"]["exact_only"])
        self.assertEqual(json.loads(p.read_text())["models"], OWNER_SHAPED["models"])
        show = self.w.json_cli(p, "models", "show", "--json")
        self.assertEqual((show["exact_only"], show["main"], show["spaces"]), (True, None, {}))

    def test_dry_run_writes_nothing(self):
        p = self.w.write_profile(OWNER_SHAPED)
        before = p.read_bytes()
        self.w.space(p, "nemotron3-8b")
        out = self.w.json_cli(p, "profile", "set-tier", "small", "--dry-run", "--json")
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["changes"]["models.embedder"]["now"], SMALL_16)
        self.assertEqual(p.read_bytes(), before)
        self.assertFalse((self.w.vec / "main.json").exists(), "nothing recorded on a dry run")
        r = self.w.cli(p, "profile", "set-tier", "small", "--dry-run")
        self.assertIn("would set tier 1 (small)", r.stdout)
        self.assertIn("would record the space searches use now (nemotron3-8b-", r.stdout)
        real = self.w.json_cli(p, "profile", "set-tier", "small", "--json")
        self.assertEqual(real["pinned"], "pinned")
        self.assertEqual(out["selection"], real["selection"], "the dry run reports what the real run does")
        self.assertEqual((real["selection"]["main"], real["selection"]["main_from"], real["selection"]["next"]),
                         ("nemotron3-8b", "record", SMALL_16))

    def test_a_missing_named_profile_is_refused_and_a_missing_default_made(self):
        r = self.w.cli(self.w.base / "nope.json", "profile", "set-tier", "small")
        self.assertNotEqual(r.returncode, 0)                 # the profile in use can't load: nothing runs
        self.assertIn("can't be used", r.stderr)
        self.assertFalse((self.w.base / "nope.json").exists())
        r = self.w.cli(None, "profile", "set-tier", "medium")
        self.assertEqual(r.returncode, 0, r.stderr)
        made = self.w.home / ".config" / "hayfind" / "profile.json"
        self.assertEqual(json.loads(made.read_text()), {"tier": "medium", "contract": "profile",
                                                        "contract_version": 1,
                                                        "models": {"embedder": "f2llm-v2-4b", "reranker": None}})
        self.assertEqual(os.stat(str(made)).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(str(made.parent)).st_mode & 0o777, 0o700)
        self.assertEqual(self.w.json_cli(None, "models", "show", "--json")["main"], "f2llm-v2-4b")

    def test_a_link_keeps_naming_its_file(self):
        real = self.w.write_profile({"contract": "profile", "contract_version": 1}, name="real.json")
        link = self.w.base / "link.json"
        os.symlink(str(real), str(link))
        self.w.json_cli(link, "profile", "set-tier", "large", "--json")
        self.assertTrue(os.path.islink(str(link)))
        self.assertEqual(json.loads(real.read_text())["tier"], "large")

    def test_an_unreadable_profile_stops_before_anything_changes(self):
        p = self.w.write_profile({"contract": "profile", "contract_version": 1})
        p.write_text("{not json")
        r = self.w.cli(p, "profile", "set-tier", "small")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(p.read_text(), "{not json")



class TestTierSmallByMemory(Base):
    """Tier small's embedder follows the Mac's memory when set-tier writes it (tiers.embedder_for), and a
    profile that already names one keeps it."""

    def written(self, profile):
        return json.loads(profile.read_text(encoding="utf-8"))["models"]["embedder"]

    def test_without_the_option_the_memory_decides(self):
        for gib, want, other in (("8", SMALL_8, SMALL_16), ("11.99", SMALL_8, SMALL_16), ("12", SMALL_16, SMALL_8),
                                 ("16", SMALL_16, SMALL_8), ("23.99", SMALL_16, SMALL_8), ("64", SMALL_16, SMALL_8)):
            for word in ("small", "1") + (("auto",) if float(gib) < 24 else ()):
                with self.subTest(gib=gib, word=word):
                    p = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "large",
                                              "models": {"embedder": "nemotron3-8b", "reranker": RERANK}})
                    out = self.w.json_cli(p, "profile", "set-tier", word, "--json", HAYFIND_FAKE_MEMSIZE_GB=gib)
                    self.assertEqual((out["tier_name"], out["changes"]["models.embedder"]["now"]), ("small", want))
                    self.assertEqual(self.written(p), want)
                    self.assertEqual((out["selection"]["target"], out["warnings"]), (want, []))
                    r = self.w.cli(p, "profile", "set-tier", "small", "--embedder", "f2llm-v2-4b",
                                   HAYFIND_FAKE_MEMSIZE_GB=gib)
                    self.assertEqual(r.returncode, 2, r.stderr)
                    self.assertIn("tier small offers %s or %s, not f2llm-v2-4b" % (want, other), r.stderr)
                    self.assertEqual(self.written(p), want, "refused: nothing written")

    def test_the_option_writes_either_on_both(self):
        for gib in ("8", "16"):
            for emb in (SMALL_8, SMALL_16):
                with self.subTest(gib=gib, emb=emb):
                    p = self.w.write_profile({"contract": "profile", "contract_version": 1}, name="p%s.json" % gib)
                    out = self.w.json_cli(p, "profile", "set-tier", "small", "--embedder", emb, "--json",
                                          HAYFIND_FAKE_MEMSIZE_GB=gib)
                    self.assertEqual((out["tier_name"], self.written(p), out["warnings"]), ("small", emb, []))
                    again = self.w.json_cli(p, "profile", "set-tier", "small", "--embedder", emb, "--json",
                                            HAYFIND_FAKE_MEMSIZE_GB=gib)
                    self.assertEqual(again["changes"], {}, "asked for what it has: nothing changes")

    def test_a_profile_already_written_keeps_its_embedder(self):
        old = {"contract": "profile", "contract_version": 1, "tier": "small", "models": {"embedder": SMALL_8}}
        p = self.w.write_profile(old)
        before = p.read_bytes()
        for gib in ("8", "16", "64"):
            with self.subTest(gib=gib):
                show = self.w.json_cli(p, "models", "show", "--json", HAYFIND_FAKE_MEMSIZE_GB=gib)
                self.assertEqual((show["tier"], show["main"], show["next"]), (1, SMALL_8, None))
                st = self.w.json_cli(p, "status", "--json", "--no-scan", HAYFIND_FAKE_MEMSIZE_GB=gib)
                self.assertEqual((st["models"]["tier"], st["models"]["main"], st["models"]["next"]), (1, SMALL_8, None))
                self.assertNotIn("warnings", st)
                text = self.w.cli(p, "status", "--no-scan", HAYFIND_FAKE_MEMSIZE_GB=gib).stdout
                self.assertNotIn(SMALL_16, text)
                kept = self.w.json_cli(p, "profile", "set-tier", "small", "--embedder", SMALL_8, "--json",
                                       HAYFIND_FAKE_MEMSIZE_GB=gib)
                self.assertEqual(kept["changes"], {})
                self.assertEqual(p.read_bytes(), before, "nothing reads the memory into a profile already written")
        # set-tier without --embedder on a 16 GiB Mac: the change is the command's, and it says so, beside.
        old_space = self.w.space(p, SMALL_8)
        dry = self.w.json_cli(p, "profile", "set-tier", "small", "--dry-run", "--json", HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(dry["changes"], {"models.embedder": {"was": SMALL_8, "now": SMALL_16}})
        self.assertEqual(p.read_bytes(), before)
        out = self.w.json_cli(p, "profile", "set-tier", "small", "--json", HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(out["changes"], {"models.embedder": {"was": SMALL_8, "now": SMALL_16}})
        self.assertEqual((out["pinned"], out["selection"]["main"], out["selection"]["next"]),
                         ("pinned", SMALL_8, SMALL_16))
        self.assertIn("searches keep %s (%s) until %s" % (SMALL_8, old_space.name, SMALL_16), out["notes"][0])
        self.assertEqual(self.written(p), SMALL_16)

# ====================================================================== beside, never in place


class TestBesideNeverInPlace(Base):
    def test_a_complete_space_keeps_serving_while_the_new_one_builds(self):
        p = self.w.write_profile(OWNER_SHAPED)
        old = self.w.space(p, "nemotron3-8b")
        self.w.space(p, "f2llm-v2-4b")                       # the challenger's: stays as it is too
        before = tree_digest(self.w.vec)
        out = self.w.json_cli(p, "profile", "set-tier", "small", "--json")
        self.assertEqual(out["pinned"], "pinned")
        sel = out["selection"]
        self.assertEqual((sel["main"], sel["main_from"], sel["next"], sel["target"]),
                         ("nemotron3-8b", "record", SMALL_16, SMALL_16))
        self.assertIn("searches keep nemotron3-8b (%s) until %s (%s-" % (old.name, SMALL_16, SMALL_16), out["notes"][0])
        rec = json.loads((self.w.vec / "main.json").read_text())
        self.assertEqual((rec["key"], rec["dtype"], rec["folder"]), ("nemotron3-8b", "bfloat16", old.name))
        after = tree_digest(self.w.vec)
        self.assertEqual(sorted(set(after) - set(before)), ["main.json"], "only the record is new")
        self.assertEqual({k: v for k, v in after.items() if k != "main.json"}, before, "no old file touched")
        self.assertFalse(any(k.startswith(SMALL_16) for k in after), "nothing of the new space yet")
        show = self.w.json_cli(p, "models", "show", "--json")
        self.assertEqual((show["main"], show["next"], show["dtype"], show["main_dtype"]),
                         ("nemotron3-8b", SMALL_16, "float16", "bfloat16"))
        self.assertEqual(show["spaces"]["main"]["folder"], old.name)
        # Back again before the new space was complete: nothing to build, the record still names it.
        out = self.w.json_cli(p, "profile", "set-tier", "large", "--json")
        self.assertEqual((out["pinned"], out["selection"]["main"], out["selection"]["next"]),
                         (None, "nemotron3-8b", None))
        self.assertEqual(out["notes"], [], "the recorded space serves on: nothing to say")

    def test_an_incomplete_space_is_kept_too(self):
        p = self.w.write_profile(OWNER_SHAPED)
        old = self.w.space(p, "nemotron3-8b", complete=False)
        before = tree_digest(self.w.vec)
        out = self.w.json_cli(p, "profile", "set-tier", "medium", "--json")
        self.assertEqual(out["pinned"], "pinned")
        self.assertEqual(json.loads((self.w.vec / "main.json").read_text())["folder"], old.name)
        self.assertEqual((out["selection"]["main"], out["selection"]["main_folder"], out["selection"]["next"]),
                         ("nemotron3-8b", old.name, "f2llm-v2-4b"))
        after = tree_digest(self.w.vec)
        self.assertEqual({k: v for k, v in after.items() if k != "main.json"}, before, "no old file touched")
        show = self.w.json_cli(p, "models", "show", "--json")
        self.assertEqual((show["main"], show["next"], show["spaces"]["main"]["folder"]),
                         ("nemotron3-8b", "f2llm-v2-4b", old.name))

    def test_with_no_vectors_anywhere_the_new_embedder_serves_at_once(self):
        p = self.w.write_profile(OWNER_SHAPED)
        out = self.w.json_cli(p, "profile", "set-tier", "medium", "--json")
        self.assertIsNone(out["pinned"])
        self.assertFalse((self.w.vec / "main.json").exists())
        self.assertEqual((out["selection"]["main"], out["selection"]["next"]), ("f2llm-v2-4b", None))
        self.assertIn("no vector space holds vectors yet", out["notes"][0])

# ====================================================================== models


class TestModels(Base):
    def test_show(self):
        p = self.w.write_profile(OWNER_SHAPED)
        out = self.w.json_cli(p, "models", "show", "--json", HAYFIND_FAKE_MEMSIZE_GB=16)
        self.assertEqual((out["tier"], out["main"], out["challenger"], out["reranker"], out["next"]),
                         (3, "nemotron3-8b", "f2llm-v2-4b", RERANK, None))
        self.assertEqual(sorted(out["spaces"]), ["challenger", "main", "reranker"])
        self.assertEqual((out["spaces"]["main"]["index_peak_gib"], out["spaces"]["challenger"]["index_peak_gib"]),
                         (24.3, 12.7))
        self.assertEqual(out["spaces"]["main"]["dtype"], "bfloat16")
        self.assertEqual(out["spaces"]["reranker"]["query_gib"], 21.9)
        self.assertEqual(out["this_mac"], {"memsize_gib": 16.0, "picks_tier": 1})
        r = self.w.cli(p, "models", "show", HAYFIND_FAKE_MEMSIZE_GB=64)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("tier 3 (large), dtype bfloat16", r.stdout)
        self.assertIn("this Mac: 64.0 GiB, which picks tier 3", r.stdout)

    def test_challenger_ready(self):
        stranger = self.w.write_profile({"contract": "profile", "contract_version": 1}, name="s.json")
        r = self.w.cli(stranger, "models", "challenger-ready")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("no challenger", r.stdout)
        p = self.w.write_profile(OWNER_SHAPED)
        out = json.loads(self.w.cli(p, "models", "challenger-ready", "--json").stdout)
        self.assertEqual(out["ready"], False)
        self.assertIn("no vectors yet", out["why"])
        d = self.w.space(p, "f2llm-v2-4b", complete=False)
        r = self.w.cli(p, "models", "challenger-ready")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("challenger ready: f2llm-v2-4b", r.stdout)
        (d / "model.json").write_text(json.dumps({"model": "something/else"}))
        r = self.w.cli(p, "models", "challenger-ready")
        self.assertEqual(r.returncode, 1)
        self.assertIn("doesn't match", r.stdout)

    def test_unknown_subcommands_are_usage_errors(self):
        p = self.w.write_profile(OWNER_SHAPED)
        for args in (("models",), ("models", "bogus"), ("profile",), ("profile", "set-tier")):
            self.assertEqual(self.w.cli(p, *args).returncode, 2, args)

# ====================================================================== status


class TestStatus(Base):
    def status(self, p):
        return self.w.json_cli(p, "status", "--json", "--no-scan")

    def test_the_owners_shape(self):
        p = self.w.write_profile(OWNER_SHAPED)
        st = self.status(p)
        self.assertEqual(st["models"], {"tier": 3, "tier_name": "large", "exact_only": False, "main": "nemotron3-8b",
                                        "main_from": "profile", "next": None, "challenger": "f2llm-v2-4b",
                                        "reranker": RERANK, "dtype": "bfloat16", "reranker_state": "on"})
        self.assertEqual(sorted(st["vectors"]), ["challenger", "main"])
        self.assertEqual(st["vectors"]["main"]["key"], "nemotron3-8b")
        self.assertNotIn("warnings", st)
        text = self.w.cli(p, "status", "--no-scan").stdout
        self.assertIn("models: tier 3 (large) · bfloat16", text)

    def test_exact_only(self):
        p = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "exact"})
        st = self.status(p)
        self.assertEqual((st["models"]["exact_only"], st["vectors"]["main"]),
                         (True, {"key": None, "folder": None, "coverage": None}))
        text = self.w.cli(p, "status", "--no-scan").stdout
        self.assertIn("models: tier 0 (exact) · exact search only", text)
        self.assertIn("vectors main: none (exact search only)", text)
        self.assertIn("vectors challenger: none (none configured)", text)

    def test_a_new_space_being_built_is_shown_beside(self):
        p = self.w.write_profile(OWNER_SHAPED)
        self.w.space(p, "nemotron3-8b")
        self.w.json_cli(p, "profile", "set-tier", "medium", "--json")
        st = self.status(p)
        self.assertEqual((st["models"]["main"], st["models"]["next"], st["models"]["main_from"]),
                         ("nemotron3-8b", "f2llm-v2-4b", "record"))
        self.assertEqual(st["vectors"]["next"]["key"], "f2llm-v2-4b")
        self.assertIsNone(st["vectors"]["next"]["coverage"])
        text = self.w.cli(p, "status", "--no-scan").stdout
        self.assertRegex(text, r"vectors next \(f2llm-v2-4b-[0-9a-f]{8}\): none yet; becomes main once complete")

    def test_a_space_in_another_dtype_is_shown_as_it_is(self):
        p = self.w.write_profile(OWNER_SHAPED)                       # tier large: bfloat16
        fp16 = self.w.space(p, "nemotron3-8b", dtype="float16")      # an existing space, built in float16
        st = self.status(p)
        self.assertEqual((st["models"]["main"], st["models"]["main_from"], st["models"]["next"]),
                         ("nemotron3-8b", "existing", "nemotron3-8b"))
        self.assertEqual(st["vectors"]["main"]["folder"], fp16.name)
        self.assertEqual(st["vectors"]["main"]["coverage"]["pct"], 100.0)
        self.assertNotEqual(st["vectors"]["next"]["folder"], fp16.name)
        self.assertIsNone(st["vectors"]["next"]["coverage"])
        show = self.w.json_cli(p, "models", "show", "--json")
        self.assertEqual((show["spaces"]["main"]["folder"], show["spaces"]["main"]["dtype"]), (fp16.name, "float16"))
        self.assertEqual((show["spaces"]["next"]["key"], show["spaces"]["next"]["dtype"]), ("nemotron3-8b", "bfloat16"))
        out = self.w.json_cli(p, "profile", "set-tier", "medium", "--json")
        self.assertEqual((out["pinned"], out["selection"]["main_folder"]), ("pinned", fp16.name))
        self.assertEqual(json.loads((self.w.vec / "main.json").read_text())["dtype"], "float16")

    def test_a_tier_that_names_another_embedder_warns(self):
        p = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "large"})
        st = self.status(p)
        self.assertEqual(len(st["warnings"]), 1)
        self.assertTrue(st["warnings"][0].startswith("models: the profile's tier is large"))


if __name__ == "__main__":
    unittest.main()
