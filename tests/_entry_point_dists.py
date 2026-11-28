"""_entry_point_dists.py: real installed distributions for the registry's entry-point discovery, unmocked.

test_s_registry_dists (on /usr/bin/python3 3.9) and test_v_registry_dists (on the venv's Python) run the same checks,
so both interpreters must give the same load order, the same collision winner and the same origins.

Two site folders are written to a temp folder and put first on sys.path:
  site1/  b_dist-1.0.dist-info  entry point aa -> a reader `from_b` with the alias `shared`
          a_dist-1.0.dist-info  entry point zz -> a reader `from_a` with the alias `shared`
          dup_dist-1.0.dist-info entry point dupr -> a reader `dupr`
          nameless-1.0.dist-info  no Name in its METADATA; entry point nml -> a reader `nml`
          other_nameless-1.0.dist-info  no Name either; entry point onl -> a reader `onl`
  site2/  dup_dist-2.0.dist-info the same distribution again, shadowed by site1's copy (first on sys.path wins)
          nameless-2.0.dist-info  the nameless one again: de-duplicated by its folder name, so shadowed too
Sorted by (distribution, entry point), a_dist:zz loads before b_dist:aa although "aa" < "zz", so from_a keeps
`shared` and from_b is refused; the shadowed copies of dup_dist and of the nameless one are never loaded, so
neither can collide with itself, and the two different nameless distributions both load.

stdlib only; runs on /usr/bin/python3 3.9 and later.
"""
from __future__ import annotations

import importlib
import os
import shutil
import sys
import tempfile

from hayfind import registry as R

MODS = ("hf_ep_fixture_a", "hf_ep_fixture_b", "hf_ep_fixture_dup", "hf_ep_fixture_dup2", "hf_ep_fixture_nml",
        "hf_ep_fixture_nml2", "hf_ep_fixture_onl")
READER_SRC = ("from hayfind.registry import ReaderSpec\n\n\ndef _scan(ctx):\n    return iter(())\n\n\n"
              "READER = ReaderSpec(name=%r, scan=_scan, aliases=%r)\n")


def _dist(site, name, version, eps, named=True):
    d = os.path.join(site, "%s-%s.dist-info" % (name, version))
    os.makedirs(d)
    with open(os.path.join(d, "METADATA"), "w") as f:
        f.write("Metadata-Version: 2.1\n%sVersion: %s\n" % ("Name: %s\n" % name if named else "", version))
    with open(os.path.join(d, "entry_points.txt"), "w") as f:
        f.write("[%s]\n" % R.GROUP)
        for ep, target in eps:
            f.write("%s = %s\n" % (ep, target))
    with open(os.path.join(d, "RECORD"), "w") as f:
        f.write("")


def _module(site, mod, name, aliases):
    with open(os.path.join(site, mod + ".py"), "w") as f:
        f.write(READER_SRC % (name, tuple(aliases)))


class Fixture(object):
    def __init__(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-ep-", dir="/tmp"))
        self.site1, self.site2 = os.path.join(self.root, "site1"), os.path.join(self.root, "site2")
        os.makedirs(self.site1)
        os.makedirs(self.site2)
        _dist(self.site1, "b_dist", "1.0", [("aa", "hf_ep_fixture_b:READER")])
        _dist(self.site1, "a_dist", "1.0", [("zz", "hf_ep_fixture_a:READER")])
        _dist(self.site1, "dup_dist", "1.0", [("dupr", "hf_ep_fixture_dup:READER")])
        _dist(self.site2, "dup_dist", "2.0", [("dupr", "hf_ep_fixture_dup2:READER")])
        _dist(self.site1, "nameless", "1.0", [("nml", "hf_ep_fixture_nml:READER")], named=False)
        _dist(self.site2, "nameless", "2.0", [("nml", "hf_ep_fixture_nml2:READER")], named=False)
        _dist(self.site1, "other_nameless", "1.0", [("onl", "hf_ep_fixture_onl:READER")], named=False)
        _module(self.site1, "hf_ep_fixture_a", "from_a", ["shared"])
        _module(self.site1, "hf_ep_fixture_b", "from_b", ["shared"])
        _module(self.site1, "hf_ep_fixture_dup", "dupr", [])
        _module(self.site2, "hf_ep_fixture_dup2", "dupr", [])
        _module(self.site1, "hf_ep_fixture_nml", "nml", [])
        _module(self.site2, "hf_ep_fixture_nml2", "nml", [])
        _module(self.site1, "hf_ep_fixture_onl", "onl", [])
        self.saved_path = list(sys.path)
        sys.path[0:0] = [self.site1, self.site2]
        importlib.invalidate_caches()

    def close(self):
        sys.path[:] = self.saved_path
        for m in MODS:
            sys.modules.pop(m, None)
        importlib.invalidate_caches()
        shutil.rmtree(self.root, ignore_errors=True)


class EntryPointChecks(object):
    """The same checks on whatever Python runs them."""

    def setUp(self):
        self.fx = Fixture()
        self.addCleanup(self.fx.close)

    def ours(self, rows):
        return [(d, n) for d, n, _ in rows if n in ("aa", "zz", "dupr")]

    def test_load_order_is_by_distribution_then_name(self):
        self.assertEqual(self.ours(R._entry_points()), [("a_dist", "zz"), ("b_dist", "aa"), ("dup_dist", "dupr")])

    def test_a_shadowed_distribution_is_loaded_once(self):
        rows = [r for r in R._entry_points() if r[1] == "dupr"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2].value, "hf_ep_fixture_dup:READER", "the copy first on sys.path wins")

    def test_the_winner_and_the_origins(self):
        reg = R.discover(entry_points=True, builtin_package=None)
        self.assertEqual(sorted(n for n in reg.names() if n in ("from_a", "from_b", "dupr")), ["dupr", "from_a"])
        self.assertEqual(reg.origin("from_a"), "entry_point:a_dist:zz")
        self.assertEqual(reg.origin("dupr"), "entry_point:dup_dist:dupr")
        ours = [e for e in reg.refused if e.reader in ("from_a", "from_b", "dupr")]
        self.assertEqual([(e.code, e.reader, e.origin, e.other, e.other_origin) for e in ours],
                         [("collision", "from_b", "entry_point:b_dist:aa", "from_a", "entry_point:a_dist:zz")])

    def test_a_nameless_distribution_is_loaded_once_by_its_folder_name(self):
        rows = [r for r in R._entry_points() if r[1] in ("nml", "onl")]
        self.assertEqual(sorted(r[1] for r in rows), ["nml", "onl"], "one nml (shadowed copy skipped), one onl")
        self.assertEqual([r[2].value for r in rows if r[1] == "nml"], ["hf_ep_fixture_nml:READER"],
                         "the copy first on sys.path wins")
        reg = R.discover(entry_points=True, builtin_package=None)
        self.assertEqual(sorted(n for n in reg.names() if n in ("nml", "onl")), ["nml", "onl"])
        self.assertEqual([e.reader for e in reg.refused if e.reader in ("nml", "onl")], [])
