"""test_s_plugin_bytecode.py: loading a plug-in folder writes no bytecode into it, nor under a cache prefix.

    scripts/run-tests.sh test_s_plugin_bytecode

A plug-in folder is code the core only reads, often in a folder that syncs to other Macs, so importing it must
leave nothing there. The test runner starts every file with -B and a cache prefix, which would hide the fault, so
each test turns bytecode writing on (sys.dont_write_bytecode false, no prefix) for the load alone, then checks:

- registry.load_plugin_modules, and every loader that goes through it (discover, the status and setup hooks, the
  notify backends, the page fetchers), leaves no __pycache__ in the folder, and nothing under a cache prefix;
- a cache file already beside a plug-in is never read: the module runs from its source;
- a helper a plug-in imports from its own folder while it loads leaves no bytecode either;
- sys.dont_write_bytecode is what it was before, from either value, after a load that worked, after a plug-in that
  raised or exited at import (with on_error and without), after a ^C at import, and after a plug-in that loads
  another folder while it loads;
- a child Python started without -B loads a folder and leaves nothing for it, in the folder or under the cache
  prefix it was given (a temp one, so the package's own bytecode stays out of the tree under test).

stdlib only; runs on /usr/bin/python3 3.9 (test_v_plugin_bytecode runs the same tests on the venv's Python).
"""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

from _harness import SRC  # noqa: E402

from hayfind import fetch, hooks, notify     # noqa: E402  (imported before any test turns bytecode writing on)
from hayfind import registry as R            # noqa: E402

HELPER_NAME = "_hfpyc_helper"
PLAIN = "VALUE = 'from source'\n"
SEEN = "import sys\nSEEN = sys.dont_write_bytecode\n"
RAISES = "raise RuntimeError('raised at import')\n"
EXITS = "raise SystemExit(3)\n"
INTERRUPTED = "raise KeyboardInterrupt\n"
HELPER = "VALUE = 'from the helper'\n"
USES_HELPER = textwrap.dedent('''
    import os
    import sys
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, _here)
    try:
        import %s as _helper
    finally:
        sys.path.remove(_here)
    VALUE = _helper.VALUE
''' % HELPER_NAME)
NESTED = textwrap.dedent('''
    import sys
    from hayfind import registry
    INNER = registry.load_plugin_modules([%r])
    SEEN = sys.dont_write_bytecode
''')


