"""test_s_registry.py - the reader registry: ReaderSpec, validate, discovery, collisions, run order.

    scripts/run-tests.sh test_s_registry

Standard library only; no index, no state folder, no network. Plug-in folders and a fake built-in
package are written to a temp folder and removed afterwards.
"""
from __future__ import annotations

import collections
import dataclasses
import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import types
import unittest
from pathlib import Path
from unittest import mock

from _harness import SRC as _SRC       # noqa: E402  (puts the package on sys.path; work tree or deploy)
from hayfind import registry as R      # noqa: E402

def _scan(ctx):
    return iter(())


def spec(name="alpha", **kw):
    return R.ReaderSpec(name=name, scan=_scan, **kw)


class TestReaderSpec(unittest.TestCase):
    EXPECTED = [
        ("name", dataclasses.MISSING), ("scan", dataclasses.MISSING), ("api", 1), ("aliases", ()), ("label", ""),
        ("header_prefix", ""), ("extra_keys", ()), ("result_field", None), ("result_from_extra", ()),
        ("grouped", False), ("order", 50), ("after", ()), ("probe", None), ("permissions", ()),
        ("others_words", False), ("named_places", ()),
        ("result", None), ("on_gone", "delete"), ("meta_prefix", ""), ("claims", None), ("stat_keys", ()),
        ("listed_after", ""), ("plural", ""), ("id_prefix", ""), ("describe", None), ("withheld_title", "id"),
        ("card_exempt_keys", ()),
    ]

    def test_fields_in_order_with_defaults(self):
        got = [(f.name, f.default) for f in dataclasses.fields(R.ReaderSpec)]
        self.assertEqual(got, self.EXPECTED)

    def test_contract_fields_are_the_first_sixteen(self):
        names = [f.name for f in dataclasses.fields(R.ReaderSpec)]
        self.assertEqual(len(R.CONTRACT_FIELDS), 16)
        self.assertEqual(tuple(names[:16]), R.CONTRACT_FIELDS)
        self.assertEqual(tuple(names[16:]), R.AMENDMENT_FIELDS)

    def test_annotations_use_optional(self):
        ann = {f.name: f.type for f in dataclasses.fields(R.ReaderSpec)}
        for k in ("result_field", "probe", "result", "claims"):
            self.assertIn("Optional[", ann[k], k)
            self.assertNotIn("|", ann[k], k)

    def test_frozen(self):
        s = spec()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            s.name = "beta"

    def test_constants(self):
        self.assertEqual(R.API_VERSIONS, (1,))
        self.assertEqual(R.GROUP, "hayfind.readers")
        self.assertEqual(R.NAME_RE.pattern, r"[a-z][a-z0-9_]{1,23}\Z")
        self.assertEqual(set(R.ERROR_CODES), {"collision", "bad_spec", "unknown_api", "import_failed"})
        for k in ("rank", "doc_id", "source", "title", "date", "path", "locations", "snippet", "chunk_seq",
                  "chunk_date", "score_vec", "score_rr", "state", "flags", "link", "mac_link"):
            self.assertIn(k, R.RESERVED_RESULT_KEYS)

    def test_error_code_checked(self):
        with self.assertRaises(ValueError):
            R.RegistryError("nonsense", "x")


