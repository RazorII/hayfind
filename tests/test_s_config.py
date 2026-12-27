"""test_s_config.py - the profile: defaults (checked against docs/contracts.md), loading, merging,
validation, the resolved settings and the command line.

    scripts/run-tests.sh test_s_config

Standard library only. Every profile is written to a temp folder; HOME is always passed in, so nothing
reads or writes the real home folder.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

from _harness import DOCS, PKG, SRC as _SRC   # noqa: E402  (puts the package on sys.path; work tree or deploy)

from hayfind import config as P      # noqa: E402
from _legacy_zone import TEST_OVERLAY, run_zone, zone_of   # noqa: E402

CONTRACTS = DOCS / "contracts.md"
NO_DOCS = "docs/ is not deployed: the contract check runs in a work tree"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "profile-legacy.template.json"


def contracts_profile_block():
    """The first ```json block of section 4.1 of docs/contracts.md, parsed."""
    text = CONTRACTS.read_text(encoding="utf-8")
    start = text.index("\n### 4.1 ")
    end = text.index("\n### 4.2 ", start)
    m = re.search(r"```json\n(.*?)\n```", text[start:end], re.S)
    if m is None:
        raise AssertionError("no JSON block in section 4.1 of docs/contracts.md")
    return json.loads(m.group(1))


def _keys(d, prefix=""):
    out = []
    for k, v in d.items():
        dotted = prefix + k
        out.append(dotted)
        if isinstance(v, dict):
            out.extend(_keys(v, dotted + "."))
    return out


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hf-cfg-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = {"HOME": str(self.home)}

    def tearDown(self):
        shutil.rmtree(str(self.tmp), ignore_errors=True)

    def write(self, obj, name="profile.json"):
        p = self.tmp / name
        p.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")
        return str(p)


class TestFolders(_Tmp):
    """The folder keys and the two versions (4.1): 0.1.7 reads both, and a wrong row stops every command."""

    def load(self, **over):
        return P.load(self.write(dict({"contract": "profile"}, **over)), env=self.env)

    def refused(self, key, text, **over):
        with self.assertRaises(P.ProfileError) as cm:
            self.load(**over)
        self.assertEqual((cm.exception.code, cm.exception.key), ("bad_value", key))
        self.assertIn(text, str(cm.exception))
        self.assertNotIn("can't use your profile", str(cm.exception))      # what reads it says that part itself

    def test_both_versions_load(self):
        rows = [{"path": "~/Papers", "index": True, "skip": ["*.log"]}, {"path": "~/Papers/old", "index": False}]
        new = self.load(contract_version=2, locations=rows, id_roots=["~/Papers"], exclude={"patterns": ["*.bak"]})
        self.assertEqual((new.get("locations"), new.get("exclude.patterns"), new.warnings), (rows, ["*.bak"], ()))
        self.assertEqual(self.load(contract_version=1, roots=["~/Papers"]).get("locations"), None)
        self.assertEqual(self.load(contract_version=2, locations=[]).get("locations"), [])

    def test_locations_go_with_version_2_only(self):
        row = [{"path": "/x", "index": True}]
        self.refused("contract_version", "contract_version", contract_version=1, locations=row, id_roots=["/x"])
        self.refused("contract_version", "contract_version", locations=row, id_roots=["/x"])
        self.refused("locations", "locations", contract_version=2, roots=["/x"])
        self.refused("locations", "locations", contract_version=1, id_roots=["/x"])

    def test_wrong_rows_are_refused(self):
        for bad in ({"path": "/x", "indexx": False}, {"path": "x"}, {"path": "/x", "index": 1}, {"index": True}, "/x"):
            self.refused("locations", "", contract_version=2, id_roots=["/x"], locations=[bad])
        self.refused("locations", "", contract_version=2, locations="/x")
        self.refused("id_roots", "id_roots", contract_version=2, locations=[{"path": "/x", "index": True}])
        self.refused("exclude.patterns", "", contract_version=2, locations=[], exclude={"patterns": ["a/b"]})

    def test_patterns_beside_roots_say_so(self):
        prof = self.load(contract_version=1, exclude={"patterns": ["*.bak"]})
        self.assertEqual(len([w for w in prof.warnings if "exclude.patterns" in w]), 1)


class TestNewKeys(_Tmp):
    def test_defaults_and_values(self):
        none = P.load(env=self.env)
        for key, default, good, bad in (
                ("schedule.big", "idle", ["idle", "night", "never"], ["now", "off", None]),
                ("schedule.new", "now", ["now", "idle", "night"], ["never", None]),
                ("schedule.night", "01:00-06:00", ["22:30-05:00", "00:00-23:59"], ["01:00-01:00", "1-6", "25:00-06:00"]),
                ("scans.answer", None, [None, "index", "pdf", "none"], ["yes", True]),
                ("order.first", [], [["notes"], ["~/Work", "/Volumes/x/y", "pages", "~"]], []),
                ("suggest.share", "counts", ["counts", "names"], ["all", None]),
                ("names.search", False, [True, False], [1, "yes", None])):
            self.assertEqual(none.get(key), default, key)
            self.assertIsNone(none.given(key), key)
            top, _, leaf = key.partition(".")
            for v in good:
                prof = P.load(self.write({"contract": "profile", "contract_version": 1, top: {leaf: v}}), env=self.env)
                self.assertEqual((prof.get(key), prof.given(key), prof.warnings), (v, v, ()), key)
            for v in bad:
                with self.assertRaises(P.ProfileError, msg="%s %r" % (key, v)) as cm:
                    P.load(self.write({"contract": "profile", top: {leaf: v}}), env=self.env)
                self.assertEqual(cm.exception.key, key)

    def test_quiet_hours_from_and_to_the_same_time_still_load(self):
        for hours in ("22:00-22:00", "01:00-06:00"):
            self.assertEqual(P.load(self.write({"contract": "profile", "schedule": {
                "quiet_hours": hours, "night": "01:00-06:00"}}), env=self.env).get("schedule.quiet_hours"), hours)

    def test_which_schedule_counts(self):
        for keys, want in (({}, ("idle", "now", "default")),
                           ({"policy": "idle"}, ("idle", "now", "old")), ({"policy": "light"}, ("never", "now", "old")),
                           ({"policy": "off"}, ("off", "off", "old")),
                           ({"big": "night"}, ("night", "now", "new")), ({"new": "idle"}, ("idle", "idle", "new")),
                           ({"big": "night", "new": "night", "policy": "idle"}, ("night", "night", "new")),
                           ({"big": "never", "new": "idle", "policy": "light"}, ("never", "idle", "new")),
                           ({"big": "night", "new": "idle", "policy": "light"}, ("never", "now", "changed back")),
                           ({"big": "never", "new": "idle", "policy": "idle"}, ("idle", "now", "changed back")),
                           ({"big": "idle", "new": "now", "policy": "off"}, ("off", "off", "changed back"))):
            self.assertEqual(P.schedule_in_force(P.load(self.write({"contract": "profile", "schedule": keys}),
                                                        env=self.env)), want, keys)


class TestDefaults(unittest.TestCase):
    @unittest.skipUnless(CONTRACTS.is_file(), NO_DOCS)
    def test_defaults_equal_the_contract(self):
        self.assertEqual(P.defaults(), contracts_profile_block())

    def test_amended_roots_are_empty(self):
        self.assertEqual(P.defaults()["roots"], [])
        self.assertIsNone(P.defaults()["timezone"])

    def test_deep_copy(self):
        d = P.defaults()
        d["models"]["embedder"] = "x"
        d["roots"].append("/x")
        self.assertEqual(P.defaults()["models"]["embedder"], "f2llm-v2-0.6b")
        self.assertEqual(P.defaults()["roots"], [])

    def test_constants(self):
        self.assertEqual(P.CONTRACT, "profile")
        self.assertEqual((P.CONTRACT_VERSION, P.NEWEST_VERSION), (1, 2))
        self.assertEqual(P.DEFAULT_PATH, "~/.config/hayfind/profile.json")
        self.assertEqual(P.ENV_PROFILE, "HAYFIND_PROFILE")
        self.assertFalse(hasattr(P, "PLACEHOLDERS"))       # the tiers are measured: no default waits on a number
        self.assertEqual(set(P.ERROR_CODES), {"unreadable", "not_json", "not_object", "wrong_contract",
                                              "newer_version", "bad_value"})

    @unittest.skipUnless(CONTRACTS.is_file(), NO_DOCS)
    def test_schema_covers_every_contract_key_and_the_additions(self):
        for k in _keys(contracts_profile_block()):
            pat, fld = P.schema_entry(k)
            self.assertIsNotNone(fld, k)
        for k in ("readers.convo.anything", "models.challenger", "gpu.lock_dir", "tools.gitleaks", "tools.extra_path",
                  "pages.fetch", "log.owner_initiator", "exclude.dir_names", "sources.apple_notes",
                  "pools.family.sources"):
            self.assertIsNotNone(P.schema_entry(k)[1], k)
        self.assertEqual(P.schema_entry("tools.extra_path")[0], "tools.extra_path")
        self.assertEqual(P.schema_entry("readers.convo")[0], "readers.<name>")
        self.assertIsNone(P.schema_entry("nonsense")[1])

    def test_schema_defaults_of_additions(self):
        self.assertIs(P.SCHEMA["pages.fetch"].default, False)
        self.assertEqual(P.SCHEMA["log.owner_initiator"].default, "owner")
        self.assertIsNone(P.SCHEMA["gpu.lock_dir"].default)
        self.assertEqual(P.SCHEMA["exclude.dir_names"].default, [])

    def test_schema_defaults_match_the_defaults_block(self):
        d = P.defaults()
        for k in _keys(d):
            if "<" in k:
                continue
            cur = d
            for part in k.split("."):
                cur = cur[part]
            fld = P.SCHEMA.get(k)
            if fld is not None and not isinstance(cur, dict):
                self.assertEqual(fld.default, cur, k)

    def test_defaults_pass_the_schema(self):
        prof = P.loads(json.dumps(P.defaults()))
        self.assertEqual(prof.warnings, ())


class TestLoad(_Tmp):
    def test_missing_default_file_means_defaults(self):
        prof = P.load(env=self.env)
        self.assertIsNone(prof.source)
        self.assertEqual(prof.data, P.defaults())

    def test_missing_named_file_raises(self):
        with self.assertRaises(P.ProfileError) as cm:
            P.load(str(self.tmp / "typo.json"), env=self.env)
        self.assertEqual(cm.exception.code, "unreadable")
        env = dict(self.env, HAYFIND_PROFILE=str(self.tmp / "typo.json"))
        with self.assertRaises(P.ProfileError) as cm:
            P.load(env=env)
        self.assertEqual(cm.exception.code, "unreadable")

    def test_precedence_argument_env_default(self):
        cfg = self.home / ".config" / "hayfind"
        cfg.mkdir(parents=True)
        (cfg / "profile.json").write_text(json.dumps({"contract": "profile", "tier": "medium"}), encoding="utf-8")
        envp = self.write({"contract": "profile", "tier": "large"}, "env.json")
        argp = self.write({"contract": "profile", "tier": "exact"}, "arg.json")
        self.assertEqual(P.load(env=self.env).get("tier"), "medium")
        env = dict(self.env, HAYFIND_PROFILE=envp)
        self.assertEqual(P.load(env=env).get("tier"), "large")
        self.assertEqual(P.load(argp, env=env).get("tier"), "exact")
        self.assertEqual(P.load(argp, env=env).source, argp)

    def test_tilde_in_named_path(self):
        (self.home / "p.json").write_text(json.dumps({"contract": "profile"}), encoding="utf-8")
        self.assertEqual(P.load("~/p.json", env=self.env).source, str(self.home / "p.json"))

    def test_not_json_not_object(self):
        with self.assertRaises(P.ProfileError) as cm:
            P.load(self.write("{nope"), env=self.env)
        self.assertEqual(cm.exception.code, "not_json")
        with self.assertRaises(P.ProfileError) as cm:
            P.load(self.write(b"\xff\xfe".decode("latin-1")), env=self.env)
        self.assertEqual(cm.exception.code, "not_json")
        with self.assertRaises(P.ProfileError) as cm:
            P.load(self.write([1, 2]), env=self.env)
        self.assertEqual(cm.exception.code, "not_object")

    def test_unreadable_folder(self):
        with self.assertRaises(P.ProfileError) as cm:
            P.load(str(self.tmp), env=self.env)
        self.assertEqual(cm.exception.code, "unreadable")

    def test_contract_and_version(self):
        with self.assertRaises(P.ProfileError) as cm:
            P.load(self.write({"contract": "text-record"}), env=self.env)
        self.assertEqual((cm.exception.code, cm.exception.key), ("wrong_contract", "contract"))
        with self.assertRaises(P.ProfileError) as cm:
            P.load(self.write({"tier": "small"}), env=self.env)
        self.assertEqual(cm.exception.code, "wrong_contract")
        with self.assertRaises(P.ProfileError) as cm:
            P.load(self.write({"contract": "profile", "contract_version": 3}), env=self.env)
        self.assertEqual(cm.exception.code, "newer_version")
        with self.assertRaises(P.ProfileError) as cm:
            P.load(self.write({"contract": "profile", "contract_version": "1"}), env=self.env)
        self.assertEqual(cm.exception.code, "bad_value")
        prof = P.load(self.write({"contract": "profile"}), env=self.env)
        self.assertEqual(prof.get("contract_version"), 1)
        self.assertTrue(any("contract_version" in w for w in prof.warnings))

    def test_deep_merge_lists_and_null_replace(self):
        prof = P.load(self.write({"contract": "profile", "models": {"reranker": "big"},
                                  "schedule": {"quiet_hours": "22:00-07:00"}, "roots": ["/a"],
                                  "tags": {"marker_file": None}, "exclude": {"paths": []}}), env=self.env)
        self.assertEqual(prof.get("models"), {"embedder": "f2llm-v2-0.6b", "reranker": "big", "device": "auto"})
        self.assertEqual(prof.get("schedule.idle_min_s"), 300)
        self.assertEqual(prof.get("schedule.quiet_hours"), "22:00-07:00")
        self.assertEqual(prof.get("roots"), ["/a"])
        self.assertIsNone(prof.get("tags.marker_file"))
        self.assertEqual(prof.get("tags.depth"), 1)

    def test_null_replaces_an_object_and_is_refused(self):
        with self.assertRaises(P.ProfileError) as cm:
            P.load(self.write({"contract": "profile", "models": None}), env=self.env)
        self.assertEqual((cm.exception.code, cm.exception.key), ("bad_value", "models"))

    def test_merge_function(self):
        base = {"a": {"b": 1, "c": [1]}, "d": 2}
        out = P.merge(base, {"a": {"c": [2], "e": None}, "d": None})
        self.assertEqual(out, {"a": {"b": 1, "c": [2], "e": None}, "d": None})
        self.assertEqual(base, {"a": {"b": 1, "c": [1]}, "d": 2})

    def test_bad_values_name_the_key(self):
        cases = [
            ({"tier": "huge"}, "tier"),
            ({"tier": 1}, "tier"),
            ({"roots": "/a"}, "roots"),
            ({"roots": ["relative/path"]}, "roots"),
            ({"roots": [3]}, "roots"),
            ({"models": {"device": "gpu"}}, "models.device"),
            ({"tags": {"depth": "2"}}, "tags.depth"),
            ({"tags": {"depth": True}}, "tags.depth"),
            ({"tags": {"depth": -1}}, "tags.depth"),
            ({"schedule": {"quiet_hours": "late"}}, "schedule.quiet_hours"),
            ({"schedule": {"thermal_max": "hot"}}, "schedule.thermal_max"),
            ({"schedule": {"heavy_needs_ac": "yes"}}, "schedule.heavy_needs_ac"),
            ({"memory": {"reranker_min_free_gib": -1}}, "memory.reranker_min_free_gib"),
            ({"memory": {"max_model_procs": 0}}, "memory.max_model_procs"),
            ({"timezone": "Mars/Olympus"}, "timezone"),
            ({"launchd": {"label_prefix": "nodots"}}, "launchd.label_prefix"),
            ({"tools": {"gitleaks": "gitleaks"}}, "tools.gitleaks"),
            ({"tools": {"extra_path": "/opt/x"}}, "tools.extra_path"),
            ({"sources": {"apple_notes": "yes"}}, "sources.apple_notes"),
            ({"pages": {"fetch": 1}}, "pages.fetch"),
            ({"log": {"owner_initiator": "Owner Name"}}, "log.owner_initiator"),
            ({"gpu": {"lock_dir": "run"}}, "gpu.lock_dir"),
            ({"pools": {"family": {"sources": "convo"}}}, "pools.family.sources"),
            ({"readers": {"convo": []}}, "readers.convo"),
            ({"notify": {"backend": ""}}, "notify.backend"),
        ]
        for data, key in cases:
            body = dict({"contract": "profile"}, **data)
            with self.assertRaises(P.ProfileError, msg=key) as cm:
                P.load(self.write(body), env=self.env)
            self.assertEqual((cm.exception.code, cm.exception.key), ("bad_value", key), data)
            self.assertIn(key, str(cm.exception))

    def test_good_values(self):
        body = {"contract": "profile", "contract_version": 1, "tier": "large", "timezone": "Europe/Paris", "tags": {"depth": 0},
                "models": {"reranker": None, "challenger": "f2llm-v2-4b", "device": "mps"},
                "memory": {"reranker_min_free_gib": 24.5}, "tools": {"curl": "/usr/bin/curl", "extra_path": ["/opt/x"]},
                "pools": {"family": {"sources": ["files"], "path_prefixes": ["~/Shared"]}},
                "readers": {"files": {"anything": [1, {"x": None}]}}, "gpu": {"lock_dir": "~/locks"},
                "launchd": {"label_prefix": "org.example.test"}, "notify": {"backend": "smtp"}}
        prof = P.load(self.write(body), env=self.env)
        self.assertEqual(prof.warnings, ())
        self.assertEqual(prof.get("readers.files.anything"), [1, {"x": None}])

    def test_unknown_keys_warn(self):
        prof = P.load(self.write({"contract": "profile", "contract_version": 1, "colour": "blue", "models": {"size": 3},
                                  "tools": {"Odd-Name": "/x"}}), env=self.env)
        self.assertEqual(sorted(prof.warnings), ["unknown key colour (ignored)", "unknown key models.size (ignored)",
                                                 "unknown key tools.Odd-Name (ignored)"])
        self.assertIsNone(prof.get("colour"))                   # ignored: left out of the profile
        self.assertNotIn("colour", prof.data)
        self.assertNotIn("size", prof.data["models"])
        self.assertNotIn("Odd-Name", prof.data["tools"])


class TestIgnoredKeys(_Tmp):
    """An unknown key is warned about and left out, so nothing downstream ever sees it."""

    def load(self, body):
        return P.load(self.write(dict({"contract": "profile", "contract_version": 1}, **body)), env=self.env)

    def test_a_dotted_key_is_unknown_never_its_nested_twin(self):
        prof = self.load({"exclude.paths": ["~/Private"], "pages.fetch": True, "models.embedder": "x",
                          "tools.extra_path": ["/opt/x"], "schedule.idle_min_s": "not a number",
                          "exclude": {"paths.more": ["~/Other"]}})
        self.assertEqual(sorted(prof.warnings), [
            "unknown key exclude.paths (ignored; keys nest: write exclude.paths as an object)",
            "unknown key exclude.paths.more (ignored; keys nest: write paths.more as an object)",
            "unknown key models.embedder (ignored; keys nest: write models.embedder as an object)",
            "unknown key pages.fetch (ignored; keys nest: write pages.fetch as an object)",
            "unknown key schedule.idle_min_s (ignored; keys nest: write schedule.idle_min_s as an object)",
            "unknown key tools.extra_path (ignored; keys nest: write tools.extra_path as an object)"])
        self.assertEqual(prof.get("exclude.paths"), [])
        self.assertIs(prof.get("pages.fetch"), False)
        self.assertEqual(prof.get("models.embedder"), P.defaults()["models"]["embedder"])
        self.assertFalse([k for k in prof.data if "." in k])
        self.assertEqual(P.effective(prof, self.env)["tools.extra_path"], [])

    def test_ignored_entries_never_reach_the_resolved_settings(self):
        prof = self.load({"readers": {"Bad-Name": 5, "x": {"a": 1}, "convo": {"a": 1}},
                          "pools": {"Family": {"sources": ["Not A Name"], "path_prefixes": ["relative/x"]}},
                          "sources": {"Notes-App": "yes", "s": True, "a" * 25: False},
                          "tools": {"Curl": 7}})
        self.assertEqual(sorted(prof.warnings), sorted([
            "unknown key readers.Bad-Name (ignored)", "unknown key readers.x (ignored)",
            "unknown key pools.Family (ignored)", "unknown key sources.Notes-App (ignored)",
            "unknown key sources.s (ignored)", "unknown key sources.%s (ignored)" % ("a" * 25),
            "unknown key tools.Curl (ignored)"]))
        eff = P.effective(prof, self.env)
        bad = ("Bad-Name", "Family", "Notes-App", "Curl", "readers.x.", "sources.s", "a" * 25)
        self.assertEqual([k for k in eff if any(b in k for b in bad)], [])
        self.assertEqual(eff["readers.convo.a"], 1)
        code, out, _ = run_main("show", env=dict(self.env, HAYFIND_PROFILE=self.write(
            {"contract": "profile", "contract_version": 1, "readers": {"Bad-Name": 5}, "pools": {"Family": {"sources": ["X"]}},
             "sources": {"Notes-App": "yes"}, "tools": {"Curl": 7}}, "show.json")))
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)["warnings"]), 4)

    def test_pool_names_still_take_the_wide_pattern(self):
        prof = self.load({"pools": {"home": {"sources": ["convo"]}}})   # a pool needn't be a reader name
        self.assertEqual(prof.warnings, ())
        self.assertEqual(P.effective(prof, self.env)["pools.home.sources"], ["convo"])

    def test_a_hand_built_profile_with_odd_shapes_resolves(self):
        prof = P.Profile(dict(P.defaults(), readers={"convo": 5, "files": {"a": 1}}, pools={"p": 3, "q": {"sources": "x"}},
                              sources={"convo": "yes", "files": True}, tools={"curl": 7, "git": "/usr/bin/git"}))
        eff = P.effective(prof, self.env)
        self.assertEqual(eff["readers.files.a"], 1)
        self.assertEqual(eff["pools.q.sources"], [])
        self.assertEqual(eff["sources.files"], True)
        self.assertNotIn("sources.convo", eff)
        self.assertEqual((eff.get("tools.curl"), eff["tools.git"]), (None, "/usr/bin/git"))

    def test_reader_names_take_the_registrys_bounds(self):
        from hayfind import registry
        self.assertEqual(P._READER.pattern, registry.NAME_RE.pattern)
        for k in ("x", "a" * 25, "Convo", "1abc"):
            with self.subTest(name=k):
                self.assertEqual(self.load({"sources": {k: True}}).warnings, ("unknown key sources.%s (ignored)" % k,))
                self.assertEqual(self.load({"readers": {k: {}}}).warnings, ("unknown key readers.%s (ignored)" % k,))
                with self.assertRaises(P.ProfileError) as cm:
                    self.load({"pools": {"home": {"sources": [k]}}})
                self.assertEqual(cm.exception.key, "pools.home.sources")
        self.assertEqual(self.load({"sources": {"a" * 24: True, "ab": False}}).warnings, ())

    def test_paths_are_absolute_or_start_with_tilde_slash(self):
        for good in ("/x", "~", "~/x"):
            self.assertEqual(self.load({"roots": [good]}).warnings, (), good)
        for bad in ("~someone/Docs", "~x", "relative/x", "./x"):
            with self.subTest(path=bad):
                with self.assertRaises(P.ProfileError) as cm:
                    self.load({"roots": [bad]})
                self.assertEqual(cm.exception.key, "roots")

    def test_a_byte_order_mark_is_read(self):
        p = self.tmp / "bom.json"
        p.write_bytes(b"\xef\xbb\xbf" + json.dumps({"contract": "profile", "tier": "large"}).encode("utf-8"))
        self.assertEqual(P.load(str(p), env=self.env).get("tier"), "large")
        self.assertEqual(P.loads("\ufeff" + json.dumps({"contract": "profile"})).warnings,
                         ("contract_version is missing; read as 1",))

    def test_the_prefix_check_agrees_with_labels_without_importing_it(self):
        from hayfind import labels
        for v in ("org.example", "io.github.razorii.hayfind", "a.b-c.d1", "nodots", "", ".org", "org.", "org..x",
                  "1org.x", "org.-x", "org.x_y", "a." + "b" * 199, "a." + "b" * 198):
            try:
                labels.check_prefix(v)
                ok = True
            except ValueError:
                ok = False
            self.assertEqual(P._v_prefix(v) is None, ok, v)
        import subprocess
        code = ("import sys\nsys.path.insert(0, %r)\nimport hayfind.config as c\nc.load(env={'HOME': %r})\n"
                "c.loads('{\"contract\": \"profile\", \"launchd\": {\"label_prefix\": \"org.x\"}}')\n"
                "print('hayfind.labels' in sys.modules)\n" % (str(_SRC), str(self.home)))
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "False"), r.stderr)


class TestProfile(_Tmp):
    def test_frozen(self):
        prof = P.load(env=self.env)
        with self.assertRaises(AttributeError):
            prof.source = "x"
        with self.assertRaises(AttributeError):
            prof._data = {}
        d = prof.data
        d["tier"] = "large"
        self.assertEqual(prof.get("tier"), "small")
        v = prof.get("models")
        v["embedder"] = "x"
        self.assertEqual(prof.get("models.embedder"), "f2llm-v2-0.6b")

    def test_get_defaults(self):
        prof = P.load(env=self.env)
        self.assertEqual(prof.get("pages.fetch"), False)               # the schema's default
        self.assertEqual(prof.get("log.owner_initiator"), "owner")
        self.assertEqual(prof.get("pages.fetch", "given"), "given")
        self.assertIsNone(prof.get("no.such.key"))

    def test_path_list(self):
        decomposed = unicodedata.normalize("NFD", "~/Café")
        prof = P.load(self.write({"contract": "profile", "roots": [decomposed, "/abs"],
                                  "exclude": {"paths": []}, "gpu": {"lock_dir": "~/locks"}}), env=self.env)
        got = prof.path_list("roots")
        self.assertEqual(got, [unicodedata.normalize("NFC", str(self.home) + "/Café"), "/abs"])
        self.assertEqual(prof.path_list("exclude.paths"), [])
        self.assertEqual(prof.path_list("gpu.lock_dir"), [str(self.home) + "/locks"])
        self.assertEqual(prof.path_list("models.reranker"), [])

    def test_state_home_and_log_dir(self):
        self.assertEqual(P.state_home(self.env), str(self.home) + "/.hayfind")
        self.assertEqual(P.state_home(dict(self.env, HAYFIND_HOME="/tmp/hf-x")), "/tmp/hf-x")
        self.assertEqual(P.state_home(dict(self.env, HAYFIND_HOME="~/elsewhere")), str(self.home) + "/elsewhere")
        self.assertEqual(P.log_dir(self.env), str(self.home) + "/Library/Logs/hayfind")


class TestEffective(_Tmp):
    def test_defaults(self):
        eff = P.effective(P.load(env=self.env), dict(self.env, TZ="Europe/Paris"))
        self.assertEqual(eff["roots"], [])
        self.assertEqual(eff["timezone"], "Europe/Paris")             # no profile zone: the system's
        self.assertEqual(eff["path"], "/usr/bin:/bin:/usr/sbin:/sbin")
        self.assertEqual(eff["tags.marker_file"], None)
        self.assertEqual(eff["tags.depth"], 1)
        self.assertEqual(eff["pages.fetch"], False)
        self.assertEqual(eff["log.owner_initiator"], "owner")
        self.assertEqual(eff["launchd.label_prefix"], "io.github.razorii.hayfind")
        self.assertEqual(eff["state_home"], str(self.home) + "/.hayfind")
        self.assertEqual(eff["sources.claude_transcripts"], True)
        self.assertIsNone(eff["gpu.lock_dir"])

    def test_system_zone_never_utc_by_default_when_tz_known(self):
        self.assertEqual(P.system_zone({"TZ": ":Asia/Tokyo"}), "Asia/Tokyo")
        z = P.system_zone({})
        self.assertTrue(z == "UTC" or P._v_timezone(z) is None, z)

    def test_profile_values(self):
        body = {"contract": "profile", "roots": ["~/Docs"], "timezone": "Etc/GMT-5",
                "tools": {"pdftotext": "/opt/x/bin/pdftotext", "extra_path": ["/opt/x/bin", "/usr/bin"]},
                "readers": {"convo": {"skip_projects": ["a", "b"], "projects": "~/.p"}},
                "pools": {"fam": {"sources": ["files"], "path_prefixes": ["~/Shared"]}},
                "exclude": {"dir_names": ["b_dir", "a_dir"]}, "gpu": {"lock_dir": "~/locks"}}
        eff = P.effective(P.load(self.write(body), env=self.env), self.env)
        self.assertEqual(eff["roots"], [str(self.home) + "/Docs"])
        self.assertEqual(eff["timezone"], "Etc/GMT-5")
        self.assertEqual(eff["tools.pdftotext"], "/opt/x/bin/pdftotext")
        self.assertEqual(eff["path"], "/usr/bin:/bin:/usr/sbin:/sbin:/opt/x/bin")
        self.assertEqual(eff["readers.convo.skip_projects"], ["a", "b"])
        self.assertEqual(eff["readers.convo.projects"], "~/.p")       # a reader expands its own settings
        self.assertEqual(eff["pools.fam.path_prefixes"], [str(self.home) + "/Shared"])
        self.assertEqual(eff["pools.fam.deny_path_prefixes"], [])
        self.assertEqual(eff["exclude.dir_names"], ["a_dir", "b_dir"])
        self.assertEqual(eff["gpu.lock_dir"], str(self.home) + "/locks")

    def test_legacy_fixture(self):
        text = FIXTURE.read_text(encoding="utf-8")
        self.assertIn("{ROOT}", text)
        self.assertIn("{PROJECTS}", text)
        self.assertNotIn("timezone", json.loads(text))          # the zone is the overlay's, never the fixture's
        self.assertIsNotNone(zone_of(TEST_OVERLAY))             # the invented overlay names one
        body = text.replace("{ROOT}", str(self.tmp / "root")).replace("{PROJECTS}", str(self.tmp / "projects"))
        prof = P.load(self.write(body), env=self.env)
        self.assertEqual(prof.warnings, ())
        eff = P.effective(prof, self.env)
        self.assertEqual(eff["roots"], [str(self.tmp / "root")])
        self.assertEqual((eff["tags.marker_file"], eff["tags.depth"]), ("CLAUDE.md", 2))
        self.assertEqual(eff["timezone"], P.system_zone(self.env))   # the fixture alone: the system's zone
        self.assertEqual(eff["readers.convo.projects"], str(self.tmp / "projects"))
        # The legacy test profile: the fixture with the zone the run's overlay gives it, kept.
        legacy = dict(json.loads(body), timezone=run_zone())
        prof = P.load(self.write(legacy, "legacy.json"), env=self.env)
        self.assertEqual(prof.warnings, ())
        eff = P.effective(prof, self.env)
        self.assertEqual(eff["timezone"], run_zone())
        # The invented overlay's zone (the one a run without the owner's values gets) is an Etc/GMT-N zone: a
        # fixed offset of +N hours (POSIX's inverted sign), no daylight saving, and the same isoformat as a
        # fixed-offset timezone, on 3.9 as on 3.14. The run's own zone may be any (a maintainer's file).
        import datetime
        import zoneinfo
        invented = zone_of(TEST_OVERLAY)
        self.assertTrue(invented.startswith("Etc/GMT"), invented)
        hours = -int(invented.split("GMT", 1)[1])
        fixed = datetime.timezone(datetime.timedelta(hours=hours))
        for month in (1, 7):
            when = datetime.datetime(2026, month, 1, 12, 0, tzinfo=zoneinfo.ZoneInfo(invented))
            self.assertEqual(when.utcoffset(), datetime.timedelta(hours=hours))
            self.assertEqual(when.isoformat(), when.replace(tzinfo=fixed).isoformat())


def run_main(*argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    old = dict(os.environ)
    try:
        if env is not None:
            os.environ.clear()
            os.environ.update(env)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = P.main(list(argv))
    finally:
        os.environ.clear()
        os.environ.update(old)
    return code, out.getvalue(), err.getvalue()


class TestMain(_Tmp):
    def test_defaults_and_schema(self):
        code, out, _ = run_main("defaults", env=self.env)
        self.assertEqual((code, json.loads(out)), (0, P.defaults()))
        code, out, _ = run_main("schema", env=self.env)
        self.assertEqual(code, 0)
        self.assertIn("tools.<name>", json.loads(out))

    def test_check(self):
        good = self.write({"contract": "profile", "contract_version": 1, "odd": 1}, "good.json")
        code, out, _ = run_main("check", good, env=self.env)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["warnings"], ["unknown key odd (ignored)"])
        bad = self.write({"contract": "profile", "tier": "huge"}, "bad.json")
        code, out, _ = run_main("check", bad, env=self.env)
        self.assertEqual((code, json.loads(out)["error"], json.loads(out)["key"]), (3, "bad_value", "tier"))
        code, out, _ = run_main("check", str(self.tmp / "none.json"), env=self.env)
        self.assertEqual((code, json.loads(out)["error"]), (3, "unreadable"))

    def test_get_and_show(self):
        p = self.write({"contract": "profile", "roots": ["~/r"], "readers": {"convo": {"x": 1}}})
        env = dict(self.env, HAYFIND_PROFILE=p)
        code, out, _ = run_main("get", "roots", env=env)
        self.assertEqual((code, json.loads(out)), (0, [str(self.home) + "/r"]))
        code, out, _ = run_main("get", "readers.convo", env=env)
        self.assertEqual((code, json.loads(out)), (0, {"x": 1}))
        code, out, _ = run_main("--profile", p, "get", "tier", env=self.env)
        self.assertEqual((code, json.loads(out)), (0, "small"))
        code, _, _ = run_main("get", "no_such_key", env=env)
        self.assertEqual(code, 2)
        code, out, _ = run_main("show", env=env)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["source"], p)

    def test_usage(self):
        self.assertEqual(run_main(env=self.env)[0], 2)
        self.assertEqual(run_main("frobnicate", env=self.env)[0], 2)
        self.assertEqual(run_main("check", env=self.env)[0], 2)
        self.assertEqual(run_main("show", env=dict(self.env, HAYFIND_PROFILE=str(self.tmp / "x.json")))[0], 3)

    def test_runs_as_a_script(self):
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        r = subprocess.run([sys.executable, "-I", "-B", str(PKG / "config.py"), "defaults"],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), P.defaults())


class TestNoImportSideEffects(unittest.TestCase):
    def test_import_does_no_io(self):
        code = ("import builtins, os, sys\n"
                "sys.path.insert(0, %r)\n"
                "import hayfind, argparse, copy, json, re, unicodedata\n"
                "def no(*a, **k):\n    raise SystemExit('I/O at import: %%r' %% (a,))\n"
                "builtins.open = no; os.listdir = no; os.scandir = no; os.stat = no\n"
                "import hayfind.config, hayfind.labels\n"
                "print('ok')\n" % str(_SRC))
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)


if __name__ == "__main__":
    unittest.main()
