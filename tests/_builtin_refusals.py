"""_builtin_refusals.py: discover(builtin_errors=...), the checks test_s_builtin_refusals runs on /usr/bin/python3
and test_v_builtin_refusals on the venv's Python.

By default a built-in reader that fails raises, as it always has. With builtin_errors="refuse" it goes to
Registry.refused like a plug-in's failure would, and the other built-ins, the entry points and the plug-in
folders still load. Fake built-in packages and plug-in folders are written to a temp folder, put on sys.path
for the test only, and removed afterwards.
"""
from __future__ import annotations

import importlib
import os
import shutil
import sys
import tempfile
import textwrap
from pathlib import Path

from hayfind import registry as R


def reader_src(name, **kw):
    extra = "".join(", %s=%r" % kv for kv in sorted(kw.items()))
    return ("from hayfind.registry import ReaderSpec\n"
            "def scan(ctx):\n    return iter(())\n"
            "READER = ReaderSpec(name=%r, scan=scan%s)\n" % (name, extra))


class BuiltinRefusalChecks(object):
    """Mixed into a unittest.TestCase by the two test files."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-bir-")))
        self._mods = set(sys.modules)
        self._path = list(sys.path)
        self._n = 0

    def tearDown(self):
        for m in set(sys.modules) - self._mods:          # only what these tests made: never the package's own
            if m.startswith(("hf_fake_builtins_", "hayfind_plugin_")):
                sys.modules.pop(m, None)
        sys.path[:] = self._path
        shutil.rmtree(str(self.tmp), ignore_errors=True)

    def write(self, rel, text):
        p = self.tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text), encoding="utf-8")
        return p

    def pkg(self, files):
        """A fake built-in readers package holding `files` (a new one each call); returns its importable name."""
        self._n += 1
        name = "hf_fake_builtins_%s_%d" % (os.path.basename(str(self.tmp)).replace("-", "_"), self._n)
        self.write("pkgroot/%s/__init__.py" % name, "")
        for fn, text in files.items():
            self.write("pkgroot/%s/%s" % (name, fn), text)
        sys.path.insert(0, str(self.tmp / "pkgroot"))
        importlib.invalidate_caches()
        return name

    def plugins(self):
        self.write("plug/zz_plugin.py", reader_src("plugged"))
        return [str(self.tmp / "plug")]

    def refuse(self, pkg, **kw):
        return R.discover(plugin_paths=kw.pop("plugin_paths", ()), builtin_package=pkg, entry_points=False,
                          builtin_errors="refuse", **kw)

    # ------------------------------------------------------------------ the default is unchanged

    def test_the_default_still_raises(self):
        self.assertEqual(R.BUILTIN_ERRORS, ("raise", "refuse"))
        cases = {
            "import_failed": {"good.py": reader_src("good"), "bad.py": "raise ImportError('nope')\n"},
            "bad_spec": {"good.py": reader_src("good"), "bad.py": reader_src("Bad")},
            "collision": {"a.py": reader_src("aa", aliases=("xx",)), "b.py": reader_src("bb", aliases=("xx",))},
        }
        for code, files in cases.items():
            with self.subTest(code=code):
                pkg = self.pkg(files)
                for kw in ({}, {"builtin_errors": "raise"}):
                    with self.assertRaises(R.RegistryError) as cm:
                        R.discover(builtin_package=pkg, entry_points=False, **kw)
                    self.assertEqual(cm.exception.code, code)
        with self.assertRaises(R.RegistryError) as cm:
            R.discover(builtin_package="hf_no_such_builtins_xyz", entry_points=False)
        self.assertEqual(cm.exception.code, "import_failed")

    def test_the_default_lets_an_exit_through_and_raises_a_cycle(self):
        pkg = self.pkg({"good.py": reader_src("good"), "exits.py": "import sys\nsys.exit(4)\n"})
        with self.assertRaises(SystemExit):
            R.discover(builtin_package=pkg, entry_points=False)
        pkg2 =self.pkg({"a.py": reader_src("aa", after=("bb",)), "b.py": reader_src("bb", after=("aa",))})
        with self.assertRaises(R.RegistryError) as cm:
            R.discover(builtin_package=pkg2, entry_points=False)
        self.assertEqual(cm.exception.code, "bad_spec")
        self.assertIn("aa, bb", str(cm.exception))

    def test_an_unknown_mode_is_refused(self):
        for bad in ("", "ignore", None, True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                R.discover(builtin_package=None, entry_points=False, builtin_errors=bad)

    # ------------------------------------------------------------------ refuse

    def test_a_module_that_fails_to_import_is_refused_and_the_rest_load(self):
        pkg = self.pkg({"alpha.py": reader_src("alpha"), "broken.py": "raise RuntimeError('a bug at import')\n",
                        "zeta.py": reader_src("zeta")})
        reg = self.refuse(pkg, plugin_paths=self.plugins())
        self.assertEqual(reg.names(), ["alpha", "plugged", "zeta"])
        self.assertEqual(len(reg.refused), 1)
        e = reg.refused[0]
        self.assertEqual((e.code, e.origin, e.reader), ("import_failed", "builtin:%s.broken" % pkg, None))
        self.assertIn("RuntimeError: a bug at import", str(e))
        self.assertNotIn(pkg + ".broken", sys.modules)

    def test_an_exit_at_import_is_refused(self):
        pkg = self.pkg({"good.py": reader_src("good"), "exits.py": "import sys\nsys.exit(4)\n"})
        reg = self.refuse(pkg)
        self.assertEqual(reg.names(), ["good"])
        self.assertEqual([e.code for e in reg.refused], ["import_failed"])
        self.assertIn("SystemExit", str(reg.refused[0]))

    def test_specs_that_cant_register_are_refused(self):
        pkg = self.pkg({"a_good.py": reader_src("good", aliases=("xx",)), "b_bad.py": reader_src("Bad"),
                        "c_twin.py": reader_src("twin", aliases=("xx",)),
                        "d_both.py": reader_src("both") + "READERS = [READER]\n",
                        "e_future.py": reader_src("future", api=99)})
        reg = self.refuse(pkg)
        self.assertEqual(reg.names(), ["good"])
        got = [(e.code, e.origin) for e in reg.refused]
        self.assertEqual(got, [("bad_spec", "builtin:%s.b_bad" % pkg), ("collision", "builtin:%s.c_twin" % pkg),
                               ("bad_spec", "builtin:%s.d_both" % pkg), ("unknown_api", "builtin:%s.e_future" % pkg)])
        twin = reg.refused[1]
        self.assertEqual((twin.reader, twin.other, twin.other_origin), ("twin", "good", "builtin:%s.a_good" % pkg))

    def test_a_package_that_wont_import_is_refused_and_plugins_still_load(self):
        reg = self.refuse("hf_no_such_builtins_xyz", plugin_paths=self.plugins())
        self.assertEqual(reg.names(), ["plugged"])
        self.assertEqual([(e.code, e.origin) for e in reg.refused],
                         [("import_failed", "builtin:hf_no_such_builtins_xyz")])

    def test_a_cycle_of_builtins_is_refused_whole(self):
        pkg = self.pkg({"a.py": reader_src("aa", after=("bb",)), "b.py": reader_src("bb", after=("aa",)),
                        "c.py": reader_src("cc", after=("aa",))})
        reg = self.refuse(pkg)
        self.assertEqual(reg.names(), ["cc"])                       # its `after` names a reader that's gone
        self.assertEqual(sorted((e.code, e.reader) for e in reg.refused), [("bad_spec", "aa"), ("bad_spec", "bb")])
        for e in reg.refused:
            self.assertIn("cycle among: aa, bb", str(e))

    def test_strict_still_raises_a_refused_builtin(self):
        pkg = self.pkg({"good.py": reader_src("good"), "bad.py": "raise ImportError('nope')\n"})
        with self.assertRaises(R.RegistryError) as cm:
            self.refuse(pkg, strict=True)
        self.assertEqual((cm.exception.code, cm.exception.origin), ("import_failed", "builtin:%s.bad" % pkg))

    def test_a_clean_package_gives_the_same_registry_either_way(self):
        pkg = self.pkg({"alpha.py": reader_src("alpha", aliases=("a1",), order=5), "beta.py": reader_src("beta")})
        a = R.discover(builtin_package=pkg, entry_points=False)
        b = self.refuse(pkg)
        self.assertEqual((a.names(), a.alias_map(), [a.origin(n) for n in a.names()], a.refused),
                         (b.names(), b.alias_map(), [b.origin(n) for n in b.names()], b.refused))

    def test_the_real_readers_load_the_same_either_way(self):
        a = R.discover(entry_points=False)
        b = R.discover(entry_points=False, builtin_errors="refuse")
        self.assertEqual((a.names(), [R.spec_hash(s) for s in a.specs()], b.refused),
                         (b.names(), [R.spec_hash(s) for s in b.specs()], []))