class TestValidate(unittest.TestCase):
    def test_good_spec(self):
        s = spec("files", aliases=("file",), extra_keys=("folder", "ext"), result_field="doc_file",
                 result_from_extra=("folder",), permissions=("full_disk_access",), named_places=("~/Notes",),
                 probe=lambda source, fresh=False, stats=None: "ok", stat_keys=("pdf_no_text",))
        self.assertEqual(R.validate(s), [])

    def test_names(self):
        for bad in ("A", "a", "1abc", "has-dash", "x" * 25, "", "Ab"):
            self.assertTrue(R.validate(spec(bad)), bad)
        for good in ("ab", "convo", "a_1", "x" * 24):
            self.assertEqual(R.validate(spec(good)), [], good)

    def test_aliases(self):
        self.assertTrue(R.validate(spec(aliases=("Bad",))))
        self.assertTrue(R.validate(spec(aliases=("alpha",))))           # repeats the name
        self.assertTrue(R.validate(spec(aliases=("ab", "ab"))))
        self.assertTrue(R.validate(spec(aliases=["ab"])))                # a list, not a tuple

    def test_tuple_types(self):
        for f in ("aliases", "extra_keys", "result_from_extra", "after", "permissions", "named_places", "stat_keys"):
            self.assertTrue(R.validate(spec(**{f: ["x_y"]})), f)
            self.assertTrue(R.validate(spec(**{f: (1,)})), f)

    def test_api(self):
        self.assertTrue(R.validate(spec(api=2)))
        self.assertTrue(R.validate(spec(api=True)))
        self.assertTrue(R.validate(spec(api="1")))

    def test_result_from_extra_subset(self):
        self.assertTrue(R.validate(spec(extra_keys=("a",), result_field="obj", result_from_extra=("b",))))
        self.assertEqual(R.validate(spec(extra_keys=("a",), result_field="obj", result_from_extra=("a",))), [])
        self.assertTrue(R.validate(spec(extra_keys=("a",), result_from_extra=("a",))))   # no result_field

    def test_reserved_result_field(self):
        for k in R.RESERVED_RESULT_KEYS:
            self.assertTrue(R.validate(spec(result_field=k)), k)

    def test_callables(self):
        self.assertTrue(R.validate(R.ReaderSpec(name="alpha", scan=None)))
        self.assertTrue(R.validate(spec(probe="no")))
        self.assertTrue(R.validate(spec(claims=3)))
        self.assertTrue(R.validate(spec(result=3, result_field="obj")))
        self.assertTrue(R.validate(spec(result=lambda *a: {})))           # result needs a result_field

    def test_probe_signature(self):
        self.assertTrue(R.validate(spec(probe=lambda: "ok")))
        self.assertTrue(R.validate(spec(probe=lambda source: "ok")))
        self.assertEqual(R.validate(spec(probe=lambda source, fresh=False, stats=None: "ok")), [])
        self.assertEqual(R.validate(spec(probe=lambda *a, **k: "ok")), [])

    def test_scalars(self):
        self.assertTrue(R.validate(spec(order="5")))
        self.assertTrue(R.validate(spec(order=True)))
        self.assertTrue(R.validate(spec(grouped=1)))
        self.assertTrue(R.validate(spec(others_words="yes")))
        self.assertTrue(R.validate(spec(label=None)))
        self.assertTrue(R.validate(spec(on_gone="keep")))
        self.assertEqual(R.validate(spec(on_gone="missing")), [])
        self.assertTrue(R.validate(spec(after=("alpha",))))

    def test_not_a_spec(self):
        self.assertTrue(R.validate({"name": "alpha"}))


