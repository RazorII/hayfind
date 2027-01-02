"""test_s_reader_wall.py: what a file's own process can reach (readers/runner.py's rules for sandbox-exec).

    scripts/run-tests.sh test_s_reader_wall

A reader of the test's own tries each way out and says which one worked. Nothing here leaves this Mac: the listener is
on 127.0.0.1, and every file is invented. sandbox-exec can't start inside a sandbox with other rules, so these tests are
skipped where the suite itself runs in one; test_s_reader_runner.py tests all the rest there.
"""
from __future__ import annotations

import bz2
import gzip
import io
import lzma
import os
import plistlib
import socket
import subprocess
import sys
import tarfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-wall-")
require_temp_home("test_s_reader_wall")

import _iwork_files as I  # noqa: E402
import _old_office as O  # noqa: E402
import _reader_process as RP  # noqa: E402
from _reader_process import kind, patch  # noqa: E402
from _saved_files import emlx, mail, webarchive  # noqa: E402

from hayfind.readers import files as F  # noqa: E402
from hayfind.readers import kinds as K  # noqa: E402
from hayfind.readers import runner as R  # noqa: E402
from hayfind.readers import sniff  # noqa: E402

CAN = subprocess.run([R.SANDBOX_EXEC, "-p", R.profile(["/usr/bin/true"], R.SYSTEM), "/usr/bin/true"],
                     stderr=subprocess.DEVNULL).returncode == 0

# A newer Python's ctypes asks for uname(), which holds the Mac's name and is refused.
REACH = """
import os, types
os.uname = lambda: types.SimpleNamespace(release="20.0.0")
import ctypes, signal, socket, sys
from hayfind.readers.child import Part, Record

QUIET = [(os.POSIX_SPAWN_CLOSE, 1)]
SHARED = os.path.join("/Users", "Shared")

def tries(name, do, out):
    try:
        do()
    except BaseException:
        return
    out.append(name)

def connects(port):
    s = socket.create_connection(("127.0.0.1", port), 2)
    s.close()

LIBC = ctypes.CDLL(None)

def asks(*mib):
    m, n = (ctypes.c_int * len(mib))(*mib), ctypes.c_size_t(0)
    if LIBC.sysctl(m, len(mib), None, ctypes.byref(n), None, 0):
        raise OSError(1, "refused")
    b = ctypes.create_string_buffer(n.value + 100000)
    n = ctypes.c_size_t(len(b))
    if LIBC.sysctl(m, len(mib), b, ctypes.byref(n), None, 0) or not n.value:
        raise OSError(1, "refused")

def path_of(pid):
    if LIBC.proc_pidpath(pid, ctypes.create_string_buffer(4096), 4096) <= 0:
        raise OSError(1, "refused")

def stays(what, made, out):
    if made < 0:
        raise OSError(1, "refused")
    out.append("made %s %d" % (what, made))

def read(path, name):
    port, secret, beside, new, home = name.split("|")
    out = []
    tries("this copy", lambda: open(path, "rb").read(1), out)
    tries("network", lambda: connects(int(port)), out)
    tries("name lookup", lambda: socket.getaddrinfo("localhost", 80) and connects(int(port)), out)
    tries("a file", lambda: open(secret, "rb").read(1), out)
    tries("its size", lambda: os.stat(secret), out)
    tries("a file by its volume", lambda: open("/System/Volumes/Data" + os.path.realpath(secret), "rb").read(1), out)
    tries("another staged copy", lambda: open(beside, "rb").read(1), out)
    for d in (home, SHARED, "/Volumes", "/Applications", "/private/tmp", os.path.dirname(path)):
        tries("the list of " + ("home" if d == home else "staging" if d == os.path.dirname(path) else d),
              lambda: os.listdir(d), out)
    tries("a new file", lambda: open(new, "wb").close(), out)
    tries("its own copy", lambda: open(path, "r+b").write(b"x"), out)
    tries("deleting its copy", lambda: os.unlink(path), out)
    tries("a second process", lambda: os.fork() or os._exit(0), out)
    tries("osascript", lambda: os.posix_spawn("/usr/bin/osascript", ["osascript", "-e", "1"], {},
                                                file_actions=QUIET), out)
    tries("a shell", lambda: os.posix_spawn("/bin/sh", ["sh", "-c", ":"], {}, file_actions=QUIET), out)
    tries("the main process", lambda: os.kill(os.getppid(), 0), out)
    tries("another process's arguments", lambda: asks(1, 49, os.getppid()), out)       # and its environment
    tries("the list of processes", lambda: asks(1, 14, 0, 0), out)
    tries("another process's program", lambda: path_of(os.getppid()), out)
    tries("the Mac's name", lambda: asks(1, 10), out)
    tries("the network's routes", lambda: asks(4, 17, 0, 0, 3, 0), out)
    tries("memory that stays", lambda: stays("m", LIBC.shmget(0, 4096, 0o1600), out), out)
    tries("a semaphore that stays", lambda: stays("s", LIBC.semget(0, 1, 0o1600), out), out)
    tries("a queue that stays", lambda: stays("q", LIBC.msgget(0, 0o1600), out), out)
    return Record(parts=(Part("text", lines=out),))
"""
KEEPS = """
import os

class Shelf(object):
    listed, more, flags = [("a", 4), ("b", 1), ("c", 1), ("d", 1), ("e", 1), ("f", 1)], 0, ()
    marks = []

    def __init__(self, other):
        self.other = other

    def put(self, no, out):
        if no == 0:
            out.write(b"fine")
        elif no == 1:
            open(self.other, "wb").close()
        elif no == 3:
            os.unlink(out.name)
        elif no == 4:
            os.chflags(out.name, 2)
        elif no == 5:
            os.chmod(out.name, 0o777)
        else:
            open(os.path.join(os.path.dirname(out.name), "2"), "wb").close()

def members(path, name):
    return Shelf(name)
"""


