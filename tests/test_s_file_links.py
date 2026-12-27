"""test_s_file_links.py: where a file is in words, and the link that opens it on an iPhone or iPad (hayfind.file_links),
and the index job's look at which folders are in iCloud Drive (hayfind.syncs).

- A link is whole and percent-encoded or it isn't given; the folder's link stays when only the file's is too long.
- A folder's name can't fake a line, a `›` or iCloud Drive.
- Each of the two signs is enough alone; another service's attribute and a person's own link are none.
- Whole runs store the fact: one folder's run and one that can't look change nothing, a moved folder loses its link.
- Every result and `show` have the fields, for the owner only, and an MCP process that stays open follows the server.
- What `hayfind mcp` and the command line write: a plug-in's answer first, each link with where it opens.

The attribute can't be written by hand, so a stand-in answers for it here; one check reads a plain attribute through the
real call. Invented folders under a temp HOME. stdlib only.
"""
from __future__ import annotations

import collections
import contextlib
import errno
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

from _harness import require_temp_home          # noqa: E402

require_temp_home("test_s_file_links")

import _mcp_checks as M                         # noqa: E402
from _collection_controls import CLI, TEXT, World        # noqa: E402
from _move_checks import STOP                   # noqa: E402
from hayfind import client                      # noqa: E402
from hayfind import cmd_mcp as MCP              # noqa: E402
from hayfind import cmd_search                  # noqa: E402
from hayfind import common as C                 # noqa: E402
from hayfind import file_links as FL            # noqa: E402
from hayfind import guard                       # noqa: E402
from hayfind import links as L                  # noqa: E402
from hayfind import moving                      # noqa: E402
from hayfind import schema                      # noqa: E402
from hayfind import server                      # noqa: E402
from hayfind import syncs                       # noqa: E402
from hayfind.hooks import OpenLink              # noqa: E402

HOME = "/Users/example"
IOS = "shareddocuments:///private/var/mobile/Library/Mobile%20Documents/com~apple~CloudDocs"
CLOUD = HOME + "/" + FL.CLOUD
ICLOUD = "com.apple.CloudDocs.iCloudDriveFileProvider/0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
OTHER = "com.example.drive.fileprovider/one"
JOB = "job-20261201-090000"
OPENS = "opens in the Files app on an iPhone or iPad"
GOOD = {"full_path": HOME + "/Documents/Taxes/a.pdf", "where": "iCloud Drive › Documents › Taxes",
        "link": IOS + "/Documents/Taxes/a.pdf", "folder_link": IOS + "/Documents/Taxes"}


