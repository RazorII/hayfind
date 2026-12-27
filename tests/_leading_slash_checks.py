"""_leading_slash_checks.py: a path written with two or more leading slashes names the folder it names with one.

    from _leading_slash_checks import ProfileChecks, RequestChecks, FunctionChecks

test_s_leading_slashes runs these on /usr/bin/python3 and test_v_leading_slashes on the venv's Python; every child
process runs on the same interpreter as its test.

macOS reads //Users/me as /Users/me, but os.path.normpath and pathlib keep two leading slashes (three or more become
one), so a folder could be compared as two places: an old profile's `roots` entry with two of them gave no document,
and the next run removed the ones the folder had. Each check writes a path with one slash, then with two and three, in
the profile or in a request, and expects the same answer.

Every folder, document and conversation is invented, in a temp folder. stdlib only.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("_leading_slash_checks")

from _collection_controls import CLI, World, transcript   # noqa: E402

from hayfind import common as C             # noqa: E402
from hayfind import config                  # noqa: E402

TEXT = "The %s nests in the old quarry, where it stacks firewood, bakes bread and turns the compost heap every autumn.\n"
WAYS = ("//", "///")
SID = "0a1b2c3d-0000-4000-8000-%012d"


def led(way, p):
    """The absolute path `p` with `way` for its leading slash."""
    return way + str(p).lstrip("/")


class Checks(object):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-ls-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.w.stop_server)              # runs before the folder is removed
        self.one = self.w.root("one", {"a.md": TEXT % "quokka", "sub/b.md": TEXT % "wombat"})
        self.two = self.w.root("two", {"c.md": TEXT % "numbat"})

    def collected(self, *args, **extra):
        rc, res, err = self.w.collect(*args, **extra)
        self.assertEqual(rc, 0, err[-2000:])
        return res


class ProfileChecks(Checks):
    """Paths the profile holds, and the state folder's in the environment."""

    ALL = ["file:a.md", "file:sub/b.md"]

    def same_each_way(self, profile, want, **extra):
        """profile(way) is collected with "/", then with each of WAYS: `want` every time, and nothing goes."""
        for way in ("/",) + WAYS:
            with self.subTest(way=way):
                self.w.profile(profile(way))
                res = self.collected("--all", **extra)
                self.assertEqual(self.w.docs(), want)
                self.assertEqual(res.get("docs_deleted", 0), 0)

    def test_roots(self):
        self.same_each_way(lambda way: {"roots": [led(way, self.one), led(way, self.two)]},
                           ["file:%s/c.md" % self.two] + self.ALL)

    def test_locations_and_the_folders_that_name_documents(self):
        self.same_each_way(lambda way: {
            "contract_version": 2, "id_roots": [led(way, self.one), led(way, self.two)], "exclude": {"patterns": []},
            "locations": [{"path": led(way, self.one), "index": True}, {"path": led(way, self.two), "index": True}]},
            ["file:%s/c.md" % self.two] + self.ALL)

    def test_a_place_left_out(self):
        self.same_each_way(lambda way: {"roots": [str(self.one)],
                                        "exclude": {"paths": [led(way, self.one / "sub")]}}, ["file:a.md"])

    def test_the_transcripts_folder_and_a_project_it_skips(self):
        projects, private = self.w.base / "projects", self.w.base / "work" / "private"
        transcript(projects, C.claude_project_dir(str(private)), SID % 1, "bilby")
        transcript(projects, C.claude_project_dir(str(private.parent)), SID % 2, "potoroo")
        self.same_each_way(lambda way: {"readers": {"convo": {"projects": led(way, projects),
                                                              "skip_projects": [led(way, private)]}}},
                           ["convo:" + SID % 2])

    def test_the_home_and_the_state_folder(self):
        for name, var in (("home", "HOME"), ("state", "HAYFIND_HOME")):
            with self.subTest(var=var):
                self.same_each_way(lambda way: {"roots": [str(self.one)]}, self.ALL,
                                   **{var: led("//", getattr(self.w, name))})


class RequestChecks(Checks):
    """Paths a person or an app writes in a command, for each of `docs`: (the document, its path)."""

    def setUp(self):
        super().setUp()
        self.w.profile({"roots": [str(self.one), str(self.two)]})
        self.collected()
        self.docs = (("file:sub/b.md", self.one / "sub" / "b.md"), ("file:%s/c.md" % self.two, self.two / "c.md"))

    def cli(self, *args):
        rc, out, err = self.w.run(CLI, *args)
        return rc, out + err

    def test_show(self):
        for _doc, p in self.docs:
            want = self.cli("show", str(p))
            self.assertEqual(want[0], 0, want[1])
            for way in WAYS:
                with self.subTest(way=way, name=p.name):
                    self.assertEqual(self.cli("show", led(way, p)), want)

    def test_forget(self):
        for way, (doc, p) in zip(WAYS, self.docs):
            with self.subTest(way=way):
                self.assertIn(doc, self.w.docs())
                rc, said = self.cli("forget", led(way, p))
                self.assertEqual(rc, 0, said)
                self.assertNotIn(doc, self.w.docs())

    def test_search_in(self):
        for way in ("/",) + WAYS:
            with self.subTest(way=way):
                rc, said = self.cli("search", "nests", "--exact", "--no-log", "--in", led(way, self.one / "sub"))
                self.assertEqual(rc, 0, said)
                self.assertIn("b.md", said)
                self.assertNotIn("c.md", said)

    def test_collect_one_folder(self):
        for i, way in enumerate(WAYS):
            with self.subTest(way=way):
                (self.one / "sub" / ("new%d.md" % i)).write_text(TEXT % "bettong", encoding="utf-8")
                self.collected("--folder", led(way, self.one / "sub"))
                self.assertIn("file:sub/new%d.md" % i, self.w.docs())
                rc, _res, err = self.w.collect("--folder", led(way, self.w.home))
                self.assertEqual((rc, err.strip()), (2, "collect: %s isn't in a folder hayfind indexes. Nothing was read"
                                                     % self.w.home))


class FunctionChecks(object):
    def test_expand(self):
        env = {"HOME": "//Users/example"}
        for p, want in (("//Users/example/a", "/Users/example/a"), ("////x", "/x"), ("//", "/"), ("/", "/"),
                        ("/a//b", "/a//b"), ("a//b", "a//b"), ("", ""), ("~", "/Users/example"),
                        ("~/a", "/Users/example/a")):
            self.assertEqual(config.expand(p, env), want, p)
        with mock.patch.dict(os.environ, {"HOME": "//Users/example"}):
            self.assertEqual(config.expand("~/a"), "/Users/example/a")

    def test_a_folder_the_environment_names(self):
        for value, want in (("//Users/example/x", "/Users/example/x"), ("///Users/example/x", "/Users/example/x"),
                            ("~/x", "/Users/example/x"), ("", "/Users/example/default")):
            with mock.patch.dict(os.environ, {"HOME": "//Users/example", "HAYFIND_EXAMPLE": value}):
                self.assertEqual(C._env_path("HAYFIND_EXAMPLE", "//Users/example/default"), Path(want), value)