class _Folder(unittest.TestCase):
    """A temp folder per test; Python's bytecode settings as a run without -B has them only inside writing()."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-pyc-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self._forget_modules)
        self.addCleanup(self._put_back, (sys.dont_write_bytecode, sys.pycache_prefix))

    @staticmethod
    def _put_back(saved):
        sys.dont_write_bytecode, sys.pycache_prefix = saved

    def _forget_modules(self):
        for name, mod in list(sys.modules.items()):
            path = os.path.realpath(getattr(mod, "__file__", None) or os.sep)
            if path.startswith(self.tmp + os.sep):
                del sys.modules[name]

    def folder(self, name, files):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        for fn, text in files.items():
            with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
                f.write(text)
        return d

    @contextlib.contextmanager
    def writing(self, dont_write=False, prefix=None):
        """sys.dont_write_bytecode and sys.pycache_prefix as given (by default as Python starts without -B and
        without a prefix) for the block only."""
        saved = (sys.dont_write_bytecode, sys.pycache_prefix)
        sys.dont_write_bytecode, sys.pycache_prefix = dont_write, prefix
        try:
            yield
        finally:
            sys.dont_write_bytecode, sys.pycache_prefix = saved

    def files_under(self, d):
        out = []
        for dp, _dns, fns in os.walk(d):
            out += [os.path.relpath(os.path.join(dp, n), d) for n in fns]
        return sorted(out)

    def assertNoBytecode(self, *folders):
        for d in folders:
            for dp, dns, fns in os.walk(d):
                self.assertNotIn("__pycache__", dns, dp)
                self.assertEqual([n for n in fns if n.endswith((".pyc", ".pyo"))], [], dp)

    def loaded(self, path):
        """True when a module in sys.modules was loaded from the file at `path`."""
        return any(getattr(m, "__file__", None) == path for m in list(sys.modules.values()))


class TestNoBytecodeBesidePlugins(_Folder):
    def test_a_folder_loads_and_leaves_no_bytecode(self):
        d = self.folder("plain", {"one.py": PLAIN, "two.py": PLAIN})
        with self.writing():
            mods = R.load_plugin_modules([d])
            self.assertIs(sys.dont_write_bytecode, False)
        self.assertEqual([(os.path.basename(m.__file__), m.VALUE) for m, _ in mods],
                         [("one.py", "from source"), ("two.py", "from source")])
        self.assertEqual(self.files_under(d), ["one.py", "two.py"])
        self.assertNoBytecode(d)

    def test_nothing_goes_under_a_cache_prefix_either(self):
        d = self.folder("plain", {"one.py": PLAIN})
        prefix = os.path.join(self.tmp, "prefix")
        os.makedirs(prefix)
        with self.writing(prefix=prefix):
            (mod, _), = R.load_plugin_modules([d])
        self.assertEqual(mod.VALUE, "from source")
        self.assertEqual(self.files_under(prefix), [])
        self.assertNoBytecode(d)

    def test_every_loader_that_goes_through_the_registry(self):
        loaders = [
            ("discover", lambda d: R.discover(plugin_paths=[d], entry_points=False, builtin_package=None)),
            ("status hooks", lambda d: hooks.collect("status", [d])),
            ("setup hooks", lambda d: hooks.collect("setup", [d])),
            ("notify backends", lambda d: notify.find_backend("no_such_backend", [d])),
            ("page fetchers", lambda d: fetch.build_pieces([d])),
        ]
        for i, (what, load) in enumerate(loaders):
            with self.subTest(loader=what):
                d = self.folder("by-%d" % i, {"one.py": PLAIN})
                with self.writing():
                    load(d)
                    self.assertIs(sys.dont_write_bytecode, False)
                self.assertTrue(self.loaded(os.path.join(d, "one.py")), what)
                self.assertNoBytecode(d)

    def test_a_cache_file_beside_a_plugin_is_never_read(self):
        d = self.folder("cached", {})
        src = os.path.join(d, "cached.py")
        planted, real = "VALUE = 'from a cache'\n", "VALUE = 'from source!'\n"
        self.assertEqual(len(planted), len(real))           # the cache's size check can't tell them apart
        with self.writing():
            pyc = importlib.util.cache_from_source(src)    # where Python looks for it beside the file
        with open(src, "w", encoding="utf-8") as f:
            f.write(planted)
        st = os.stat(src)
        py_compile.compile(src, cfile=pyc, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
        with open(src, "w", encoding="utf-8") as f:
            f.write(real)
        os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))  # nor its time check
        with open(pyc, "rb") as f:
            cache = f.read()
        with self.writing():
            (mod, _), = R.load_plugin_modules([d])
        self.assertEqual(mod.VALUE, "from source!")
        with open(pyc, "rb") as f:
            self.assertEqual(f.read(), cache)
        self.assertEqual(self.files_under(d), sorted(["cached.py", os.path.relpath(pyc, d)]))

    def test_a_helper_a_plugin_imports_while_it_loads_leaves_no_bytecode(self):
        d = self.folder("helped", {"helped.py": USES_HELPER, HELPER_NAME + ".py": HELPER})
        with self.writing():
            (mod, _), = R.load_plugin_modules([d])          # the helper's _ keeps it out of the plug-ins
        self.assertEqual(mod.VALUE, "from the helper")
        self.assertNoBytecode(d)


class TestTheFlagIsPutBack(_Folder):
    def test_after_plugins_that_load_raise_and_exit(self):
        for start in (False, True):
            with self.subTest(dont_write_bytecode=start):
                d = self.folder("mixed-%s" % start, {"a_seen.py": SEEN, "b_raises.py": RAISES, "c_exits.py": EXITS,
                                                      "d_plain.py": PLAIN})
                errors = []
                with self.writing(dont_write=start):
                    mods = R.load_plugin_modules([d], on_error=errors.append)
                    self.assertIs(sys.dont_write_bytecode, start)
                self.assertEqual([os.path.basename(m.__file__) for m, _ in mods], ["a_seen.py", "d_plain.py"])
                self.assertIs(mods[0][0].SEEN, True)              # set while a plug-in runs at import
                self.assertEqual([(e.code, os.path.basename(e.origin)) for e in errors],
                                 [("import_failed", "b_raises.py"), ("import_failed", "c_exits.py")])
                self.assertNoBytecode(d)

    def test_after_a_plugin_that_fails_without_on_error(self):
        for start in (False, True):
            for kind, body in (("raises", RAISES), ("exits", EXITS)):
                with self.subTest(dont_write_bytecode=start, plugin=kind):
                    d = self.folder("%s-%s" % (kind, start), {"bad.py": body})
                    with self.writing(dont_write=start):
                        with self.assertRaises(R.RegistryError) as cm:
                            R.load_plugin_modules([d])
                        self.assertIs(sys.dont_write_bytecode, start)
                    self.assertEqual(cm.exception.code, "import_failed")
                    self.assertNoBytecode(d)

    def test_after_an_interrupt_at_import(self):
        for start in (False, True):
            with self.subTest(dont_write_bytecode=start):
                d = self.folder("interrupted-%s" % start, {"stop.py": INTERRUPTED})
                with self.writing(dont_write=start):
                    with self.assertRaises(KeyboardInterrupt):
                        R.load_plugin_modules([d], on_error=lambda e: None)     # ^C is never a plug-in's error
                    self.assertIs(sys.dont_write_bytecode, start)
                self.assertNoBytecode(d)

    def test_after_a_plugin_that_loads_another_folder_while_it_loads(self):
        inner = self.folder("inner", {"one.py": PLAIN})
        outer = self.folder("outer", {"nests.py": NESTED % inner})
        with self.writing():
            (mod, _), = R.load_plugin_modules([outer])
            self.assertIs(sys.dont_write_bytecode, False)
        self.assertIs(mod.SEEN, True)                             # still set after the inner load ended
        self.assertEqual([m.VALUE for m, _ in mod.INNER], ["from source"])
        self.assertNoBytecode(outer, inner)


CHILD = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import registry as R
before = sys.dont_write_bytecode
mods = R.load_plugin_modules([sys.argv[2]])
print(json.dumps({"before": before, "after": sys.dont_write_bytecode, "prefix": sys.pycache_prefix,
                  "values": [m.VALUE for m, _ in mods]}))
'''


class TestAChildWithoutB(_Folder):
    def test_a_python_started_without_b_writes_nothing_for_the_folder(self):
        d = self.folder("child", {"one.py": PLAIN})
        prefix = os.path.join(self.tmp, "prefix")
        r = subprocess.run([sys.executable, "-I", "-X", "pycache_prefix=" + prefix, "-c", CHILD, str(SRC), d],
                           env={"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/nonexistent")},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got, {"before": False, "after": False, "prefix": prefix, "values": ["from source"]})
        self.assertNoBytecode(d)
        written = self.files_under(prefix)
        self.assertTrue(any(os.path.basename(p).startswith("registry.") for p in written),
                        "the child wrote no bytecode at all, so it shows nothing")
        mirror = os.path.relpath(d, os.sep) + os.sep                  # where the prefix would hold the folder's
        self.assertEqual([p for p in written if p.startswith(mirror)], [])


if __name__ == "__main__":
    unittest.main()
