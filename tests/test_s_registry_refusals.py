"""test_s_registry_refusals.py: discovery refuses what would break the whole registry later.

    scripts/run-tests.sh test_s_registry_refusals

- An `after` cycle among plug-ins is refused at discover(), each reader in it as bad_spec naming the cycle, so the
  rest of the registry still has a run order; with strict set it raises, and a cycle among built-ins always
  raises (a built-in that can't register is a bug).
- plugin_paths given as one string (or bytes, or a path object) is refused with TypeError, never read letter by
  letter as a list of one-character folders.
- discover(entry_points=False) over the real hayfind.readers package: the baseline the reader wiring starts from
  (five built-in readers, no refusal, and only the modules that hold them or that they need), run in a child process
  with the sweep list on its path, as a deploy has it. Every other module of the package imports there as well.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

from _harness import PKG, SRC, SWEEP_DIR, ROOT  # noqa: E402

from hayfind import registry as R              # noqa: E402
from hayfind.readers import READER_MODULES     # noqa: E402

READER = textwrap.dedent('''
    from hayfind.registry import ReaderSpec

    def _scan(ctx):
        return iter(())

    READER = ReaderSpec(name=%r, scan=_scan, after=%r, aliases=%r)
''')


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-rr-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.mods = []
        self.addCleanup(self._drop_modules)

    def _drop_modules(self):
        for m in [k for k in sys.modules if k.startswith(("hayfind_plugin_", "hf_rr_builtin"))]:
            del sys.modules[m]
        while self.tmp in sys.path:
            sys.path.remove(self.tmp)

    def plugin(self, folder, name, after=(), aliases=()):
        d = os.path.join(self.tmp, folder)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name + ".py"), "w") as f:
            f.write(READER % (name, tuple(after), tuple(aliases)))
        return d

    def builtin_pkg(self, readers):
        pkg = "hf_rr_builtin_%d" % len(os.listdir(self.tmp))
        d = os.path.join(self.tmp, pkg)
        os.makedirs(d)
        open(os.path.join(d, "__init__.py"), "w").close()
        for name, after in readers:
            with open(os.path.join(d, name + ".py"), "w") as f:
                f.write(READER % (name, tuple(after), ()))
        if self.tmp not in sys.path:
            sys.path.insert(0, self.tmp)
        return pkg


class TestAfterCycles(_Tmp):
    def test_a_cycle_among_plugins_is_refused_at_discovery(self):
        a = self.plugin("one", "cyca", after=("cycb",))
        b = self.plugin("two", "cycb", after=("cyca",))
        c = self.plugin("two", "plain")
        reg = R.discover(plugin_paths=[a, b], entry_points=False, builtin_package=None)
        self.assertEqual(reg.names(), ["plain"])                      # the rest still has a run order
        self.assertEqual(sorted(e.reader for e in reg.refused), ["cyca", "cycb"])
        for e in reg.refused:
            self.assertEqual(e.code, "bad_spec")
            self.assertIn("cycle", e.message)
            self.assertIn("cyca", e.message)
            self.assertIn("cycb", e.message)
        self.assertEqual(len(reg), 1)
        self.assertNotIn("cyca", reg)
        self.assertEqual(reg.code_order(), ["plain"])
        del c

    def test_a_cycle_through_aliases_and_three_readers(self):
        d = self.plugin("p", "ra", after=("cee",))
        self.plugin("p", "rb", after=("ra",))
        self.plugin("p", "rc", after=("rb",), aliases=("cee",))
        self.plugin("p", "rd", after=("ra",))                          # after a cycle, not in it
        reg = R.discover(plugin_paths=[d], entry_points=False, builtin_package=None)
        self.assertEqual(sorted(e.reader for e in reg.refused), ["ra", "rb", "rc"])
        self.assertEqual(reg.names(), ["rd"])

    def test_strict_raises(self):
        d = self.plugin("p", "cyca", after=("cycb",))
        self.plugin("p", "cycb", after=("cyca",))
        with self.assertRaises(R.RegistryError) as cm:
            R.discover(plugin_paths=[d], entry_points=False, builtin_package=None, strict=True)
        self.assertEqual(cm.exception.code, "bad_spec")
        self.assertIn("cycle", str(cm.exception))

    def test_a_cycle_among_builtins_raises(self):
        pkg = self.builtin_pkg([("biga", ("bigb",)), ("bigb", ("biga",))])
        with self.assertRaises(R.RegistryError) as cm:
            R.discover(entry_points=False, builtin_package=pkg)
        self.assertEqual(cm.exception.code, "bad_spec")
        self.assertIn("cycle", str(cm.exception))

    def test_a_plugin_in_a_cycle_with_a_builtin_is_the_one_refused(self):
        pkg = self.builtin_pkg([("bia", ("plb",))])
        d = self.plugin("p", "plb", after=("bia",))
        reg = R.discover(plugin_paths=[d], entry_points=False, builtin_package=pkg)
        self.assertEqual([e.reader for e in reg.refused], ["plb"])
        self.assertEqual(reg.names(), ["bia"])

    def test_a_hand_built_registry_still_raises(self):
        reg = R.Registry()
        reg.add(R.ReaderSpec(name="cyca", scan=lambda c: iter(()), after=("cycb",)), "test")
        reg.add(R.ReaderSpec(name="cycb", scan=lambda c: iter(()), after=("cyca",)), "test")
        with self.assertRaises(R.RegistryError):
            reg.names()


class TestPluginPathsType(_Tmp):
    def test_one_string_is_refused(self):
        d = self.plugin("p", "plain")
        for bad in (d, d.encode(), pathlib.Path(d)):
            with self.subTest(kind=type(bad).__name__):
                with self.assertRaises(TypeError):
                    R.discover(plugin_paths=bad, entry_points=False, builtin_package=None)
                with self.assertRaises(TypeError):
                    R.load_plugin_modules(bad)

    def test_a_list_of_one_works(self):
        d = self.plugin("p", "plain")
        reg = R.discover(plugin_paths=[d], entry_points=False, builtin_package=None)
        self.assertEqual(reg.names(), ["plain"])


CHILD = r'''
import importlib, json, sys
sys.path[0:0] = [sys.argv[1], sys.argv[2]]
from hayfind import registry as R
reg = R.discover(entry_points=False)
mods = sorted(m for m in sys.modules if m.startswith("hayfind.readers."))
for name in sys.argv[3:]:
    importlib.import_module("hayfind.readers." + name)
print(json.dumps({"readers": reg.names(), "refused": [str(e) for e in reg.refused], "modules": mods}))
'''


class TestTheRealReadersPackage(unittest.TestCase):
    def test_todays_baseline(self):
        sweep = SWEEP_DIR if SWEEP_DIR.is_dir() else ROOT / "vendor"         # a work tree, or a deploy
        if not sweep.is_dir():
            self.skipTest("no sweep list: set _HAYFIND_TEST_SWEEP_DIR (the runner does)")
        env = {k: v for k, v in os.environ.items() if k.startswith("HAYFIND_")}
        env.update({"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/nonexistent"),
                    "PYTHONDONTWRITEBYTECODE": "1"})
        found = sorted(p.stem for p in (PKG / "readers").glob("*.py") if not p.stem.startswith("_"))
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", CHILD, str(SRC), str(sweep), *found], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((got["readers"], got["refused"]),
                         (["convo", "file", "note", "reminder", "page"], []), got)     # the purchase reader is a plug-in
        loaded = {m.rpartition(".")[2] for m in got["modules"]}
        self.assertLessEqual(set(READER_MODULES), loaded)
        self.assertEqual(loaded & {"mail", "sheets", "slides"}, set(), "a single kind's reader loads with its first file")
        self.assertLess(loaded, set(found))


if __name__ == "__main__":
    unittest.main()