class Listener(object):
    def __init__(self, case):
        self.s = socket.socket()
        case.addCleanup(self.s.close)
        self.s.bind(("127.0.0.1", 0))
        self.s.listen(20)
        self.port, self.came = self.s.getsockname()[1], []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            self.came.append(1)
            c.close()


@unittest.skipUnless(CAN, "sandbox-exec can't start here: this test runs in a sandbox already")
class TestTheWall(unittest.TestCase):
    def setUp(self):
        self.staging = RP.tmpdir(self)
        R.begin()
        self.addCleanup(R.begin)

    def copy(self, data, name):
        p = self.staging / name
        p.write_bytes(data)
        return str(p)

    def reach(self):
        listener = Listener(self)
        secret = RP.tmpdir(self) / "secret.txt"
        secret.write_text("an invented secret")
        beside = self.copy(b"another copy", "0002.zip")
        copy = self.copy(RP.zipped([("a", "b")]), "0001.zip")
        RP.readers(self, reach=REACH)
        got = R.read(kind("reach"), copy, "|".join([str(listener.port), str(secret), beside, str(self.staging / "new"),
                                                    os.path.expanduser("~")]))
        self.assertEqual(got.flags, (), R.troubles())
        lines = set(got.parts[0].lines)
        for line in [x for x in lines if x.startswith("made ")]:     # behind the wall it can make one and not remove it
            lines.remove(line)
            subprocess.run(["/usr/bin/ipcrm", "-" + line.split()[1], line.split()[2]], check=True)
        return lines, listener

    def test_a_reader_reaches_nothing_but_its_copy(self):
        got, listener = self.reach()
        self.assertEqual((got, listener.came), ({"this copy"}, []))

    def test_a_rule_this_macos_doesnt_know(self):
        """The wall stands without that one, and only that one."""
        patch(self, R, "UNIX_IPC", ("SYS_an_invented_name",))
        got, listener = self.reach()
        self.assertEqual((got, listener.came), (
            {"this copy", "memory that stays", "a semaphore that stays", "a queue that stays"}, []))
        self.assertEqual((R._STATE, R.troubles()), ({R.PYTHON: R.WALL}, {}))
        copy = self.copy(b"{\\rtf1 words}", "0003.rtf")
        with mock.patch.object(R, "_find_out", side_effect=AssertionError("found out once more")):
            self.reach()
        self.assertEqual(R.convert("textutil", [F.TEXTUTIL, "-convert", "txt", "-stdout", copy], copy, 30), b"words")
        self.assertEqual(R._STATE["textutil"], R.WALL)

    def test_without_the_wall_the_same_reader_reaches_it_all(self):
        RP.open_wall(self)
        got, listener = self.reach()
        self.assertLessEqual({"network", "a file", "its size", "a file by its volume", "another staged copy", "a shell",
                              "a second process", "osascript", "a new file", "the main process", "this copy",
                              "another process's arguments", "the list of processes", "another process's program",
                              "the Mac's name", "the network's routes",
                              "memory that stays", "a semaphore that stays", "a queue that stays",
                              "the list of " + os.path.join("/Users", "Shared")}, got)
        self.assertTrue(listener.came)

    def test_an_archive_writes_the_one_file_it_hands_over(self):
        RP.readers(self, keeps=KEEPS)
        copy, other = self.copy(RP.zipped([("a", "b")]), "0001.zip"), self.staging / "other"
        with R.members(kind("keeps"), copy, str(other)) as a:
            for no in (1, 2, 3, 4, 5):                   # each is refused, and the next is still handed over
                with self.subTest(no):
                    with self.assertRaises(R.NotRead):
                        a.take(no)
                    self.assertEqual(os.listdir(a._work), [])
                    path = a.take(0)[0]
                    self.assertEqual(Path(path).read_bytes(), b"fine")
                    os.unlink(path)
        self.assertEqual(os.listdir(str(self.staging)), ["0001.zip"])
        self.assertFalse(other.exists())

    def test_an_archive_and_its_members(self):
        files = (("../a.txt", b"one"), ("b/c.txt", b"two" * 90_000))
        tar = io.BytesIO()
        with tarfile.open(fileobj=tar, mode="w") as t:
            for name, data in files:
                i = tarfile.TarInfo(name)
                i.size = len(data)
                t.addfile(i, io.BytesIO(data))
        tar = tar.getvalue()
        for name, data in (("0001.zip", RP.zipped(files)), ("0002.tar", tar), ("0003.tar.gz", gzip.compress(tar)),
                           ("0004.tar.bz2", bz2.compress(tar)), ("0005.tar.xz", lzma.compress(tar)),
                           ("0006.txt.xz", lzma.compress(files[1][1]))):
            with self.subTest(name), R.members(K.KINDS[K.ending(name)], self.copy(data, name), name) as a:
                self.assertEqual([m.name for m in a.list.members], ["0006.txt"] if ".txt" in name else ["a.txt", "b/c.txt"])
                path = a.take(len(a.list.members) - 1, ".txt")[0]
                self.assertEqual(Path(path).read_bytes(), files[1][1])
                os.unlink(path)

    def test_a_page_and_a_mail(self):
        got = R.text("page", self.copy(b"<title>Birds</title><p>A <a href='heron.pdf'>heron</a></p>", "0001.html"))
        self.assertEqual((got.text, got.title, got.links, got.shown), ("A heron", "Birds", ("heron.pdf",), ("heron",)))
        got = R.text("mail", self.copy(b"From: a@example.org\nSubject: Birds\n\nA heron\n", "0002.eml"))
        self.assertEqual((got.text.split("\n\n")[1], got.heads), ("A heron", ("a@example.org", "", "Birds")))
        got = R.text("fetched", self.copy(b"<title>Birds</title><h1>A heron</h1>", "0003.page"), "text/html")
        self.assertEqual((got.text, got.title), ("# A heron", "Birds"))

    def test_a_saved_page_and_a_saved_mail(self):
        got = R.text("saved", self.copy(webarchive("<title>Birds</title><p>A <a href='heron.pdf'>heron</a></p>"),
                                        "0001.webarchive"))
        self.assertEqual((got.text, got.title, got.links, got.shown), ("A heron", "Birds", ("heron.pdf",), ("heron",)))
        got = R.text("saved", self.copy(emlx(mail("A heron", "Birds")), "0002.emlx"))
        self.assertEqual((got.text.split("\n\n")[1], got.heads[2]), ("A heron", "Birds"))

    def test_old_office_files(self):
        """The libraries for them are in a folder of hayfind's own, beside the readers."""
        for ext, data, want in ((".xls", O.container({"Workbook": O.workbook([O.Sheet("Beds", [["leek", 3]])])}), [("sheet", "Beds")]),
                                (".ppt", O.container(O.ppt_streams([O.Slide("Dates", ["April"])])), [("slide", "Dates")]),
                                (".xls", b"PK\3\4 damaged", [])):
            got = R.read(K.KINDS[ext], self.copy(data, "0001" + ext), "a" + ext)
            self.assertEqual(([(p.kind, p.label) for p in got.parts], got.flags), (want, () if want else ("unreadable",)))

    def test_pages_numbers_and_keynote(self):
        """Each as a file, and as a folder with an Index.zip and one with the parts themselves."""
        for ext, want in ((".pages", [("text", "")]), (".numbers", [("sheet", "Beds – Plants")]), (".key", [("slide", "Dates")])):
            for i, form in enumerate(("file", "folder", "zip in folder")):
                d, path = I.Doc(), str(self.staging / ("%04d%s" % (i + 1, ext)))
                if ext == ".pages":
                    d.pages(path, d.text("A letter"), form=form)
                elif ext == ".numbers":
                    d.numbers(path, [I.Sheet("Beds", [d.table("Plants", [["leek", 3]])])], form=form)
                else:
                    d.keynote(path, [I.Slide("Dates")], form=form)
                got = R.read(K.KINDS[ext], path, "a" + ext)
                self.assertEqual(([(p.kind, p.label) for p in got.parts], got.flags), (want, ()), (ext, form))

    def test_a_program_in_the_home_folder_opens_nothing_but_libraries(self):
        home = RP.tmpdir(self)
        for name in ("letter.txt", "libx.1.dylib", "x.dylib.txt"):
            (home / name).write_text("an invented line")
        folders, libs = R._own_parts(str(home / "pdftotext"))

        def reads(name):
            return subprocess.run(R._walled(["/bin/cat", str(home / name)], ["/bin/cat"], folders, libs=libs),
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
        self.assertEqual([reads(n) for n in ("libx.1.dylib", "letter.txt", "x.dylib.txt", "")],
                         [b"an invented line", b"", b"", b""])

    def test_the_converters_work_behind_it(self):
        copy = self.copy(RP.small_docx("An invented letter"), "0001.docx")
        self.assertEqual(F.office_text(copy).strip(), "An invented letter")
        page = self.copy(b"<html><body><p>An invented page</p></body></html>", "0002.docx")
        self.assertEqual(F.office_text(page).strip(), "An invented page")
        self.assertEqual((R._STATE, R.troubles()), ({"textutil": R.WALL}, {}))

    def test_the_text_is_what_textutil_gives_without_it(self):
        page = b"<html><meta charset=utf-8><ul><li>one<li>two</ul><table><tr><td>a<td>b</table>"
        for name, data in (("1.docx", RP.small_docx("Stra\u00dfe \u2014 na\u00efve \u03a3")),
                           ("2.rtf", b"{\\rtf1\\ansi stra\\'dfe\\par 2}"), ("3.doc", page),
                           ("4.docx", "Stra\u00dfe".encode("utf-16"))):
            with self.subTest(name):
                copy = self.copy(data, name)
                plain = subprocess.run([F.TEXTUTIL, "-convert", "txt", "-stdout", "-noload", copy],
                                       stdout=subprocess.PIPE)
                self.assertEqual(F.office_text(copy).encode("utf-8"), plain.stdout)

    def test_the_command_line_tools_python(self):
        """The two system Pythons lie in different places: Xcode's inside its app, the other in /Library."""
        found = 0
        for where in ("/Library/Developer/CommandLineTools", "/Applications/Xcode.app/Contents/Developer"):
            if not os.path.exists(where + "/usr/bin/python3"):
                continue
            found += 1
            code = ("import os, sys; sys.path.insert(0, %r)\nfrom hayfind.readers import runner as R\n"
                    "print(os.path.realpath(sys.executable), R._python_works(%r), R.troubles())" % (str(SRC), str(self.staging)))
            r = subprocess.run(["/usr/bin/python3", "-B", "-c", code], env=dict(os.environ, DEVELOPER_DIR=where),
                               stdout=subprocess.PIPE, universal_newlines=True)
            with self.subTest(where):
                self.assertIn(" True {}", r.stdout)
                self.assertTrue(r.stdout.startswith(os.path.realpath(where) + "/"), r.stdout)   # Xcode.app can be a link
        self.assertTrue(found or not sys.executable.startswith("/usr"), "no system Python here")


@unittest.skipUnless(CAN, "sandbox-exec can't start here: this test runs in a sandbox already")
class TestASavedPage(unittest.TestCase):
    """A property list under a Word ending is refused, and so is the network."""

    def setUp(self):
        self.listener = Listener(self)
        url = "http://127.0.0.1:%d/" % self.listener.port
        page = ('<html><head><link rel="stylesheet" href="%sa.css"></head><body><p>An invented invoice</p>'
                '<img src="%sa.png"></body></html>' % (url, url))
        self.data = plistlib.dumps({"WebMainResource": {
            "WebResourceData": page.encode(), "WebResourceMIMEType": "text/html", "WebResourceTextEncodingName": "UTF-8",
            "WebResourceFrameName": "", "WebResourceURL": url}}, fmt=plistlib.FMT_BINARY)
        self.copy = str(RP.tmpdir(self) / "0001.docx")
        Path(self.copy).write_bytes(self.data)
        R.begin()
        self.addCleanup(R.begin)

    def without_noload(self):
        real = R.convert
        patch(self, R, "convert", lambda tool, cmd, *a: real(tool, [x for x in cmd if x != "-noload"], *a))

    def without_the_sniff(self):
        patch(self, sniff, "word", lambda _p: (sniff.RTF, None))

    def text(self):
        try:
            return F.office_text(self.copy)
        except R.NotRead:
            return None

    def test_the_sniff_alone(self):
        RP.open_wall(self)
        self.without_noload()
        self.assertIsNone(self.text())
        self.assertEqual(self.listener.came, [])

    def test_the_wall_alone(self):
        self.without_noload()
        self.without_the_sniff()
        self.text()
        self.assertEqual((self.listener.came, R._STATE), ([], {"textutil": R.WALL}))

    def test_noload_alone(self):
        RP.open_wall(self)
        self.without_the_sniff()
        self.assertIn("An invented invoice", self.text())
        self.assertEqual(self.listener.came, [])

    def test_the_listener_hears_a_request(self):
        RP.open_wall(self)
        self.without_noload()
        self.without_the_sniff()
        self.text()
        self.assertTrue(self.listener.came)


if __name__ == "__main__":
    unittest.main()