class TestListingDisplayAndRedactionFields(unittest.TestCase):
    """The six optional trailing fields for how a source is listed, shown and redacted (docs/contracts.md 2.1)."""
    SIX = ("listed_after", "plural", "id_prefix", "describe", "withheld_title", "card_exempt_keys")

    def problems(self, **kw):
        return R.validate(spec(**kw))

    def assertRefused(self, field, **kw):
        got = self.problems(**kw)
        self.assertTrue(got, kw)
        self.assertTrue(any(field in p for p in got), (kw, got))

    def test_they_close_the_amendment_fields(self):
        self.assertEqual(R.AMENDMENT_FIELDS[-6:], self.SIX)
        self.assertEqual([f.name for f in dataclasses.fields(R.ReaderSpec)][-6:], list(self.SIX))
        self.assertIn("describe", R.CALLABLE_FIELDS)

    def test_annotations(self):
        ann = {f.name: f.type for f in dataclasses.fields(R.ReaderSpec)}
        self.assertEqual({k: ann[k] for k in self.SIX},
                         {"listed_after": "str", "plural": "str", "id_prefix": "str",
                          "describe": "Optional[Callable]", "withheld_title": "str", "card_exempt_keys": "tuple"})

    def test_a_reader_that_sets_all_six(self):
        self.assertEqual(self.problems(listed_after="files", plural="Alphas", id_prefix="al",
                                       describe=lambda r: "x", withheld_title="path",
                                       card_exempt_keys=("order_id", "line_no")), [])

    def test_listed_after(self):
        for good in ("", "files", "x" * 24):
            self.assertEqual(self.problems(listed_after=good), [], good)
        for bad in ("Files", "has-dash", "f", "x" * 25, "1abc"):
            self.assertRefused("listed_after", listed_after=bad)
        for bad in (None, 3, ("files",)):
            self.assertRefused("listed_after", listed_after=bad)
        self.assertTrue(self.problems(listed_after="alpha"))                     # its own name
        self.assertTrue(self.problems(aliases=("al",), listed_after="al"))       # its own alias

    def test_plural(self):
        for good in ("", "Alphas", "Notes u"):
            self.assertEqual(self.problems(plural=good), [], good)
        for bad in (None, 2, ["Alphas"]):
            self.assertRefused("plural", plural=bad)

    def test_id_prefix(self):
        for good in ("", "a", "row", "a_1", "x" * 24):
            self.assertEqual(self.problems(id_prefix=good), [], good)
        for bad in ("A", "1a", "a:b", "has-dash", "x" * 25, "row:", None, 7):
            self.assertRefused("id_prefix", id_prefix=bad)

    def test_describe(self):
        self.assertEqual(self.problems(describe=None), [])
        self.assertEqual(self.problems(describe=lambda r: ""), [])
        for bad in ("no", 3):
            self.assertRefused("describe", describe=bad)

    def test_withheld_title(self):
        for good in ("id", "path"):
            self.assertEqual(self.problems(withheld_title=good), [], good)
        for bad in ("", "name", "PATH", None, ["id"]):
            self.assertRefused("withheld_title", withheld_title=bad)

    def test_card_exempt_keys(self):
        self.assertEqual(self.problems(card_exempt_keys=("order_id", "sku")), [])
        for bad in (["sku"], ("",), (1,), ("sku", "sku"), ("a:b",), ("sku:",), ("a\nb",), ("a\rb",),
                    ("a" + chr(0x2028) + "b",), ("sku\n",)):
            self.assertRefused("card_exempt_keys", card_exempt_keys=bad)

    def test_spec_hash_reads_them_and_leaves_describe_out(self):
        h = R.spec_hash(spec())
        for kw in ({"listed_after": "files"}, {"plural": "Alphas"}, {"id_prefix": "al"},
                   {"withheld_title": "path"}, {"card_exempt_keys": ("sku",)}):
            self.assertNotEqual(h, R.spec_hash(spec(**kw)), kw)
        self.assertEqual(h, R.spec_hash(spec(describe=lambda r: "x")))


