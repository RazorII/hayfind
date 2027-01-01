"""test_s_archives_setting.py: the setting `archives`, whether hayfind looks into archives, as a person changes it.

The plan names what goes, the folder that is added says how many archives it holds, the count leaves them out while the
setting is off, and no app can change it. What the rules do with a file in an archive is test_s_archive_rules.py's.
Archives are switched on here for the copy under test only. stdlib only.
"""
from __future__ import annotations

import json
import subprocess
import unittest

import _plan_checks as PC                                                          # noqa: E402
from _harness import SRC                                                           # noqa: E402

ON = r'''
import json, os, sys
sys.path.insert(0, %r)
from hayfind import cli, common as C, estimate as E, facts as F, locations as L, members, overview as O, plan as P
from hayfind import removal as R
from hayfind.readers import formats, kinds as K
K.ARCHIVES_READY = True
read = dict(formats.on(), **{e: k for e, k in K.KINDS.items() if k.kind == K.ARCHIVE})
formats.on = lambda: read
req = json.loads(sys.argv[1])
if "early" in req:                                       # a hayfind that can't look into them yet
    K.ARCHIVES_READY = False
if "cli" in req:
    sys.argv = ["hayfind"] + req["cli"]
    sys.exit(cli.main())
if "going" in req:
    n, inside = req["going"]
    ids = ["a%%d.zip" %% i for i in range(n)] + ["a0.zip//n%%d.md" %% i for i in range(inside)]
    P._going = lambda rules, before, db: iter([("file:" + i, "file", i, "/" + i, "{}", R.RULE, False) for i in ids])
    R.Judge.ask = lambda *a, **k: None
    L.Rules.read = lambda *a, **k: L.Answer(False, L.ARCHIVES_OFF)
if "lines" in req:
    p = P.build([P.set_key("archives", req["lines"])])
    print(json.dumps([P.lines(p), p.rules, sorted(p.asks), P.reads_now(p)]))
if "count" in req:
    f = E.count([req["count"]], C.PROFILE)["folders"][0]
    print(json.dumps([f["documents"], f["kinds"].get("archive"), E.archives(f)]))
if "app_asks" in req:
    from hayfind import cmd_mcp_setup as M, profile_store as S
    try:
        said = P.prepare([P.set_key("archives", False)], "an app")[0]
    except P.Sorry as e:
        said = str(e)
    print(json.dumps([S.listed("archives"), "archives" in M.offered(), said]))
if "page" in req:
    print("\n".join(x for x in O.lines(O.gather()) if x.startswith("Archives")))
if "app" in req:
    n, inside = req["app"]
    print(F.render("overview", dict(O.gather(disk=False), archives={"on": True, "archives": n, "documents": inside}),
                   "counts"))
''' % str(SRC)


class Archives(PC.Base):
    def on(self, **req):
        r = subprocess.run([PC.PY, "-I", "-B", "-c", ON, json.dumps(req)], env=self.w.env(), capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=str(self.home), start_new_session=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return r.stdout.rstrip("\n")

    def setUp(self):
        super().setUp()
        self.write("Documents/a.md", "Documents/b.zip", "Documents/sub/c.tar.gz", "Extra/d.zip", "Extra/e.md")
        self.rows(PC.yes(self.docs))

    def test_the_plan_names_what_goes(self):
        """Archives and the documents in them, in the same step as a folder's; switched on it needs no more than --apply."""
        self.collect()
        lines, rules, asks, _now = json.loads(self.on(lines=False, going=[25, 1340]))
        self.assertEqual((lines, rules, asks), ([
            "  Stops looking into archives: 25 archives and 1,340 files in them can't be found any more once this is "
            "applied. Nothing on your disk changes."], True, []))
        for going, want in (([1, 1], "1 archive and 1 file in it can't"), ([1, 5], "1 archive and 5 files in it can't"),
                            ([3, 0], "3 archives can't"), ([1, 0], "1 archive can't")):
            self.assertEqual(json.loads(self.on(lines=False, going=going))[0], [
                "  Stops looking into archives: %s be found any more once this is applied. Nothing on your disk changes."
                % want])
        self.assertEqual(json.loads(self.on(lines=True)), [[
            "  Looks into the archives in your folders. The documents inside them become searchable too; hayfind hasn't "
            "counted those."], True, [], "It reads from now on: what lies in archives."])

    def test_the_command(self):
        out = self.ok("config", "set", "archives=off")
        self.assertIn("  Stops looking into archives.\n", out)
        self.assertNotIn("archives", self.data())
        self.ok("config", "set", "archives=off", "--apply")
        self.assertIs(self.data()["archives"], False)
        self.ok("config", "set", "archives=on", "--apply")
        self.assertIs(self.data()["archives"], True)
        self.refused("config", "set", "archives=some", code=2)

    def test_no_app_can_change_it(self):
        before = self.data()
        listed, offered, said = json.loads(self.on(app_asks=1))
        self.assertEqual((listed, offered, self.data()), (False, False, before))
        self.assertIn("archives", said)

    def test_a_folder_says_how_many_archives_it_holds(self):
        """Not once hayfind doesn't look into them."""
        said = "    It holds 1 archive. The documents inside it become searchable too; hayfind hasn't counted those."
        add = ["locations", "add", str(self.home / "Extra")]
        out = self.on(cli=add)
        self.assertIn("about 2 documents", out)
        self.assertIn(said, out.split("\n"))
        self.rows(PC.yes(self.docs), archives=False)
        out = self.on(cli=add)
        self.assertIn("about 1 document,", out)
        self.assertNotIn("archive", out)

    def test_the_count(self):
        self.assertEqual(json.loads(self.on(count=str(self.docs)))[::2], [3, 2])
        self.rows(PC.yes(self.docs), archives=False)
        self.assertEqual(json.loads(self.on(count=str(self.docs))), [1, None, 0])

    def test_the_overview(self):
        self.assertEqual(self.on(page=1), "Archives            on")
        self.assertEqual(self.on(page=1, early=1), "")
        for app, want in (([3, 40], ": 3 archives, with 40 files in them"), ([1, 1], ": 1 archive, with 1 file in it"),
                          ([1, 2], ": 1 archive, with 2 files in it"), ([3, 0], ": 3 archives"), ([0, 0], "")):
            self.assertIn("\nArchives            on%s\n" % want, self.on(app=app))
        self.assertIn("indexed", self.on(cli=["config", "why", str(self.docs / "b.zip")]))
        self.rows(PC.yes(self.docs), archives=False)
        self.assertEqual(self.on(page=1), "Archives            off: hayfind doesn't look into them")
        self.assertNotIn("indexed.", self.on(cli=["config", "why", str(self.docs / "b.zip")]))


if __name__ == "__main__":
    unittest.main()