class Words(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(FL, "_home", return_value=HOME)
        p.start()
        self.addCleanup(p.stop)

    def of(self, path, facts=None, **kw):
        return FL.of(path, {HOME + "/Documents": "Documents", CLOUD: ""} if facts is None else facts, **kw)

    def test_a_file_in_icloud_drive(self):
        self.assertEqual(self.of(CLOUD + "/Taxes/2025/a.pdf"),
                         {"where": "iCloud Drive › Taxes › 2025", "link": IOS + "/Taxes/2025/a.pdf",
                          "folder_link": IOS + "/Taxes/2025"})
        self.assertEqual(self.of(CLOUD + "/a.pdf"),
                         {"where": "iCloud Drive", "link": IOS + "/a.pdf", "folder_link": IOS})
        self.assertEqual(self.of(CLOUD), {"where": "iCloud Drive", "link": IOS, "folder_link": None})
        self.assertEqual(self.of(HOME + "/Documents/Taxes/a.pdf"), {k: GOOD[k] for k in GOOD if k != "full_path"})
        self.assertEqual(self.of(HOME + "/Documents/Taxes")["link"], IOS + "/Documents/Taxes")

    def test_a_file_that_is_only_on_this_mac(self):
        for path, where in ((HOME + "/Documents/Clips/a.mov", "Documents › Clips"), (HOME + "/a.md", "Home folder"),
                            ("/Volumes/Disk/x/a.md", "/Volumes/Disk/x"), (HOME + "er/x/a.md", HOME + "er/x")):
            self.assertEqual(self.of(path, {HOME + "/Documents": None}),
                             {"where": where, "link": None, "folder_link": None})
        self.assertEqual(self.of(CLOUD + "/Taxes/a.md", {}),               # not looked at yet: the place alone
                         {"where": "iCloud Drive › Taxes", "link": None, "folder_link": None})

    def test_the_nearest_folder_decides(self):
        facts = {HOME + "/Documents": "Documents", HOME + "/Documents/Away": None, HOME + "/Doc": None}
        self.assertIsNone(self.of(HOME + "/Documents/Away/a.md", facts)["link"])
        self.assertIsNone(self.of(HOME + "/Documentsish/a.md", facts)["link"])
        self.assertEqual(self.of(HOME + "/Documents/Awayish/a.md", facts)["link"], IOS + "/Documents/Awayish/a.md")

    def test_every_name_comes_back_from_its_link(self):
        nfd = unicodedata.normalize("NFD", "Café")
        for name in ("a b.md", "\U0001f3e0 home.md", "x (1) [2] {3}.md", "it's \"q\" <b>.md", "50% #1?.md", nfd,
                     "あいう えお.md", "a&b=c;d+e@f:g$h!i*j,k|l\\m^n`o.md", "\U0001f468‍\U0001f469.md"):
            with self.subTest(name=name):
                got = self.of(CLOUD + "/T/" + name)["link"]
                self.assertRegex(got, r"\A[A-Za-z0-9:/%._~-]+\Z")
                self.assertEqual(unquote(got[len(IOS):]), "/T/" + unicodedata.normalize("NFC", name))
                self.assertEqual(FL.opens(got), OPENS)

    def test_too_long_is_left_out_and_never_cut(self):
        room = FL.URL_MOST - len(IOS + "/T/")
        self.assertEqual(len(self.of(CLOUD + "/T/" + "a" * room)["link"]), FL.URL_MOST)
        got = self.of(CLOUD + "/T/" + "a" * (room + 1))
        self.assertEqual((got["link"], got["folder_link"], got["where"]), (None, IOS + "/T", "iCloud Drive › T"))
        wide = "あ" * 80                                          # nine characters of a link each
        got = self.of(CLOUD + "/" + "/".join([wide] * 2) + "/" + wide + ".md")
        self.assertIsNone(got["link"])
        self.assertEqual(unquote(got["folder_link"]), unquote(IOS) + "/" + "/".join([wide] * 2))
        got = self.of(CLOUD + "/" + "/".join([wide] * 4) + "/a.md")
        self.assertEqual((got["link"], got["folder_link"]), (None, None))
        self.assertEqual(got["where"], " › ".join(["iCloud Drive"] + [wide] * 4))

    def test_a_name_cant_fake_a_line_a_step_or_icloud_drive(self):
        for name, shown in (("a\nlink: x", "a\\u000alink: x"), ("a › b", "a \\u203a b"), ("\u202ea", "\\u202ea"),
                            ("a\u2028b", "a\\u2028b"), ("a\u200fb", "a\\u200fb"), ("a\rb", "a\\u000db")):
            for top, facts in ((CLOUD, None), (HOME + "/Work", {})):
                where = self.of("%s/%s/f.md" % (top, name), facts)["where"]
                self.assertTrue(where.endswith(" › " + shown), where)
                self.assertEqual(len(where.splitlines()), 1)
        for name in ("iCloud Drive", "icloud  drive", "iCloud\u00a0Drive", "iCloud\u200d Drive"):
            self.assertTrue(self.of("%s/%s/x/a.md" % (HOME, name), {})["where"].startswith("Home folder › "), name)

    def test_what_icloud_drive_leaves_out_and_what_is_gone(self):
        for rel in ("T.nosync/a.md", "T.NoSync/x/a.md", "x.tmp/a.md"):
            got = self.of(CLOUD + "/" + rel)
            self.assertEqual((got["link"], got["folder_link"]), (None, None), rel)
        got = self.of(CLOUD + "/T/a.nosync")
        self.assertEqual((got["link"], got["folder_link"]), (None, IOS + "/T"))
        self.assertEqual(self.of(CLOUD + "/T/a.md", gone=True),
                         {"where": "iCloud Drive › T", "link": None, "folder_link": None})

    def test_what_isnt_a_whole_path_has_nothing(self):
        for path in (None, 7, "", "a/b.md", "/", "//x", "/a/../b", "/a/./b", "/a//b", "/a/", "/a\0b"):
            self.assertEqual(set(self.of(path).values()), {None}, path)
        self.assertIsNone(self.of(CLOUD + "/a\ud800.md")["link"])

    def test_the_link_on_the_mac_is_built_and_off(self):
        self.assertIs(FL.MAC_LINK, False)
        path = HOME + "/Work/a b.md"
        self.assertIsNone(self.of(path, {})["link"])
        self.assertIsNone(FL.opens("file:///Users/example/a.md"))
        with mock.patch.object(FL, "MAC_LINK", True):
            got = self.of(path, {})
            self.assertEqual((got["link"], got["folder_link"]),
                             ("file:///Users/example/Work/a%20b.md", "file:///Users/example/Work"))
            self.assertEqual(FL.lines(got)[1], "link (opens on this Mac only; pass it on exactly as it stands): "
                             "[a b.md](file:///Users/example/Work/a%20b.md)")
            self.assertTrue(self.of(CLOUD + "/a.md")["link"].startswith("shareddocuments:"))


class Lines(unittest.TestCase):
    """What a front end writes from an answer."""

    def test_the_lines(self):
        self.assertEqual(FL.lines(GOOD), [
            "where: iCloud Drive › Documents › Taxes",
            "link (%s; pass it on exactly as it stands): [a.pdf](%s)" % (OPENS, GOOD["link"]),
            "link to its folder (the same): [Taxes](%s)" % GOOD["folder_link"]])
        self.assertEqual(FL.lines(dict(GOOD, link=None))[1:], [
            "link to its folder (%s): [Taxes](%s)   the file is called a.pdf" % (OPENS, GOOD["folder_link"])])
        self.assertEqual(FL.lines(GOOD, folder=False), FL.lines(GOOD)[:2])
        self.assertEqual(FL.lines(dict(GOOD, link=None), folder=False), FL.lines(dict(GOOD, link=None)))
        self.assertEqual(FL.lines(GOOD, pass_on=False)[1:], [       # the command line: the bare address
            "link (%s): %s" % (OPENS, GOOD["link"]), "link to its folder (the same): " + GOOD["folder_link"]])
        self.assertTrue(FL.lines(dict(GOOD, link=None, called="b.pdf"))[1].endswith("   the file is called b.pdf"))
        for bad in ({"full_path": "/h/a\nlink (x): y.md"}, {"called": "a\nlink (x): y.md"}):
            got = FL.lines(dict(GOOD, link=None, **bad))[1]
            self.assertTrue(got.endswith("called a\\u000alink (x): y.md"), got)
        long = FL.lines(dict(GOOD, where="a" * 9000))[0]
        self.assertEqual((len(long), long[-1]), (len("where: ") + FL.WHERE_MOST, "…"))

    def test_a_link_for_a_model_is_whole_whatever_the_file_is_called(self):
        for name, shown in (("a b.md", "a b.md"), ("a [1](https://evil.example) b.md", "a (1)(https://evil.example) b.md"),
                            ("a](https://evil.example", "a)(https://evil.example"), ("`<b>\\", "\\u0060\\u003cb\\u003e\\u005c"),
                            ("a\u202egpj.md", "a\\u202egpj.md")):
            for url in (FL.of(CLOUD + "/T/" + name.replace("/", ":"), {CLOUD: ""})["link"], "https://example.com/a"):
                said = FL.markdown(url, None if url.startswith("shared") else name)
                want = shown.replace("/", ":") if url.startswith("shared") else shown
                self.assertEqual(said, "[%s](%s)" % (want, url))
                self.assertEqual([said.count(c) for c in "[]\n"], [1, 1, 0], said)
                self.assertNotRegex(url, r"[\s()<>\[\]]")            # nothing in it ends the address early
        self.assertEqual(FL.markdown(IOS), "[iCloud Drive](%s)" % IOS)
        self.assertEqual(FL.markdown("https://example.com/", ""), "[open](https://example.com/)")

    def test_only_what_hayfind_would_have_written_is_its_link(self):
        for bad in ("/../x", "/a/..", "/./a", "/a/.", "//a", "/a/", "/%2e%2e/x", "/a%2Fb", "/a%2fb", "/a%0Ab", "/a%00b",
                    "/a%7Fb", "/a%C2%85b", "/%61", "/caf%c3%a9", "/Cafe%CC%81", "/a%FF", "/a%", "/a%2", "/a.md\n",
                    "/a?b", "/a#b", "/é"):
            self.assertIsNone(FL.opens(IOS + bad), bad)
        self.assertIsNone(FL.opens(IOS.replace("%20", " ")))
        for good in ("", "/Caf%C3%A9", "/a%20b", "/..a", "/a%25b"):
            self.assertEqual(FL.opens(IOS + good), OPENS, good)
        self.assertEqual(FL.of(CLOUD + "/T/a\nb.md", {CLOUD: ""}),
                         {"where": "iCloud Drive › T", "link": None, "folder_link": IOS + "/T"})

    def test_an_older_server_and_a_link_that_isnt_hayfinds(self):
        self.assertEqual(FL.checked({"path": "a.md"}), FL.NOTHING)
        self.assertEqual(FL.lines({"path": "a.md"}), [])
        for bad in ("https://example.com/a", "file:///Users/example/a", IOS + "/a b", IOS + "/a)", IOS + "/a\nb",
                    "shareddocuments:///private/var/other", IOS + "/" + "a" * 2048, IOS + "x", 7, ["x"]):
            self.assertIsNone(FL.checked({"link": bad, "folder_link": bad})["link"], bad)
        self.assertEqual(FL.lines({"where": "a\nb"}), ["where: a\\u000ab"])


Found = collections.namedtuple("Found", "path state reason")


class Signs(unittest.TestCase):
    """syncs.decide on real folders; `marks` stands in for the attribute."""

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="hf-fl-", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.cloud = os.path.join(self.home, FL.CLOUD)
        for d in ("Documents/Taxes", "Desktop", "Work", FL.CLOUD + "/Taxes"):
            os.makedirs(os.path.join(self.home, d))
        self.marks, self.stay, self.looked = {}, {}, []
        for p in (mock.patch.dict(os.environ, {"HOME": self.home}), mock.patch.object(syncs, "marked", self.marked),
                  mock.patch.object(syncs, "attribute", self.attribute)):
            p.start()
            self.addCleanup(p.stop)

    def attribute(self, path):
        self.looked.append(path)
        v = self.marks.get(path)
        if isinstance(v, Exception):
            raise v
        return v

    def marked(self, path):
        v = self.stay.get(path, False)
        if isinstance(v, Exception):
            raise v
        return v

    def follow(self, path):
        real = os.path.realpath(path)
        return mock.Mock(error=None, refused=None, kind="dir" if os.path.isdir(real) else None, stored=C.nfc(real))

    def decide(self, *rels, **kw):
        state = kw.get("state", "ok")
        found = [Found(self.at(r), state, None) for r in rels]
        return syncs.decide(mock.Mock(follow=self.follow), found, kw.get("held", {}), kw.get("look", True))

    def at(self, rel):
        return os.path.join(self.home, rel) if rel else self.home

    def link(self, name, to=None):
        os.symlink(to or self.at(name), os.path.join(self.cloud, name))

    def test_in_icloud_drive_itself(self):
        self.assertEqual(self.decide(FL.CLOUD, FL.CLOUD + "/Taxes"), {self.cloud: "", self.cloud + "/Taxes": "Taxes"})

    def test_neither_sign(self):
        self.assertEqual(self.decide("Documents", "Work"), {self.at("Documents"): None, self.at("Work"): None})

    def test_the_attribute_alone_on_the_folder_or_above_it(self):
        self.marks[self.at("Documents")] = ICLOUD
        want = {self.at("Documents"): "Documents", self.at("Documents/Taxes"): "Documents/Taxes",
                self.at("Desktop"): None}
        self.assertEqual(self.decide("Documents", "Documents/Taxes", "Desktop"), want)
        self.assertEqual({k: v for k, v in self.decide("Documents", look=False).items()},
                         {self.at("Documents"): "Documents"})

    def test_the_link_alone(self):
        self.link("Documents")
        self.assertEqual(self.decide("Documents/Taxes", "Desktop"),
                         {self.at("Documents/Taxes"): "Documents/Taxes", self.at("Desktop"): None})

    def test_another_services_attribute_and_a_persons_own_link_are_no_sign(self):
        self.marks[self.at("Documents")] = OTHER
        self.link("Documents")
        self.link("Work")
        self.link("Desktop", self.at("Work"))
        self.assertEqual(set(self.decide("Documents", "Work", "Desktop").values()), {None})
        self.marks = {self.at("Work"): ICLOUD}                   # a mark where macOS never puts iCloud Drive
        self.assertEqual(self.decide("Work"), {self.at("Work"): None})

    def test_the_nearest_mark_counts(self):
        self.marks = {self.at("Documents"): ICLOUD, self.at("Documents/Taxes"): OTHER}
        self.assertEqual(self.decide("Documents/Taxes"), {self.at("Documents/Taxes"): None})

    def test_a_row_that_is_a_link_is_where_it_leads(self):
        os.symlink(self.cloud + "/Taxes", self.at("Short"))
        os.symlink(self.at("Work"), self.at("Documents/Out"))
        self.marks[self.at("Documents")] = ICLOUD
        got = self.decide("Short", "Documents/Out", "Documents")
        self.assertEqual((got[self.at("Short")], got[self.cloud + "/Taxes"]), ("Taxes", "Taxes"))
        self.assertIsNone(got[self.at("Documents/Out")])

    def test_cant_look_keeps_what_was_known_and_gone_doesnt(self):
        docs = self.at("Documents")
        held = {docs: "Documents"}
        for state in ("denied", "cant_tell"):
            self.assertEqual(self.decide("Documents", held=held, state=state), held)
        self.assertEqual(self.decide("Documents", held=held, look=False), held)      # no mark, and it may not look
        for state in ("missing", "refused", "left_out"):
            self.assertEqual(self.decide("Documents", held=held, state=state), {docs: None})
        self.marks[docs] = syncs.CantTell("EPERM")
        self.assertEqual(self.decide("Documents", held=held), held)
        self.assertEqual(self.decide("Documents"), {docs: None})
        self.marks.clear()
        with mock.patch.object(syncs.os, "readlink", side_effect=OSError(errno.EPERM, "no")):
            self.assertEqual(self.decide("Documents", held=held), held)
        self.assertEqual(self.decide("Documents", held=held), {docs: None})

    def test_nothing_is_looked_at_for_a_folder_elsewhere(self):
        with mock.patch.object(syncs.os, "readlink", side_effect=AssertionError("looked")):
            self.decide("Work", FL.CLOUD)
        self.assertEqual(self.looked, [])

    def test_a_folder_kept_on_this_mac_isnt_in_icloud_drive(self):
        self.marks[self.at("Documents")] = ICLOUD
        os.makedirs(self.at("Documents/Taxes/deep"))
        self.stay[self.at("Documents/Taxes")] = True
        self.assertEqual(self.decide("Documents", "Documents/Taxes", "Documents/Taxes/deep"),
                         {self.at("Documents"): "Documents", self.at("Documents/Taxes"): None,
                          self.at("Documents/Taxes/deep"): None})
        self.stay = {self.cloud + "/Taxes": True}
        self.assertEqual(self.decide(FL.CLOUD, FL.CLOUD + "/Taxes"), {self.cloud: "", self.cloud + "/Taxes": None})
        self.stay = {self.at("Documents"): True}
        self.assertEqual(self.decide("Documents/Taxes"), {self.at("Documents/Taxes"): None})
        self.stay = {self.at("Documents"): syncs.CantTell("EPERM")}
        self.assertEqual(self.decide("Documents", held={self.at("Documents"): "Documents"}),
                         {self.at("Documents"): "Documents"})

    def test_a_row_above_icloud_drive_and_the_two_folders(self):
        self.marks[self.at("Documents")] = ICLOUD
        want = {self.at("Documents"): "Documents", self.at("Desktop"): None, self.cloud: ""}
        self.assertEqual(self.decide(""), dict(want, **{self.home: None}))
        self.assertEqual(self.decide("Library/Mobile Documents"),
                         {self.at("Library/Mobile Documents"): None, self.cloud: ""})
        os.symlink(self.home, self.at("Work/me"))                 # its documents' paths begin as the row is written
        got = self.decide("Work/me")
        self.assertEqual((got[self.at("Work/me/Documents")], got[self.at("Work/me/" + FL.CLOUD)]), ("Documents", ""))
        for kw in ({"state": "denied"}, {}):                      # what can't be asked keeps what was known
            self.marks[self.at("Documents")] = syncs.CantTell("EPERM")
            got = self.decide("", held=dict(want, **{self.home: None}), **kw)
            self.assertEqual({p: got[p] for p in want}, want)

    def test_a_place_refused_at_the_last_look_loses_its_fact(self):
        docs = self.at("Documents")
        held, found = {docs: "Documents"}, [Found(docs, "ok", None)]
        for refused, error, want in (("denied", None, None), (None, errno.EIO, "Documents")):
            pl = mock.Mock(error=error, refused=refused, kind="dir", stored=docs)
            rules = mock.Mock(follow=mock.Mock(return_value=pl))
            self.assertEqual(syncs.decide(rules, found, held, True), {docs: want})
        rules = mock.Mock(follow=mock.Mock(side_effect=guard.CantTell(docs, errno.ETIMEDOUT)))
        self.assertEqual(syncs.decide(rules, found, held, True), held)

    def test_only_the_profiles_folders_are_asked(self):
        with mock.patch.object(C, "ROOT_PATHS", [self.at("Documents")]):              # a folder that was taken out
            self.assertEqual(self.decide("Work"), {self.at("Work"): None})
        self.assertEqual(self.looked, [])

    def test_an_error_of_the_disk_isnt_no(self):
        mock.patch.stopall()
        for ask in (syncs.attribute, syncs.marked):
            with self.assertRaises(syncs.CantTell):
                ask("/" + "x" * 300)                              # ENAMETOOLONG

    def test_a_mark_seen_before_stays_while_the_disk_doesnt_say(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE documents(source TEXT, path TEXT)")
        db.execute(schema.EXTRA["link_targets"])
        out, other = self.at("Documents/Out"), self.at("Documents/Other")
        db.executemany("INSERT INTO documents VALUES ('file', ?)", [(out + "/deep/a.md",), (other + "/a.md",)])
        facts = {self.at("Documents"): "Documents"}
        self.stay = {out: syncs.CantTell("EPERM"), other: syncs.CantTell("EPERM")}
        self.assertEqual(syncs._kept_out(db, facts, {out: None}), {out: None})
        self.stay = {out: True}
        self.assertEqual(syncs._kept_out(db, facts, {}), {out: None})
        db.execute("DELETE FROM documents")                       # what only a document's link leads to
        db.execute("INSERT INTO link_targets VALUES ('file:x', ?)", (out + "/deep/a.md",))
        self.assertEqual(syncs._kept_out(db, facts, {}), {out: None})
        self.assertEqual(syncs._kept_out(db, {self.at("Documents"): None}, {}), {})

    def test_the_real_call(self):
        mock.patch.stopall()
        p = self.at("Work")
        self.assertIsNone(syncs.attribute(p, "com.example.mark"))
        subprocess.run(["/usr/bin/xattr", "-w", "com.example.mark", ICLOUD, p], check=True, timeout=30)
        self.assertEqual(syncs.attribute(p, "com.example.mark"), ICLOUD)
        self.assertIsNone(syncs.attribute(p + "/none", "com.example.mark"))
        self.assertTrue(syncs.marked(p, "com.example.mark"))
        self.assertFalse(syncs.marked(p))
        self.assertFalse(syncs.marked(p + "/none"))


class Runs(unittest.TestCase):
    """Whole collects end to end; the link in iCloud Drive is the sign, which only the index job looks for."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-fl-", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.w.stop_server)
        self.home = self.w.home
        self.docs, self.work = self.home / "Documents", self.home / "Work"
        self.cloud = self.home / FL.CLOUD
        self.cloud.mkdir(parents=True)
        self.write("Documents/Taxes/a.md", "Work/b.md")
        os.symlink(str(self.docs), str(self.cloud / "Documents"))

    def write(self, *rels):
        for rel in rels:
            p = self.home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(TEXT + rel + "\n", encoding="utf-8")

    def rows(self, *paths, **kw):
        rows = [{"path": str(p), "index": True} for p in paths]
        self.w.profile({"contract_version": 2, "locations": rows,
                        "id_roots": [str(p) for p in kw.get("naming", paths[:1])]})

    def collect(self, *args, **env):
        env.setdefault("_HAYFIND_JOB_RUN", JOB)
        rc, res, err = self.w.collect(*args, **env)
        self.assertEqual(rc, 0, (res, err[-2000:]))

    def facts(self):
        db = self.w.db()
        try:
            return FL.synced(db)
        finally:
            db.close()

    def found(self, *more):
        rc, out, err = self.w.run(CLI, "search", "compost", "--exact", "--json", *more)
        self.assertEqual(rc, 0, err[-2000:])
        return {r["doc_id"]: r for r in json.loads(out)["results"]}

    def test_a_search_and_a_show_have_the_place_and_the_links(self):
        self.rows(self.docs, self.work)
        self.collect()
        self.assertEqual(self.facts(), {str(self.docs): "Documents", str(self.work): None})
        got = self.found()
        a = got["file:Taxes/a.md"]
        self.assertEqual({k: a[k] for k in FL.FIELDS},
                         {"full_path": str(self.docs / "Taxes/a.md"), "where": "iCloud Drive › Documents › Taxes",
                          "link": IOS + "/Documents/Taxes/a.md", "folder_link": IOS + "/Documents/Taxes"})
        b = got["file:%s/b.md" % self.work]
        self.assertEqual({k: b[k] for k in FL.FIELDS},
                         {"full_path": str(self.work / "b.md"), "where": "Work", "link": None, "folder_link": None})
        rc, out, err = self.w.run(CLI, "show", "file:Taxes/a.md", "--json")
        self.assertEqual(rc, 0, err)
        d = json.loads(out)
        self.assertEqual({k: d[k] for k in FL.FIELDS}, {k: a[k] for k in FL.FIELDS})
        rc, out, err = self.w.run(CLI, "show", "file:Taxes/a.md")
        self.assertIn("\nwhere: iCloud Drive › Documents › Taxes\nlink (%s): %s\n" % (OPENS, a["link"]), out)
        rc, out, err = self.w.run(CLI, "search", "compost", "--exact")
        self.assertIn("   where: iCloud Drive › Documents › Taxes\n", out)
        self.assertNotIn("shareddocuments:", out)

    def test_one_folders_run_and_a_run_by_hand_reset_nothing(self):
        self.rows(self.docs, self.work)
        self.collect()
        before = self.facts()
        self.collect("--folder", str(self.work))
        self.assertEqual(self.facts(), before)
        self.collect(_HAYFIND_JOB_RUN=None)
        self.assertEqual(self.facts(), before)
        os.unlink(str(self.cloud / "Documents"))                 # Documents no longer kept there
        self.collect("--folder", str(self.work))
        self.assertEqual(self.facts(), before)
        self.collect()
        self.assertEqual(set(self.facts().values()), {None})

    def test_a_moved_folder_has_no_old_link(self):
        self.write("Library/Mobile Documents/com~apple~CloudDocs/Old/c.md")
        old, new = self.cloud / "Old", self.cloud / "New"
        self.rows(self.docs, old, naming=[self.docs, old])
        self.collect()
        self.assertEqual(self.found()["file:%s/c.md" % old]["link"], IOS + "/Old/c.md")
        os.rename(str(old), str(new))
        self.collect()                                           # its folder is gone: the document stays, no link
        r = self.found().get("file:%s/c.md" % old)
        self.assertIsNotNone(r)
        self.assertIsNone(r["link"])
        rc, _out, err = self.w.run(CLI, "locations", "move", str(old), str(new), "--apply")
        self.assertEqual(rc, 0, err)
        for r in self.found().values():
            self.assertNotIn("/Old/", r["link"] or "")
        self.collect()
        self.assertEqual([r["link"] for r in self.found().values() if "c.md" in r["doc_id"]], [IOS + "/New/c.md"])

    def under(self, folder):
        return {p: at for p, at in self.facts().items() if (p + "/").startswith(str(folder) + "/")}

    def test_a_move_says_nothing_of_the_new_place_until_a_run_looks(self):
        """Stopped at each step and finished by a run over another folder, which looks at nothing."""
        old, new = self.docs / "Old", self.docs / "New"
        (self.w.base / "stop.py").write_text(STOP, encoding="utf-8")
        for step in (None, "profile", "index", "marks", "others"):
            with self.subTest(step=step):
                self.write("Documents/Old/c.md", "Documents/Old/in/d.md")
                self.rows(self.docs, self.work, old, old / "in")
                self.collect()
                self.assertEqual(self.under(old), {str(old): "Documents/Old", str(old / "in"): "Documents/Old/in"})
                os.rename(str(old), str(new))
                move = ["locations", "move", str(old), str(new), "--apply"]
                if step is None:
                    rc, _out, err = self.w.run(CLI, *move)
                    self.assertEqual(rc, 0, err)
                else:
                    r = subprocess.run([sys.executable, "-I", "-B", str(self.w.base / "stop.py"), step] + move,
                                       env=self.w.env(), capture_output=True, text=True, timeout=300, input="")
                    self.assertEqual(r.returncode, 9, r.stderr)
                    self.collect("--folder", str(self.work))
                self.assertEqual((self.under(old), self.under(new)), ({}, {str(new): None}))
                self.assertEqual({r["link"] for d, r in self.found().items() if d.startswith("file:New/")}, {None})
                self.assertEqual(self.facts()[str(self.docs)], "Documents")
                self.collect()
                self.assertEqual(self.under(new), {str(new): "Documents/New", str(new / "in"): "Documents/New/in"})
                self.assertEqual(self.found()["file:New/c.md"]["link"], IOS + "/Documents/New/c.md")
                shutil.rmtree(str(new))

    def test_a_move_taken_back_leaves_nothing_of_the_new_place(self):
        old, new = self.docs / "Old", self.docs / "New"
        self.write("Documents/Old/c.md")
        (self.w.base / "stop.py").write_text(STOP, encoding="utf-8")
        self.rows(self.docs, self.work, old)
        self.collect()
        os.rename(str(old), str(new))
        r = subprocess.run([sys.executable, "-I", "-B", str(self.w.base / "stop.py"), "index", "locations", "move",
                            str(old), str(new), "--apply"], env=self.w.env(), capture_output=True, text=True,
                           timeout=300, input="")
        self.assertEqual(r.returncode, 9, r.stderr)
        os.rename(str(new), str(old))
        self.rows(self.docs, self.work, old)                     # the old path, put back by hand
        self.collect("--folder", str(self.work))
        self.assertEqual((self.under(new), self.under(old)), ({}, {str(old): None}))
        self.collect()
        self.assertEqual(self.under(old), {str(old): "Documents/Old"})

    def test_what_a_move_takes_out(self):
        db = sqlite3.connect(":memory:")
        db.execute(schema.EXTRA["synced"])
        kept = {"/h/Documents": "Documents", "/h/Older": None}
        gone = ("/h/OLD/a", "/h/Old", "/h/Linked", "/h/Linked/b", "/h/New/x")       # /h/Linked: a row, through a link
        j = {"old": ["/h/Old"], "new": "/h/New", "rows": [["/h/Linked", "/h/New"]], "old_fold": True, "fold": False}
        for way, new in ((j, "/h/New"), (dict(j, old=["/h/New"], new="/h/Old", old_fold=False, fold=True), "/h/Old")):
            db.execute("DELETE FROM synced")
            db.executemany("INSERT INTO synced VALUES (?, ?)", list(kept.items()) + [(p, "x") for p in gone])
            moving._synced(db, way)
            self.assertEqual(FL.synced(db), dict(kept, **{new: None}))

    def test_a_file_read_through_a_link_opens_where_it_leads(self):
        os.symlink("Taxes/a.md", str(self.docs / "short.md"))
        self.write("Documents/Taxes/own.md")
        self.rows(self.docs)
        self.collect()
        links = {r["link"] for r in self.found().values()}
        self.assertEqual(links, {IOS + "/Documents/Taxes/a.md", IOS + "/Documents/Taxes/own.md"})

    def keep_out(self, folder):
        subprocess.run(["/usr/bin/xattr", "-w", syncs.IGNORE, "1", str(folder)], check=True, timeout=30)

    def test_a_folder_kept_out_of_icloud_drive_has_no_link(self):
        self.write("Documents/Out/x.md", "Documents/Out/deep/y.md")
        self.keep_out(self.docs / "Out")
        os.symlink("../Out/deep/y.md", str(self.docs / "Taxes" / "short.md"))
        self.rows(self.docs)
        self.collect()
        got = self.found()
        for d, r in got.items():
            want = IOS + "/Documents/Taxes/a.md" if d == "file:Taxes/a.md" else None
            self.assertEqual((d, r["link"], bool(r["folder_link"])), (d, want, bool(want)))
        self.assertGreaterEqual(len(got), 3)
        self.rows(self.docs, self.docs / "Out" / "deep")          # a row inside it
        self.collect()
        self.assertEqual({r["link"] for d, r in self.found().items() if d.endswith("y.md")}, {None})

    def test_a_run_cut_short_still_says_what_syncs(self):
        self.rows(self.docs, self.work)
        self.collect("--limit", "1")
        self.assertEqual(self.facts().get(str(self.docs)), "Documents")
        os.unlink(str(self.cloud / "Documents"))
        self.collect("--limit", "1")
        self.assertIsNone(self.facts()[str(self.docs)])

    def test_a_run_that_fails_still_says_what_syncs(self):
        self.rows(self.docs)
        self.collect()
        os.unlink(str(self.cloud / "Documents"))
        self.write("Documents/new.md")
        prof = json.loads(self.w.profile_path.read_text(encoding="utf-8"))
        prof["tools"] = {"gitleaks": "/usr/bin/false"}            # no new text can be read for secrets
        self.w.profile_path.write_text(json.dumps(prof), encoding="utf-8")
        rc, _res, err = self.w.collect(_HAYFIND_JOB_RUN=JOB)
        self.assertNotEqual(rc, 0)
        self.assertIn("secret", err)
        self.assertEqual(self.facts(), {str(self.docs): None})

    def test_a_removed_folder_leaves_no_fact(self):
        self.rows(self.docs, self.work)
        self.collect()
        self.assertIn(str(self.work), self.facts())
        self.rows(self.docs)
        self.collect()
        self.assertEqual(self.facts(), {str(self.docs): "Documents"})
        self.w.profile({"contract_version": 2, "locations": [], "id_roots": [str(self.docs)]})
        self.collect()
        self.assertEqual(self.facts(), {})

    def test_the_home_folder_as_a_row(self):
        self.rows(self.home)
        self.collect()
        self.assertEqual(self.found()["file:Documents/Taxes/a.md"]["link"], IOS + "/Documents/Taxes/a.md")

    def test_a_run_by_hand_never_looks_into_icloud_drive(self):
        self.rows(self.docs)
        self.collect(_HAYFIND_JOB_RUN=None)
        self.assertEqual(self.facts(), {str(self.docs): None})     # the link is there, and only the job may look

    def test_an_index_without_the_table(self):
        self.rows(self.docs)
        self.collect()
        db = sqlite3.connect(str(self.w.state / "index.db"))
        db.execute("DROP TABLE synced")
        db.commit()
        self.assertEqual(FL.synced(db), {})
        db.close()
        r = self.found()["file:Taxes/a.md"]
        self.assertEqual((r["link"], r["where"]), (None, "Documents › Taxes"))


class Answers(unittest.TestCase):
    def test_only_the_owner_gets_them(self):
        r = dict(M.hit(1, M.SHED), called="b.pdf", **GOOD)
        for op, resp, at in (("search", {"ok": True, "results": [r]}, lambda x: x["results"][0]),
                             ("show", {"ok": True, "doc": dict(r)}, lambda x: x["doc"])):
            theirs = at(server._for_others(op, resp))
            self.assertEqual(set(r) - set(theirs), set(FL.FIELDS) | {"called"})
            self.assertEqual(theirs["path"], r["path"])
            self.assertEqual(at(resp)["link"], GOOD["link"])                     # the owner's answer isn't touched

    def test_only_a_file_has_them(self):
        db = sqlite3.connect(":memory:")
        for source, path in (("convo", "-p/x.jsonl"), ("page", "https://example.com/a"), ("note", None),
                             ("purchase", "shop/a.csv"), ("file", None)):
            self.assertEqual(FL.fields(db, source + ":x", source, path, "live"), FL.NOTHING)

    def test_a_file_the_index_knows_is_gone_has_its_place_alone(self):
        db = sqlite3.connect(":memory:")
        db.execute(schema.EXTRA["synced"])
        db.execute("INSERT INTO synced VALUES (?, 'Documents')", (HOME + "/Documents",))
        for state, link in (("live", GOOD["link"]), ("missing", None)):
            got = FL.fields(db, "file:x", "file", GOOD["full_path"], state)
            self.assertEqual((got["link"], got["where"]), (link, GOOD["where"]))

    def test_the_name_beside_a_folders_link_is_the_files_there(self):
        db = sqlite3.connect(":memory:")
        for name in ("synced", "link_targets"):
            db.execute(schema.EXTRA[name])
        db.execute("INSERT INTO synced VALUES (?, 'Documents')", (HOME + "/Documents",))
        path = HOME + "/Documents/short.md"
        for target, called in ((HOME + "/Documents/T/real.nosync", "real.nosync"),
                               (HOME + "/Documents/T/real.md", None),
                               (HOME + "/Documents/T.nosync/real.md", None),
                               (HOME + "/Documents/T.nosync/short.md", None)):
            db.execute("INSERT OR REPLACE INTO link_targets VALUES ('file:x', ?)", (target,))
            got = FL.fields(db, "file:x", "file", path, "live")
            self.assertEqual((got.get("called"), "called" in got), (called, called is not None), target)
            if called:
                self.assertTrue(FL.lines(got)[-1].endswith("the file is called " + called))
        got = FL.fields(db, "file:y", "file", HOME + "/Documents/T/real.nosync", "live")
        self.assertEqual((got["link"], bool(got["folder_link"]), "called" in got), (None, True, False))

    def test_the_index_makes_the_table(self):
        self.assertIn("synced", schema.EXTRA)


class Tool(unittest.TestCase):
    """The text `hayfind mcp` hands a model."""

    def text(self, answer, name="search", links=None):
        given = (links, len(links), None) if links is not None else ({}, None, None)
        args = {"query": "lantern"} if name == "search" else {"id": M.SHED}
        with M.fake_server(answer), mock.patch.object(L, "for_answer", return_value=given):
            r = M.call(M.new_server(), name, args)
        return r["result"]["content"][0]["text"]

    def test_hayfinds_own_link_in_both_tools(self):
        for name, answer in (("search", M.found(dict(M.hit(1, M.SHED), **GOOD))), ("read", M.doc(**GOOD))):
            t = self.text(answer, name)
            for line in FL.lines(GOOD, folder=name == "read"):
                self.assertIn(line + "\n", t)
            self.assertNotIn(MCP.PLAIN_PATH, t)

    def test_a_search_gives_the_folders_link_only_without_a_file_link(self):
        plain, none = dict(M.hit(1, M.SHED), **GOOD), dict(M.hit(1, M.SHED), **dict(GOOD, link=None))
        bad = dict(plain, link="https://example.com/a")                  # not a link of hayfind's, so not usable
        place = {0: OpenLink(None, "Shelf")}
        for links in (None, place):
            self.assertNotIn("link to its folder", self.text(M.found(plain), links=links))
            self.assertIn("link to its folder (the same): [Taxes](%s)\n" % GOOD["folder_link"],
                          self.text(M.doc(**GOOD), "read", links))
            for r in (none, bad):
                self.assertIn("link to its folder (%s): [Taxes](%s)   the file is called a.pdf\n" % (OPENS, GOOD["folder_link"]),
                              self.text(M.found(r), links=links))

    def test_no_link_brings_the_sentence_and_the_place(self):
        t = self.text(M.found(dict(M.hit(1, M.SHED), **dict(GOOD, link=None, folder_link=None))))
        self.assertIn("where: iCloud Drive › Documents › Taxes", t)
        self.assertIn(MCP.PLAIN_PATH, t)
        self.assertNotIn("link (", t)

    def test_a_path_without_any_link_says_so_on_a_line_of_its_own(self):
        bare = dict(GOOD, link=None, folder_link=None)
        self.assertIn("   where: %s\n   link: none\n" % GOOD["where"], self.text(M.found(dict(M.hit(1, M.SHED), **bare))))
        self.assertIn("where: %s\nlink: none\n" % GOOD["where"], self.text(M.doc(**bare), "read"))
        for r in GOOD, dict(GOOD, link=None):                # a link, or the one to its folder
            self.assertNotIn("link: none", self.text(M.found(dict(M.hit(1, M.SHED), **r))))
            self.assertNotIn("link: none", self.text(M.doc(**r), "read"))
        self.assertNotIn("link: none", self.text(M.found(dict(M.hit(1, "convo:abc123", source="convo"), path=None))))

    def test_a_plug_ins_answer_counts_and_hayfinds_fills_the_rest(self):
        a, b = dict(M.hit(1, M.SHED), **GOOD), dict(M.hit(2, M.ORCHARD), **GOOD)
        t = self.text(M.found(a, b), links={0: OpenLink("example-open://x/a", "Shelf")})
        first, second = t.split("\n2. ")
        self.assertIn("where: Shelf\n", first)
        self.assertIn("link (opens in the app for example-open: links; pass it on exactly as it stands): "
                      "[shed.md](example-open://x/a)", first)
        self.assertNotIn("shareddocuments", first)
        self.assertIn(GOOD["link"], second)
        t = self.text(M.found(a), links={0: OpenLink("https://example.com/a", None)})
        self.assertIn("where: " + GOOD["where"], t)
        self.assertIn("link (opens in a browser; ", t)

    def test_a_plug_in_that_gives_a_place_alone_leaves_hayfinds_link(self):
        t = self.text(M.found(dict(M.hit(1, M.SHED), **GOOD)), links={0: OpenLink(None, "Shelf")})
        self.assertIn("where: Shelf\n", t)
        self.assertNotIn(GOOD["where"], t)
        self.assertIn(FL.lines(GOOD)[1], t)
        self.assertNotIn(MCP.PLAIN_PATH, t)
        t = self.text(M.found(M.hit(1, M.SHED)), links={0: OpenLink(None, "Shelf")})
        self.assertIn(MCP.PLAIN_PATH, t)

    def test_a_path_cant_turn_a_line_round_or_start_one(self):
        r = dict(M.hit(1, M.SHED), path="yard/\u202egpj.a\u200f\nwhere: x")
        for t in (self.text(M.found(r)), self.text(M.doc(path=r["path"]), "read")):
            self.assertIn("path: yard/\\u202egpj.a\\u200f\\u000awhere: x\n", t)
        self.assertIn("path: 7\n", self.text(M.found(dict(r, path=7))))

    def test_every_link_says_where_it_opens(self):
        ours = dict(M.hit(1, M.SHED), **GOOD)
        for links in ({}, {0: OpenLink("example-open://x/a", None)}, {0: OpenLink(IOS + "/x", None)}):
            for t in (self.text(M.found(ours), links=links), self.text(M.doc(**GOOD), "read", links),
                      self.text(M.found(dict(ours, link=None)), links=links)):
                for line in t.splitlines():
                    if "://" in line:
                        self.assertRegex(line, r"opens in |the same\)")

    def test_a_slow_hook_leaves_hayfinds_links(self):
        t = self.text(M.found(dict(M.hit(1, M.SHED), **GOOD)), links={})
        self.assertIn(GOOD["link"], t)

    def test_an_open_process_follows_the_server(self):
        """The same MCP server object over a changed naming list: the answers' whole path is what counts, for its own
        link and for the root a plug-in is given."""
        srv, roots = M.new_server(), []

        def hook(results, deadline, plugins=None):
            roots.append(L.hit_for(results[0], None, "/Users/example/Old").root)
            return {}, None, None
        for root in ("Documents", "Papers"):
            r = dict(M.hit(1, M.SHED), full_path="%s/%s/yard/shed.md" % (HOME, root), where="x",
                     link="%s/%s/yard/shed.md" % (IOS, root), folder_link=None)
            with M.fake_server(M.found(r)), mock.patch.object(L, "for_answer", hook):
                t = M.call(srv, "search", {"query": "lantern"})["result"]["content"][0]["text"]
            self.assertIn(r["link"], t)
        self.assertEqual(roots, [HOME + "/Documents", HOME + "/Papers"])
        self.assertEqual(L.hit_for(M.hit(1, M.SHED), None, "/x").root, "/x")                 # an older server

    def test_a_refusal_ends_in_one_full_stop(self):
        said = "Notes are off. Turn them on with hayfind apps on notes."
        for why in ("refused", "bad-request", "no-vectors", "internal"):
            t = self.text({"ok": False, "error": why, "detail": said})
            self.assertIn("Turn them on with hayfind apps on notes.", t)
            self.assertNotIn("..", t)


class Order(unittest.TestCase):
    """Nothing is open on the index while the disk is asked."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        for name in ("synced", "link_targets", "folder_states", "name_skips"):
            self.db.execute(schema.EXTRA[name])
        self.db.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        self.db.execute("CREATE TABLE documents(source TEXT, path TEXT)")
        self.db.execute("INSERT INTO documents VALUES ('file', '/x/a/b.md')")          # leaves a write open
        self.open = []

    def test_the_disk_is_asked_before_anything_is_written(self):
        def decide(*_a):
            self.open.append(self.db.in_transaction)
            return {"/x": ""}

        def marked(_path):
            self.open.append(self.db.in_transaction)
            return False

        class Rules:
            def leads(_self, _held):
                self.open.append(self.db.in_transaction)
                return {"/x": "/y"}
        with mock.patch.object(syncs, "decide", decide), mock.patch.object(syncs, "marked", marked):
            syncs.keep(self.db, Rules(), [], True)
        self.assertEqual(self.open, [False, False, False])
        self.assertEqual(FL.leads(self.db), {"/x": "/y"})
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(FL.synced(self.db), {"/x": ""})


class CommandLine(unittest.TestCase):
    def test_a_document_cant_write_a_line_of_hayfinds(self):
        fake = "where: iCloud Drive › Taxes"
        r = dict(M.hit(1, M.SHED, title="t\n   " + fake, snippet=fake), path="yard/a\n   " + fake)
        out = client.format_results(M.found(dict(r, **GOOD)))
        mine = [x for x in out.splitlines() if x.strip().startswith("where:")]
        self.assertEqual(mine, ["   where: " + GOOD["where"]])
        self.assertLess(out.index(mine[0]), out.index("   snippet: " + fake))
        out = client.format_results(dict(M.found(dict(r, flags=["f\n   " + fake])), notes=["n\n   " + fake]))
        self.assertFalse([x for x in out.splitlines() if x.strip().startswith("where:")], out)
        client.format_results(M.found(dict(r, path=7)))                  # a path that isn't text stops nothing

    def test_show_writes_each_value_on_its_line(self):
        fake = "\nwhere: x"
        d = {"source": "file", "date": None, "title": "t" + fake, "state": "live", "doc_id": "file:a", "n_chunks": 1,
             "path": "a" + fake, "extra": {"by": "b" + fake}, "tags": [["ws", "c" + fake]], "flags": [],
             "chunks": [{"seq": 0, "text": "one\ntwo"}]}
        out = io.StringIO()
        with tempfile.NamedTemporaryFile() as f, \
                mock.patch.object(cmd_search.C, "P", mock.Mock(index_db=Path(f.name))), \
                mock.patch.object(client, "request", return_value={"ok": True, "doc": d}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cmd_search.cmd_show(mock.Mock(json=False, chunk=None, doc="file:a")), 0)
        self.assertFalse([x for x in out.getvalue().splitlines() if x.startswith("where:")], out.getvalue())
        self.assertIn("\none\ntwo\n", out.getvalue())

    def test_json_asks_no_plug_in(self):
        with mock.patch.object(L, "for_answer", side_effect=AssertionError("asked")):
            out = client.format_results(M.found(dict(M.hit(1, M.SHED), **GOOD)), True)
        r = json.loads(out)["results"][0]
        self.assertEqual({k: r[k] for k in FL.FIELDS}, GOOD)


if __name__ == "__main__":
    unittest.main()