class TestSpecsAndHash(unittest.TestCase):
    def test_specs_from_module(self):
        a, b = spec("ab"), spec("cd")
        self.assertEqual(R.specs_from_module(types.SimpleNamespace(READER=a)), [a])
        self.assertEqual(R.specs_from_module(types.SimpleNamespace(READERS=[a, b])), [a, b])
        self.assertEqual(R.specs_from_module(types.SimpleNamespace(READERS=(a,))), [a])
        self.assertEqual(R.specs_from_module(types.SimpleNamespace()), [])
        with self.assertRaises(R.RegistryError) as cm:
            R.specs_from_module(types.SimpleNamespace(READER=a, READERS=[b]))
        self.assertEqual(cm.exception.code, "bad_spec")
        with self.assertRaises(R.RegistryError):
            R.specs_from_module(types.SimpleNamespace(READERS=a))

    def test_spec_hash(self):
        h = R.spec_hash(spec())
        self.assertRegex(h, r"\A[0-9a-f]{64}\Z")
        self.assertEqual(h, R.spec_hash(R.ReaderSpec(name="alpha", scan=lambda c: None,
                                                     probe=lambda s, fresh=False, stats=None: "ok")))
        self.assertNotEqual(h, R.spec_hash(spec(label="x")))
        self.assertNotEqual(h, R.spec_hash(spec(on_gone="missing")))

    def test_spec_hash_reads_text_in_nfc(self):
        import unicodedata
        nfc, nfd = (unicodedata.normalize(f, "Notizen \u00fc") for f in ("NFC", "NFD"))
        self.assertNotEqual(nfc, nfd)
        self.assertEqual(R.spec_hash(spec(label=nfd, named_places=(nfd,))),
                         R.spec_hash(spec(label=nfc, named_places=(nfc,))))
        self.assertNotEqual(R.spec_hash(spec(label=nfc)), R.spec_hash(spec(label="Notizen u")))

    def test_spec_hash_is_sorted_compact_json(self):
        import hashlib
        import json
        s = spec(aliases=("ab",))
        d = {f.name: (list(getattr(s, f.name)) if isinstance(getattr(s, f.name), tuple) else getattr(s, f.name))
             for f in dataclasses.fields(s) if f.name not in ("scan", "probe", "result", "claims", "describe")}
        raw = json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.assertEqual(R.spec_hash(s), hashlib.sha256(raw).hexdigest())


class _TempMixin:
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hf-reg-"))
        self._mods = set(sys.modules)
        self._path = list(sys.path)

    def tearDown(self):
        for m in set(sys.modules) - self._mods:
            sys.modules.pop(m, None)
        sys.path[:] = self._path
        shutil.rmtree(str(self.tmp), ignore_errors=True)

    def write(self, rel, text):
        p = self.tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text), encoding="utf-8")
        return p

    def reader_src(self, name, **kw):
        extra = "".join(", %s=%r" % kv for kv in sorted(kw.items()))
        return ("from hayfind.registry import ReaderSpec\n"
                "def scan(ctx):\n    return iter(())\n"
                "READER = ReaderSpec(name=%r, scan=scan%s)\n" % (name, extra))

    def builtin_pkg(self, files):
        """A fake built-in readers package; returns its importable name."""
        pkg = "hf_fake_builtin_%s" % os.path.basename(str(self.tmp)).replace("-", "_")
        self.write("pkgroot/%s/__init__.py" % pkg, "")
        for fn, text in files.items():
            self.write("pkgroot/%s/%s" % (pkg, fn), text)
        sys.path.insert(0, str(self.tmp / "pkgroot"))
        importlib.invalidate_caches()
        return pkg


class TestLoadPluginModules(_TempMixin, unittest.TestCase):
    def test_loads_sorted_skipping_private_and_tests(self):
        d = self.tmp / "plugins"
        self.write("plugins/b_reader.py", "X = 'b'\n")
        self.write("plugins/a_reader.py", "X = 'a'\n")
        self.write("plugins/_helper.py", "X = 'h'\n")
        self.write("plugins/test_thing.py", "X = 't'\n")
        self.write("plugins/notes.txt", "x\n")
        got = R.load_plugin_modules([str(d)])
        self.assertEqual([m.X for m, _ in got], ["a", "b"])
        real = os.path.realpath(str(d))
        sha8 = R._sha8(real)
        self.assertEqual([m.__name__ for m, _ in got],
                         ["hayfind_plugin_%s_a_reader" % sha8, "hayfind_plugin_%s_b_reader" % sha8])
        self.assertEqual(got[0][1], "plugin:%s" % os.path.join(real, "a_reader.py"))

    def test_folders_in_given_order(self):
        self.write("one/z.py", "X = 1\n")
        self.write("two/a.py", "X = 2\n")
        got = R.load_plugin_modules([str(self.tmp / "one"), str(self.tmp / "two")])
        self.assertEqual([m.X for m, _ in got], [1, 2])

    def test_import_failure(self):
        self.write("bad/a.py", "raise RuntimeError('boom')\n")
        self.write("bad/b.py", "X = 2\n")
        with self.assertRaises(R.RegistryError) as cm:
            R.load_plugin_modules([str(self.tmp / "bad")])
        self.assertEqual(cm.exception.code, "import_failed")
        errs = []
        got = R.load_plugin_modules([str(self.tmp / "bad")], on_error=errs.append)
        self.assertEqual([m.X for m, _ in got], [2])
        self.assertEqual([e.code for e in errs], ["import_failed"])
        self.assertIn("boom", str(errs[0]))
        self.assertFalse(any(n.endswith("_a") and n.startswith("hayfind_plugin_") for n in sys.modules))

    def test_missing_folder(self):
        with self.assertRaises(R.RegistryError) as cm:
            R.load_plugin_modules([str(self.tmp / "nope")])
        self.assertEqual(cm.exception.code, "import_failed")

    def test_a_plugin_that_exits_at_import_is_refused(self):
        self.write("ex/a.py", "import sys\nsys.exit(3)\n")
        self.write("ex/b.py", "X = 2\n")
        with self.assertRaises(R.RegistryError) as cm:
            R.load_plugin_modules([str(self.tmp / "ex")])
        self.assertEqual(cm.exception.code, "import_failed")
        self.assertIn("SystemExit", str(cm.exception))
        errs = []
        got = R.load_plugin_modules([str(self.tmp / "ex")], on_error=errs.append)
        self.assertEqual([m.X for m, _ in got], [2])
        self.assertEqual([e.code for e in errs], ["import_failed"])

    def test_a_folder_listed_twice_loads_once(self):
        self.write("twice/a.py", "X = 1\n")
        os.symlink(str(self.tmp / "twice"), str(self.tmp / "link"))
        got = R.load_plugin_modules([str(self.tmp / "twice"), str(self.tmp / "twice") + "/",
                                     str(self.tmp / "link")])
        self.assertEqual([m.X for m, _ in got], [1])


class _EP:
    def __init__(self, name, obj, group=R.GROUP):
        self.name, self._obj, self.group = name, obj, group

    def load(self):
        if isinstance(self._obj, Exception):
            raise self._obj
        return self._obj


class _Dist:
    def __init__(self, name, eps):
        self.metadata = {"Name": name}
        self.entry_points = list(eps)


class TestDiscover(_TempMixin, unittest.TestCase):
    def test_builtins_sorted_and_origin(self):
        pkg = self.builtin_pkg({"zeta.py": self.reader_src("zeta"), "alpha.py": self.reader_src("alpha"),
                                "_private.py": self.reader_src("hidden"), "plain.py": "X = 1\n"})
        reg = R.discover(builtin_package=pkg, entry_points=False)
        self.assertEqual(reg.names(), ["alpha", "zeta"])
        self.assertEqual(reg.origin("alpha"), "builtin:%s.alpha" % pkg)
        self.assertEqual(reg.refused, [])

    def test_a_package_can_name_its_reader_modules(self):
        """Only those are loaded: the rest are helpers, and every search builds the registry."""
        pkg = self.builtin_pkg({"zeta.py": self.reader_src("zeta"), "alpha.py": self.reader_src("alpha"),
                                "helper.py": "raise RuntimeError('loaded')\n"})
        named = importlib.import_module(pkg)
        named.READER_MODULES = ("zeta", "alpha")
        reg = R.discover(builtin_package=pkg, entry_points=False)
        self.assertEqual(reg.names(), ["alpha", "zeta"])
        named.READER_MODULES = ("alpha",)
        self.assertEqual(R.discover(builtin_package=pkg, entry_points=False).names(), ["alpha"])
        del named.READER_MODULES
        with self.assertRaises(R.RegistryError):
            R.discover(builtin_package=pkg, entry_points=False)

    def test_hayfinds_own_list_is_complete(self):
        import pkgutil
        import hayfind.readers as P
        holds = [m.name for m in pkgutil.iter_modules(P.__path__)
                 if R.specs_from_module(importlib.import_module("hayfind.readers." + m.name))]
        self.assertEqual(sorted(P.READER_MODULES), sorted(holds))

    def test_a_search_loads_no_reader_of_one_kind(self):
        """Building the registry leaves the readers of single kinds of file alone."""
        code = ("import sys; sys.path.insert(0, %r)\nfrom hayfind import registry as R\n"
                "R.discover(entry_points=False)\nprint(sorted(m for m in sys.modules if m.startswith('hayfind.readers.')))"
                % str(_SRC))
        out = subprocess.run([sys.executable, "-I", "-B", "-c", code], stdout=subprocess.PIPE, universal_newlines=True,
                             check=True).stdout
        for short in ("iwork", "legacy", "sheets", "slides", "mail", "saved", "watch", "start"):
            self.assertNotIn("'hayfind.readers.%s'" % short, out)

    def test_builtin_failure_raises(self):
        pkg = self.builtin_pkg({"bad.py": "raise ImportError('nope')\n"})
        with self.assertRaises(R.RegistryError) as cm:
            R.discover(builtin_package=pkg, entry_points=False)
        self.assertEqual(cm.exception.code, "import_failed")

    def test_builtin_bad_spec_raises(self):
        pkg = self.builtin_pkg({"bad.py": self.reader_src("Bad")})
        with self.assertRaises(R.RegistryError) as cm:
            R.discover(builtin_package=pkg, entry_points=False)
        self.assertEqual(cm.exception.code, "bad_spec")

    def test_missing_builtin_package_raises(self):
        with self.assertRaises(R.RegistryError) as cm:
            R.discover(builtin_package="hf_no_such_package_xyz", entry_points=False)
        self.assertEqual(cm.exception.code, "import_failed")

    def test_plugin_paths_after_builtins_and_collision_names_both(self):
        pkg = self.builtin_pkg({"files.py": self.reader_src("files", aliases=("file",))})
        self.write("plug/mine.py", self.reader_src("mine", aliases=("file",)))
        reg = R.discover(plugin_paths=[str(self.tmp / "plug")], builtin_package=pkg, entry_points=False)
        self.assertEqual(reg.names(), ["files"])
        self.assertEqual(len(reg.refused), 1)
        e = reg.refused[0]
        self.assertEqual(e.code, "collision")
        self.assertEqual((e.reader, e.other), ("mine", "files"))
        self.assertTrue(e.origin.startswith("plugin:") and e.origin.endswith("mine.py"))
        self.assertEqual(e.other_origin, "builtin:%s.files" % pkg)
        for part in ("mine", "files", e.origin, e.other_origin):
            self.assertIn(part, str(e))

    def test_strict_raises_on_refusal(self):
        pkg = self.builtin_pkg({"files.py": self.reader_src("files")})
        self.write("plug/dup.py", self.reader_src("files"))
        with self.assertRaises(R.RegistryError) as cm:
            R.discover(plugin_paths=[str(self.tmp / "plug")], builtin_package=pkg, entry_points=False, strict=True)
        self.assertEqual(cm.exception.code, "collision")

    def test_plugin_import_failure_is_refused(self):
        pkg = self.builtin_pkg({})
        self.write("plug/a.py", "raise RuntimeError('broken plug-in')\n")
        self.write("plug/b.py", self.reader_src("textdir"))
        reg = R.discover(plugin_paths=[str(self.tmp / "plug")], builtin_package=pkg, entry_points=False)
        self.assertEqual(reg.names(), ["textdir"])
        self.assertEqual([e.code for e in reg.refused], ["import_failed"])

    def test_unknown_api(self):
        pkg = self.builtin_pkg({})
        self.write("plug/new.py", self.reader_src("future", api=2))
        reg = R.discover(plugin_paths=[str(self.tmp / "plug")], builtin_package=pkg, entry_points=False)
        self.assertEqual([e.code for e in reg.refused], ["unknown_api"])
        self.assertNotIn("future", reg)

    def test_entry_points_sorted_by_dist_then_name(self):
        pkg = self.builtin_pkg({})
        dists = [_Dist("b-dist", [_EP("zz", spec("zzz")), _EP("aa", spec("aaa"))]),
                 _Dist("a-dist", [_EP("mm", types.SimpleNamespace(READERS=[spec("mmm")]))])]
        with mock.patch("importlib.metadata.distributions", return_value=dists):
            reg = R.discover(builtin_package=pkg)
        self.assertEqual(reg.origin("mmm"), "entry_point:a-dist:mm")
        self.assertEqual(list(reg._specs), ["mmm", "aaa", "zzz"])          # load order

    def test_entry_points_of_the_group_only_and_load_failures_refused(self):
        pkg = self.builtin_pkg({})
        dists = [_Dist("one-dist", [_EP("one", spec("one_r")), _EP("bad", RuntimeError("x"))]),
                 _Dist("other", [_EP("x", 1, group="other.group")])]
        with mock.patch("importlib.metadata.distributions", return_value=dists):
            reg = R.discover(builtin_package=pkg)
        self.assertEqual(reg.names(), ["one_r"])
        self.assertEqual([e.code for e in reg.refused], ["import_failed"])

    def test_entry_points_off(self):
        pkg = self.builtin_pkg({})
        with mock.patch("importlib.metadata.entry_points", side_effect=AssertionError("called")), \
                mock.patch("importlib.metadata.distributions", side_effect=AssertionError("called")):
            reg = R.discover(builtin_package=pkg, entry_points=False)
        self.assertEqual(len(reg), 0)

    def test_a_plugin_folder_listed_twice_is_no_collision(self):
        self.write("pl/textdir2.py", self.reader_src("textdir2"))
        folder = str(self.tmp / "pl")
        reg = R.discover(plugin_paths=[folder, folder + "/"], entry_points=False, builtin_package=None)
        self.assertEqual((reg.names(), reg.refused), (["textdir2"], []))

    def test_a_plugin_that_exits_is_refused_not_fatal(self):
        self.write("pl/aa_exit.py", "import sys\nsys.exit(3)\n")
        self.write("pl/bb_ok.py", self.reader_src("bb_ok"))
        reg = R.discover(plugin_paths=[str(self.tmp / "pl")], entry_points=False, builtin_package=None)
        self.assertEqual(reg.names(), ["bb_ok"])
        self.assertEqual([e.code for e in reg.refused], ["import_failed"])

    def test_an_entry_point_that_exits_is_refused_not_fatal(self):
        class _ExitingEP(_EP):
            def load(self):
                raise SystemExit(4)
        ep = _ExitingEP("ep_exit", None)
        with mock.patch.object(R, "_entry_points", lambda group=R.GROUP: [("dist", "ep_exit", ep)]):
            reg = R.discover(entry_points=True, builtin_package=None)
        self.assertEqual(len(reg), 0)
        self.assertEqual([e.code for e in reg.refused], ["import_failed"])
        self.assertIn("SystemExit", str(reg.refused[0]))

    def test_result_field_collision(self):
        pkg = self.builtin_pkg({"a.py": self.reader_src("aa", result_field="obj"),
                                "b.py": self.reader_src("bb", result_field="obj")})
        with self.assertRaises(R.RegistryError) as cm:
            R.discover(builtin_package=pkg, entry_points=False)
        self.assertEqual(cm.exception.code, "collision")


class TestRegistry(unittest.TestCase):
    def build(self, *specs):
        reg = R.Registry()
        for s in specs:
            reg.add(s, "test:%s" % s.name)
        return reg

    def test_names_topological_then_order_then_name(self):
        reg = self.build(spec("pages", order=90, after=("convo",)), spec("convo", order=10),
                         spec("files", order=20), spec("notes", order=30), spec("reminders", order=30),
                         spec("rows", order=20, after=("files",)))
        self.assertEqual(reg.names(), ["convo", "files", "rows", "notes", "reminders", "pages"])

    def test_after_beats_order(self):
        reg = self.build(spec("early", order=1, after=("late",)), spec("late", order=99))
        self.assertEqual(reg.names(), ["late", "early"])

    def test_after_takes_an_alias(self):
        reg = self.build(spec("convo", order=50, aliases=("chats", "conversation")), spec("files", order=40),
                         spec("pagez", order=1, after=("chats",)))
        self.assertEqual(reg.names(), ["files", "convo", "pagez"])

    def test_after_an_own_alias_is_refused(self):
        self.assertIn("a reader can't run after itself", R.validate(spec("pagez", aliases=("pz",), after=("pz",))))
        with self.assertRaises(R.RegistryError) as cm:
            self.build(spec("pagez", aliases=("pz",), after=("pz",)))
        self.assertEqual(cm.exception.code, "bad_spec")

    def test_after_an_absent_reader_is_ignored(self):
        reg = self.build(spec("pages", after=("convo",)))
        self.assertEqual(reg.names(), ["pages"])

    def test_cycle_raises(self):
        reg = self.build(spec("aa", after=("bb",)), spec("bb", after=("aa",)), spec("cc"))
        with self.assertRaises(R.RegistryError) as cm:
            reg.names()
        self.assertEqual(cm.exception.code, "bad_spec")
        self.assertIn("cycle", str(cm.exception))

    def test_get_resolve_alias_map_origin(self):
        reg = self.build(spec("convo", aliases=("chats", "conversation")), spec("files", aliases=("file",)))
        self.assertEqual(reg.get("convo").name, "convo")
        with self.assertRaises(KeyError):
            reg.get("chats")
        self.assertEqual(reg.resolve("Chats"), "convo")
        self.assertEqual(reg.resolve(" file "), "files")
        with self.assertRaises(KeyError):
            reg.resolve("fil")
        self.assertEqual(reg.alias_map(), {"chats": "convo", "conversation": "convo", "convo": "convo",
                                           "file": "files", "files": "files"})
        self.assertEqual(list(reg.alias_map()), sorted(reg.alias_map()))
        self.assertEqual(reg.origin("files"), "test:files")
        with self.assertRaises(KeyError):
            reg.origin("nope")

    def test_code_order_keeps_uninstalled_sources(self):
        reg = self.build(spec("files", order=20), spec("convo", order=10))
        self.assertEqual(reg.code_order(), ["convo", "files"])
        self.assertEqual(reg.code_order(known=["purchase", "files", "attic", "purchase"]),
                         ["convo", "files", "attic", "purchase"])

    def test_add_refuses_alias_against_name(self):
        reg = self.build(spec("files"))
        with self.assertRaises(R.RegistryError) as cm:
            reg.add(spec("other", aliases=("files",)), "test:other")
        self.assertEqual(cm.exception.code, "collision")
        self.assertNotIn("other", reg)

    def test_contains_len_iter_specs(self):
        reg = self.build(spec("bb", order=2), spec("aa", order=1))
        self.assertIn("aa", reg)
        self.assertEqual(len(reg), 2)
        self.assertEqual(list(reg), ["aa", "bb"])
        self.assertEqual([s.name for s in reg.specs()], ["aa", "bb"])


class TestNoImportSideEffects(unittest.TestCase):
    def test_import_does_no_io(self):
        import subprocess
        code = ("import builtins, os, sys\n"
                "sys.path.insert(0, %r)\n"
                "def no(*a, **k):\n    raise SystemExit('I/O at import: %%r' %% (a,))\n"
                "real = builtins.open\n"
                "import importlib\n"
                "importlib.import_module('hayfind')\n"
                "import hashlib, inspect, json, pkgutil, re, unicodedata, dataclasses, typing, importlib.util\n"
                "builtins.open = no; os.listdir = no; os.scandir = no\n"
                "import hayfind.registry\n"
                "print('ok')\n" % str(_SRC))
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
