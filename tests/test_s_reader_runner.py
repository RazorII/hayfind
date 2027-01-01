"""test_s_reader_runner.py: a reader's process is watched, ended and judged (readers/runner.py, readers/child.py).

    scripts/run-tests.sh test_s_reader_runner

The readers here are made to misbehave: they grow, never end, print without end, die, or hand over what isn't a file.
Each has a bound of its own as well, so that a check that is taken out fails its test and doesn't fill the Mac. The wall
is taken away (_reader_process.open_wall), since the suite runs in a sandbox already; test_s_reader_wall.py tests it.
"""
from __future__ import annotations

import errno
import json
import os
import signal
import stat
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-runner-")
require_temp_home("test_s_reader_runner")

import _reader_process as RP  # noqa: E402
from _reader_process import kind, patch  # noqa: E402

from hayfind import common as C  # noqa: E402
from hayfind.readers import child  # noqa: E402
from hayfind.readers import files as F  # noqa: E402
from hayfind.readers import kinds as K  # noqa: E402
from hayfind.readers import runner as R  # noqa: E402

HEAD = ("import os, sys, time\nfrom hayfind.readers.child import Part, Record\n"
        "from hayfind.readers.unpack import Refused\n")
FINE = "return Record(title='all well', parts=(Part('text', lines=['a line']),))\n"
GROW = HEAD + """
def read(path):
    held = []
    for _ in range(90):                                  # 1.8 GB, and then it would be done
        held.append(b"x" * 20000000)
        time.sleep(0.02)
    """ + FINE
SPIN = HEAD + """
def read(path):
    end = time.time() + 25
    while time.time() < end:
        pass
    """ + FINE
PRINT = HEAD + """
def read(path):
    for _ in range(120):
        sys.stdout.buffer.write(b"y" * 1000000)
    """ + FINE
DIE = HEAD + "\ndef read(path):\n    os._exit(9)\n"
RAISE = HEAD + "\ndef read(path):\n    raise KeyError('a word from the file')\n"
TWICE = HEAD + "\ndef read(path):\n    sys.stdout.buffer.write(b'{}\\n')\n    " + FINE
FORK = HEAD + """
def read(path):
    pid = os.fork()
    if not pid:
        for fd in (0, 1, 2):
            os.close(fd)
        time.sleep(40)
        os._exit(0)
    return Record(title=str(pid))
"""
WHO = HEAD + """
def read(path, name):
    return Record(title=name, parts=(Part('text', lines=[path, ' '.join(sys.argv), ' '.join(sorted(os.environ)),
                                                         os.getcwd(), str(sys.flags.isolated)]),))
"""
WELL = HEAD + "\ndef read(path):\n    " + FINE
FLAKY = HEAD + """
def read(path):
    if os.path.exists(%r):
        os._exit(9)
    """ + FINE
LOCKED = HEAD + "\ndef read(path):\n    raise Refused('encrypted')\n"
REFUSED = HEAD + "\ndef read(path):\n    raise Refused('xml')\n"
BAD_DISK = HEAD + "\ndef read(path):\n    raise OSError(5, 'the disk')\n"
ENDED = HEAD + """
import signal

def read(path, name):
    if int(name) != 9:
        signal.signal(int(name), signal.SIG_DFL)
    os.kill(os.getpid(), int(name))
    time.sleep(20)
"""
DAMAGED = HEAD + """
import errno, zlib

def read(path, name):
    raise {"no number": OSError("Invalid data stream"), "a place that can't be": OSError(errno.EINVAL, "x"),
           "short": EOFError("x"), "zlib": zlib.error("x")}[name]
"""
OUTSIDE = (signal.SIGHUP, signal.SIGINT, signal.SIGKILL, signal.SIGTERM, signal.SIGXCPU)
BAD_IMPORT = "import a_module_that_is_not_there\n"


def events(kind_=None):
    out = []
    for f in sorted(C.P.logs.glob("events-*.jsonl")) if C.P.logs.is_dir() else []:
        out += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    return [e for e in out if kind_ is None or e["kind"] == kind_]


class Case(unittest.TestCase):
    def setUp(self):
        RP.open_wall(self)
        self.staging = RP.tmpdir(self)
        R.begin()
        self.addCleanup(R.begin)

    def copy(self, data=None, name="0007.zip"):
        p = self.staging / name
        p.write_bytes(RP.zipped([("a.xml", "<a>text</a>")]) if data is None else data)
        return str(p)

    def read(self, module, **modules):
        RP.readers(self, **modules)
        return R.read(kind(module), self.copy(), "an invented list.xlsx")


class TestAReadersProcess(Case):
    def test_a_record_comes_back_checked(self):
        r = self.read("well", well=WELL)
        self.assertEqual((r.title, r.parts[0].lines, r.flags), ("all well", ("a line",), ()))
        self.assertEqual(R.troubles(), {})

    def test_the_file_is_named_to_it_and_to_nobody_else(self):
        before = set(os.environ)
        with mock.patch.object(R.subprocess, "Popen", side_effect=R.subprocess.Popen) as start:
            r = self.read("who", who=WHO)
        path, args, env, cwd, isolated = r.parts[0].lines
        self.assertEqual((r.title, path), ("an invented list.xlsx", str(self.staging / "0007.zip")))
        self.assertEqual((args.split()[1:], cwd, isolated), (["who"], "/", "1"))
        self.assertLessEqual(set(env.split()) - {"__CF_USER_TEXT_ENCODING", "PWD", "OLDPWD", "SHLVL", "_", "LC_CTYPE",
                                                 "CPATH", "LIBRARY_PATH", "__PYVENV_LAUNCHER__", "MANPATH", "SDKROOT"},
                             {"PATH", "LC_ALL", "HOME", "TMPDIR"})
        self.assertGreater(len(before), 4)
        for call in start.call_args_list:                # `ps` shows every process's arguments to every account
            self.assertNotIn("an invented", " ".join(call[0][0]))

    def test_one_that_grows_is_ended_and_its_file_marked(self):
        t = time.monotonic()
        self.assertEqual(self.read("grow", grow=GROW), child.Record(flags=("unreadable",)))
        self.assertLess(time.monotonic() - t, 15)
        self.assertEqual([(e["reader"], e["limit"]) for e in events("reader-limit")][-1], ("grow", "memory"))

    def test_one_that_prints_without_end_is_ended_and_its_file_marked(self):
        self.assertEqual(self.read("printer", printer=PRINT).flags, ("unreadable",))
        self.assertEqual(events("reader-limit")[-1]["limit"], "output")

    def test_one_that_never_ends_is_ended_and_its_file_isnt_marked(self):
        patch(self, R, "SECONDS", 1)
        t = time.monotonic()
        with self.assertRaises(R.NotLooked) as e:
            self.read("spin", spin=SPIN)
        self.assertNotIsInstance(e.exception, R.Stopped)
        self.assertLess(time.monotonic() - t, 10)

    def test_what_it_started_is_ended_with_it(self):
        pid = int(self.read("fork", fork=FORK).title)
        self.addCleanup(subprocess.run, ["/bin/kill", "-9", str(pid)], stderr=subprocess.DEVNULL)
        end = time.monotonic() + 5
        while time.monotonic() < end:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        self.fail("a process the reader started still runs")

    def test_one_that_dies_leaves_its_file_marked_and_the_next_is_read(self):
        RP.readers(self, die=DIE, raises=RAISE, twice=TWICE, well=WELL)
        for module in ("die", "raises", "twice"):
            with self.subTest(module):
                self.assertEqual(R.read(kind(module), self.copy(), "x").flags, ("unreadable",))
                self.assertEqual(R.read(kind("well"), self.copy(), "x").title, "all well")
        self.assertNotIn("a word from the file", json.dumps(events()))

    def test_locked_and_unreadable_come_from_the_reader(self):
        RP.readers(self, locked=LOCKED, refused=REFUSED)
        self.assertEqual(R.read(kind("locked"), self.copy(), "x").flags, ("locked",))
        self.assertEqual(R.read(kind("refused"), self.copy(), "x").flags, ("unreadable",))

    def test_nothing_is_known_when_the_disk_or_hayfind_itself_fails(self):
        RP.readers(self, bad_disk=BAD_DISK, bad_import=BAD_IMPORT)
        for module in ("bad_disk", "bad_import"):
            with self.subTest(module), self.assertRaises(R.NotLooked):
                R.read(kind(module), self.copy(), "x")

    def test_one_that_something_else_ends_leaves_its_file_unmarked(self):
        RP.readers(self, ended=ENDED)
        for s in OUTSIDE:
            with self.subTest(s), self.assertRaises(R.NotLooked):
                R.read(kind("ended"), self.copy(), "%d" % s)
        self.assertEqual(R.read(kind("ended"), self.copy(), "%d" % signal.SIGPIPE).flags, ("unreadable",))

    def test_damaged_data_is_the_files_fault_and_not_the_disks(self):
        RP.readers(self, damaged=DAMAGED)
        for what in ("no number", "a place that can't be", "short", "zlib"):
            with self.subTest(what):
                self.assertEqual(R.read(kind("damaged"), self.copy(), what).flags, ("unreadable",))

    def test_its_memory_is_looked_at_every_few_milliseconds(self):
        patch(self, R, "SECONDS", 1)
        real, n = R.footprint, []
        with mock.patch.object(R, "footprint", lambda pid: n.append(1) or real(pid)), self.assertRaises(R.NotLooked):
            self.read("spin", spin=SPIN)
        self.assertGreater(len(n), 45)                   # a look every 50 ms would make 20

    def test_a_process_that_cant_be_set_up(self):
        RP.readers(self, well=WELL)
        copy = self.copy()
        R._ready(copy)
        for e in (subprocess.SubprocessError("Exception occurred in preexec_fn."), OSError(errno.EAGAIN, "too many")):
            with self.subTest(e), mock.patch.object(R.subprocess, "Popen", side_effect=e), \
                    self.assertRaises(R.NotLooked):
                R.read(kind("well"), copy, "x")

    def test_where_hayfind_itself_has_little_time_on_the_processor(self):
        code = ("import resource, sys; resource.setrlimit(resource.RLIMIT_CPU, (90, 90)); sys.path.insert(0, %r)\n"
                "from hayfind.readers import runner as R\nR.SANDBOX_EXEC = %r\n"
                "print(R._python_works(%r), R.troubles())" % (str(SRC), R.SANDBOX_EXEC, str(self.staging)))
        r = subprocess.run([sys.executable, "-B", "-c", code], stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.stdout, "True {}\n")

    def test_a_file_that_is_something_else_is_never_opened_by_a_reader(self):
        with mock.patch.object(R, "_start", side_effect=AssertionError("a reader was started")):
            self.assertEqual(R.read(kind("known"), self.copy(b"a few words"), "x").flags, ("unreadable",))
            self.assertEqual(R.members(kind("known"), self.copy(b"a few words"), "x").list.flags, ("unreadable",))

    def test_a_stop_while_the_sniff_looks(self):
        with mock.patch.object(C, "must_stop", lambda now=False: "way"), self.assertRaises(R.Stopped):
            R.sniff.word(self.copy())

    def test_a_stop_in_the_middle_of_a_file_ends_it_within_a_second(self):
        RP.readers(self, spin=SPIN, well=WELL)
        copy = self.copy()
        R._ready(copy)
        t = time.monotonic()
        with mock.patch.object(C, "must_stop", lambda now=False: "way" if time.monotonic() > t + 0.5 else None):
            with self.assertRaises(R.Stopped):
                R.read(kind("spin"), copy, "x")
        self.assertLess(time.monotonic() - t, 1.5)
        self.assertEqual(R.read(kind("well"), copy, "x").title, "all well")
        self.assertEqual(R.troubles(), {})


class TestWhenPythonFails(Case):
    def test_for_a_whole_run_no_file_is_marked_and_the_next_run_reads_them(self):
        folder = RP.readers(self, well=WELL)
        good = (folder / "known.py").read_text(encoding="utf-8")
        (folder / "known.py").write_text("raise ImportError('broken')\n", encoding="utf-8")
        R.begin()
        with mock.patch.object(R, "_start", side_effect=R._start) as start:
            for _ in range(3):
                with self.assertRaises(R.NotLooked):
                    R.read(kind("well"), self.copy(), "x")
        self.assertEqual(start.call_count, 2, "it is found out once in a run, with UNIX_IPC and without")
        self.assertEqual(list(R.troubles()), [R.PYTHON])
        self.assertEqual(events("reader-program-failed")[-1]["tool"], R.PYTHON)
        (folder / "known.py").write_text(good, encoding="utf-8")
        R.begin()
        self.assertEqual(R.read(kind("well"), self.copy(), "x").title, "all well")
        self.assertEqual(R.troubles(), {})

    def test_from_the_third_file_on(self):
        broken = str(self.staging / "broken")
        folder = RP.readers(self, flaky=FLAKY % broken)
        known = folder / "known.py"
        known.write_text(known.read_text(encoding="utf-8").replace(
            "def read(path):\n",
            "def read(path):\n    import os\n    if os.path.exists(%r):\n        os._exit(9)\n" % broken), encoding="utf-8")
        for _ in range(2):
            self.assertEqual(R.read(kind("flaky"), self.copy(), "x").title, "all well")
        open(broken, "w").close()
        for _ in range(3):
            with self.assertRaises(R.NotLooked):
                R.read(kind("flaky"), self.copy(), "x")
        self.assertEqual(list(R.troubles()), [R.PYTHON])
        os.unlink(broken)
        R.begin()
        self.assertEqual(R.read(kind("flaky"), self.copy(), "x").title, "all well")

    def test_without_the_wall_no_reader_runs(self):
        RP.readers(self, well=WELL)
        patch(self, R, "SANDBOX_EXEC", "/usr/bin/false")
        with self.assertRaises(R.NotLooked):
            R.read(kind("well"), self.copy(), "x")
        with self.assertRaises(R.NotLooked):
            R.members(kind("well"), self.copy(), "x")


SHELF = HEAD + """
def later(do):
    import threading
    threading.Thread(target=lambda: (time.sleep(0.3), do()), daemon=True).start()

class Shelf(object):
    listed, more, flags = [("one.txt", 6), ("two.txt", 6), ("three.txt", 6)], 2, ()
    marks = []

    def put(self, no, out):
        %s

def members(path, name):
    return Shelf()
"""
HONEST = "out.write(b'text ' + str(no).encode())"
ELSE_ = "out.write(b'text ' + str(no).encode()) if no else "


class TestAnArchive(Case):
    def take(self, put, no=0):
        RP.readers(self, shelf=SHELF % put)
        with R.members(kind("shelf"), self.copy(), "x") as a:
            return a.take(no)

    def test_its_list_and_its_members_one_by_one(self):
        RP.readers(self, shelf=SHELF % HONEST)
        with R.members(kind("shelf"), self.copy(), "x") as a:
            self.assertEqual((a.list.members[1], a.list.more, a.list.flags), (("two.txt", 6, None, ""), 2, ()))
            for no in (2, 0, 0):
                path, sha = a.take(no, ".txt")
                self.assertEqual(Path(path).read_bytes(), b"text %d" % no)
                self.assertEqual(sha, R.hashlib.sha256(b"text %d" % no).hexdigest())
                self.assertEqual((os.path.dirname(path), path[-4:]), (str(self.staging), ".txt"))
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
                self.assertEqual(os.listdir(a._work), [], "deleted once it is taken")
                os.unlink(path)
            with self.assertRaises(ValueError):
                a.take(3)
        self.assertEqual(os.listdir(str(self.staging)), ["0007.zip"])

    def refused(self, put):
        """Member 0 isn't handed over, nothing is left of it, and member 1 still is."""
        RP.readers(self, shelf=SHELF % (ELSE_ + put))
        with R.members(kind("shelf"), self.copy(), "x") as a:
            with self.assertRaises(R.NotRead):
                a.take(0)
            self.assertEqual(sorted(os.listdir(str(self.staging))), sorted(["0007.zip", os.path.basename(a._work)]))
            path = a.take(1)[0]
            self.assertEqual(Path(path).read_bytes(), b"text 1")
            os.unlink(path)

    def test_a_link_isnt_followed(self):
        secret = self.staging.parent / (self.staging.name + "-secret")
        secret.write_text("an invented secret")
        self.addCleanup(secret.unlink)
        self.refused("(os.unlink(out.name), os.symlink(%r, out.name))" % str(secret))

    def test_a_file_with_a_second_name_isnt_taken(self):
        other = self.staging.parent / (self.staging.name + "-other")
        other.write_text("an invented secret")
        self.addCleanup(other.unlink)
        self.refused("(os.unlink(out.name), os.link(%r, out.name))" % str(other))

    def test_a_pipe_isnt_waited_for(self):
        self.refused("(os.unlink(out.name), os.mkfifo(out.name))")

    def test_nothing_there(self):
        self.refused("os.unlink(out.name)")

    def test_a_member_it_refuses(self):
        self.refused("(_ for _ in ()).throw(Refused('crc'))")

    def test_a_damaged_member_doesnt_hide_the_next(self):
        for e in ("OSError('Invalid data stream')", "EOFError()", "__import__('zlib').error('x')", "KeyError('x')"):
            with self.subTest(e):
                self.refused("(_ for _ in ()).throw(%s)" % e)

    def test_a_disk_that_fails_ends_it(self):
        RP.readers(self, shelf=SHELF % "(_ for _ in ()).throw(OSError(5, 'the disk'))")
        with R.members(kind("shelf"), self.copy(), "x") as a:
            with self.assertRaises(R.NotLooked):
                a.take(0)
            self.assertTrue(a.ended)

    def test_a_folder_in_the_files_place(self):
        self.refused("(os.unlink(out.name), os.mkdir(out.name), os.chflags(out.name, 2))")

    def test_a_file_marked_as_not_to_be_changed(self):
        RP.readers(self, shelf=SHELF % (HONEST + ", out.flush(), os.chflags(out.name, 2)"))
        with R.members(kind("shelf"), self.copy(), "x") as a:
            for no in (0, 1):
                path = a.take(no)[0]
                self.assertEqual(Path(path).read_bytes(), b"text %d" % no)
                os.unlink(path)
            with mock.patch.object(R.os, "chflags", side_effect=PermissionError(1, "x")), \
                    self.assertRaises(R.NotRead):
                a.take(2)
            self.assertTrue(a.ended)
            subprocess.run(["/usr/bin/chflags", "-R", "nouchg", a._work])
            R.shutil.rmtree(a._work)
        self.assertEqual(os.listdir(str(self.staging)), ["0007.zip"])

    def gone(self, a):
        end = time.monotonic() + 15
        while a._child.p.poll() is None and time.monotonic() < end:
            time.sleep(0.05)
        self.assertIsNotNone(a._child.p.poll(), "it still runs")

    def test_what_it_does_between_two_answers_is_no_mark_on_the_next(self):
        grow = "[globals().setdefault(n, b'x' * 20000000) and time.sleep(0.02) for n in map(str, range(60))]"
        for do in (grow, "os._exit(0)", "os._exit(9)", "os.kill(os.getpid(), 9)"):
            with self.subTest(do):
                RP.readers(self, shelf=SHELF % (HONEST + ", no or later(lambda: %s)" % do))
                with R.members(kind("shelf"), self.copy(), "x") as a:
                    a.take(0)
                    self.gone(a)
                    for no in (1, 2):
                        self.assertEqual(Path(a.take(no)[0]).read_bytes(), b"text %d" % no)

    def test_one_that_is_gone_before_the_first(self):
        RP.readers(self, shelf=SHELF % HONEST)
        with R.members(kind("shelf"), self.copy(), "x") as a:
            os.killpg(a._child.p.pid, 9)
            self.gone(a)
            self.assertEqual(Path(a.take(0)[0]).read_bytes(), b"text 0")

    def test_a_member_out_of_time_isnt_tried_again(self):
        patch(self, R, "SECONDS", 2)
        RP.readers(self, shelf=SHELF % (HONEST + " if not no else time.sleep(20)"))
        with R.members(kind("shelf"), self.copy(), "x") as a, \
                mock.patch.object(R, "_start", side_effect=R._start) as start:
            a.take(0)
            with self.assertRaises(R.NotLooked):
                a.take(1)
            self.assertEqual([c for c in start.call_args_list if c[0][0] == "shelf"], [])

    def test_nor_what_it_does_while_the_next_is_asked_for(self):
        for do in ("os._exit(9)", "sys.stdout.buffer.write(b'{}\\n') and sys.stdout.buffer.flush()"):
            with self.subTest(do):
                RP.readers(self, shelf=SHELF % (HONEST + ", time.sleep(0.9) if no else later(lambda: %s)" % do))
                with R.members(kind("shelf"), self.copy(), "x") as a:
                    a.take(0)
                    self.assertEqual(Path(a.take(1)[0]).read_bytes(), b"text 1")

    def test_a_member_that_breaks_a_new_one_too_is_marked(self):
        RP.readers(self, shelf=SHELF % (HONEST + " if no != 1 else os._exit(9)"))
        with R.members(kind("shelf"), self.copy(), "x") as a, \
                mock.patch.object(R, "_start", side_effect=R._start) as start:
            a.take(0)
            with self.assertRaises(R.NotRead):
                a.take(1)
            self.assertEqual([c[0][0] for c in start.call_args_list], ["shelf", "known"])
            self.assertTrue(a.ended)

    def test_one_that_ends_again_and_again_isnt_started_without_end(self):
        RP.readers(self, shelf=SHELF % (HONEST + ", later(lambda: os._exit(0))"))
        with R.members(kind("shelf"), self.copy(), "x") as a, \
                mock.patch.object(R, "_start", side_effect=R._start) as start:
            for _ in range(R.NEW_CHILDREN + 1):
                a.take(1)
                self.gone(a)
            with self.assertRaises(R.NotLooked):
                a.take(1)
            self.assertEqual((start.call_count, a.ended), (R.NEW_CHILDREN, True))
        RP.readers(self, shelf=SHELF % HONEST)
        with R.members(kind("shelf"), self.copy(), "x") as a, \
                mock.patch.object(R._Child, "there", return_value=False) as there:
            with self.assertRaises(R.NotLooked):
                a.take(1)
            self.assertEqual(there.call_count, 2)

    def test_a_new_one_with_another_list_is_asked_nothing(self):
        folder = RP.readers(self, shelf=SHELF % (HONEST + ", later(lambda: os._exit(0))"))
        for source in ((SHELF % HONEST).replace("two.txt", "2.txt"), "raise ImportError('x')",
                       SHELF % HONEST + "os._exit(9)"):
            with self.subTest(source[-20:]):
                (folder / "shelf.py").write_text(SHELF % (HONEST + ", later(lambda: os._exit(0))"), encoding="utf-8")
                with R.members(kind("shelf"), self.copy(), "x") as a:
                    a.take(0)
                    self.gone(a)
                    (folder / "shelf.py").write_text(source, encoding="utf-8")
                    with self.assertRaises(R.NotLooked):
                        a.take(1)
                    self.assertTrue(a.ended)

    def test_where_no_thread_can_be_started(self):
        RP.readers(self, shelf=SHELF % HONEST)
        none = mock.patch.object(R.threading.Thread, "start", side_effect=RuntimeError("can't start new thread"))
        with none, self.assertRaises(R.NotLooked):
            R.members(kind("shelf"), self.copy(), "x")
        self.assertEqual(os.listdir(str(self.staging)), ["0007.zip"])
        with R.members(kind("shelf"), self.copy(), "x") as a:
            p = a._child.p
            with none, self.assertRaises(R.NotLooked):
                a.take(0)
            self.assertEqual((a.ended, p.poll()), (True, -9))
        self.assertEqual(os.listdir(str(self.staging)), ["0007.zip"])

    def test_members_of_any_size_are_listed(self):
        sizes = (12_000_000_000, 1 << 60, 1 << 63, -1)
        RP.readers(self, shelf=(SHELF % HONEST).replace('[("one.txt", 6), ("two.txt", 6), ("three.txt", 6)]',
                                                        repr([("a", n) for n in sizes])))
        with R.members(kind("shelf"), self.copy(), "x") as a:
            self.assertEqual([m.size for m in a.list.members], [12_000_000_000, 1 << 60, 1 << 60, 0])

    def test_a_copy_gets_only_an_ending_hayfind_reads(self):
        self.assertEqual(R.ENDINGS, set(K.KINDS) | F.EXTS)
        RP.readers(self, shelf=SHELF % HONEST)
        with R.members(kind("shelf"), self.copy(), "x") as a:
            for ext in (".sh", "txt", "/../x.txt", ".txt/", ".a name"):
                with self.subTest(ext), self.assertRaises(ValueError):
                    a.take(0, ext)
            self.assertTrue(a.take(0, ".docx")[0].endswith(".docx"))

    def test_a_member_that_is_too_big(self):
        patch(self, R, "MAX_MEMBER", 1000000)
        RP.readers(self, shelf=(SHELF % "[out.write(b'x' * 100000) for _ in range(40)]").replace(", 6)", ", 1 << 40)"))
        with R.members(kind("shelf"), self.copy(), "x") as a, self.assertRaises(R.NotRead):
            a.take(0)

    def test_a_member_that_is_bigger_than_listed(self):
        """Only as much as the list says was counted for the archive's limits."""
        for n, ok in ((6, True), (7, False), (3000000, False)):
            RP.readers(self, shelf=SHELF % ("out.write(b'x' * %d)" % n))
            with R.members(kind("shelf"), self.copy(), "x") as a, self.subTest(n):
                if ok:
                    self.assertEqual(os.path.getsize(a.take(0)[0]), n)
                    continue
                with self.assertRaises(R.NotRead):
                    a.take(0)
                self.assertFalse(a.ended)
        self.assertEqual(len(os.listdir(str(self.staging))), 2, "the archive's copy and the one member's")

    def test_what_this_mac_lacks_is_said_of_no_member(self):
        RP.readers(self, shelf=SHELF % HONEST)
        real = R.os.open

        def none_left(path, *a, **kw):
            if path == R.HANDOVER:
                raise OSError(errno.EMFILE, "too many open files")
            return real(path, *a, **kw)
        for what, name, fails in ((R.os, "open", none_left),
                                  (R.tempfile, "mkstemp", mock.Mock(side_effect=OSError(errno.ENOSPC, "no room")))):
            with self.subTest(name), R.members(kind("shelf"), self.copy(), "x") as a:
                with mock.patch.object(what, name, fails), self.assertRaises(OSError) as e:
                    a.take(0)
                self.assertNotIsInstance(e.exception, R.NotRead)
                self.assertFalse(getattr(e.exception, "about_file", False) or getattr(e.exception, "about_reader", False))
                self.assertEqual(Path(a.take(0)[0]).read_bytes(), b"text 0")

    def test_a_child_that_blames_the_disk_or_its_program(self):
        """Its word isn't taken: this process looks at the copy, and starts the reader over the known file."""
        def about(do):
            with self.assertRaises(R.NotLooked) as e:
                do()
            return e.exception.about_file, e.exception.about_reader
        for code in (child.NO_READER, child.NO_FILE):
            with self.subTest(code=code):
                folder = RP.readers(self, shelf=SHELF % ("os._exit(%d)" % code), ends=HEAD + "def text(path):\n    "
                                    "os._exit(%d if open(path, 'rb').read(9999).find(b'known') < 0 else 1)\n" % code)
                self.assertEqual(about(lambda: R.text("ends", self.copy())), (True, False))
                for lacks in (None, "copy", "reader"):
                    with self.subTest(lacks), R.members(kind("shelf"), self.copy(), "x") as a:
                        if lacks == "copy":
                            os.unlink(a.copy)
                        elif lacks:
                            (folder / "shelf.py").write_text(BAD_IMPORT, encoding="utf-8")
                        self.assertEqual(about(lambda: a.take(0)), (lacks is None, False))
        for lacks in (False, True):
            RP.readers(self, shelf=SHELF % (ELSE_ + "os._exit(9)"))
            with self.subTest("started anew", lacks=lacks), R.members(kind("shelf"), self.copy(), "x") as a:
                a.take(1)

                def answer(_check):
                    if lacks:
                        os.unlink(a.copy)
                    raise R._Died(child.NO_FILE)
                a._child.end()
                a._answer = answer
                self.assertEqual(about(lambda: a.take(2)), (False, not lacks))

    def test_an_answer_that_is_none_ends_it(self):
        for put in ("os._exit(9)", "sys.stdout.buffer.write(b'{}\\n')"):
            with self.subTest(put):
                RP.readers(self, shelf=SHELF % put)
                with R.members(kind("shelf"), self.copy(), "x") as a:
                    with self.assertRaises(R.NotRead):
                        a.take(0)
                    with self.assertRaises(R.NotLooked):
                        a.take(1)

    def test_the_clock_starts_anew_with_each_member(self):
        patch(self, R, "SECONDS", 2)
        RP.readers(self, shelf=SHELF % "time.sleep(1.2)")
        with R.members(kind("shelf"), self.copy(), "x") as a:
            for no in (0, 1, 2):
                a.take(no)
        RP.readers(self, shelf=SHELF % "time.sleep(20)")
        with R.members(kind("shelf"), self.copy(), "x") as a:
            with self.assertRaises(R.NotLooked):
                a.take(0)

    def test_an_archive_that_cant_be_read(self):
        RP.readers(self, locked=LOCKED.replace("read(path)", "members(path, name)"),
                   refused=REFUSED.replace("read(path)", "members(path, name)"),
                   die=DIE.replace("read(path)", "members(path, name)"))
        for module, flag in (("locked", "locked"), ("refused", "unreadable"), ("die", "unreadable")):
            with self.subTest(module), R.members(kind(module), self.copy(), "x") as a:
                self.assertEqual(a.list, child.Members(flags=(flag,)))

    def test_a_list_that_cant_be_one(self):
        good = {"v": 1, "members": [["a", 1, 7, "link"]], "more": 0, "flags": [], "marks": []}

        def line(**change):
            return json.dumps(dict(good, **change)).encode() + b"\n"
        self.assertEqual(child.read_members(line()), child.Members((("a", 1, 7, "link"),), 0, ()))

        def member(name="a", size=1, date=None, why="", *more):
            return line(members=[[name, size, date, why, *more]])
        self.assertEqual(child.read_members(member()).members, (child.Member("a", 1),))
        for bad in (line(v=2), member(size=-1), member(size=True), member("a\0"), member("a" * 5000), member(date=0),
                    member(date=1.5), member(date=True), member(date=1 << 40), member(why="A word"), member(why=None),
                    member("a", 1, None, "", 1), line(members=[["a", 1]]), line(more=-1),
                    line(members=[["a", 1, None, ""]] * (child.MAX_MEMBERS + 1)),
                    line(flags=["cut"]), line(flags=["locked"]), line(x=1), line(marks=[1]), line(marks="a"),
                    line(flags=["locked"], members=[], marks=["a"]), line(more=1, marks=["a"] * (child.MAX_MARKS + 1)), line() * 2, line()[:-1], b"\n"):
            with self.subTest(bad[:60]), self.assertRaises(child.Broken):
                child.read_members(bad)
        self.assertEqual(child.read_answer(b'{"v":1,"no":3,"why":"crc"}\n', 3), "crc")
        for bad in (b'{"v":1,"no":2,"why":""}\n', b'{"v":1,"no":true,"why":""}\n', b'{"v":1,"no":3,"why":"A word"}\n'):
            with self.subTest(bad), self.assertRaises(child.Broken):
                child.read_answer(bad, 3)


TOOL = """#!/usr/bin/python3 -IS
import os, sys, time
with open(sys.argv[-1], "rb") as f:
    text = f.read()
here = os.path.dirname(os.path.abspath(__file__))
if os.path.exists(here + "/broken") or b"hayfind" not in text and os.path.exists(here + "/picky"):
    sys.exit(3)
if b"spin" in text:
    time.sleep(20)
if b"signal" in text:
    import signal
    n = int(text.split()[1])
    if n != 9:
        signal.signal(n, signal.SIG_DFL)
    os.kill(os.getpid(), n)
    time.sleep(20)
if b"environment" in text:
    text = " ".join(sorted(k for k in os.environ if k != "__CF_USER_TEXT_ENCODING" and "LIBRARY" not in k)).encode()
if b"grow" in text:
    text = b"x" * 900000000
    time.sleep(3)
sys.stdout.write("hayfind" if b"hayfind" in text else text[:40].decode("utf-8", "replace"))
"""


class TestAConverter(Case):
    def setUp(self):
        Case.setUp(self)
        self.bin = RP.tmpdir(self)
        self.tool = self.bin / "textutil"
        self.tool.write_text(TOOL)
        self.tool.chmod(0o755)

    def convert(self, text=b"a text", seconds=30, bare=True):
        copy = self.copy(text, "0008.doc")
        return R.convert("textutil", [str(self.tool), copy], copy, seconds, bare)

    def test_its_output(self):
        self.assertEqual(self.convert(), b"a text")
        self.assertEqual(R._STATE, {"textutil": R.WALL})

    def test_a_file_it_cant_read_is_marked(self):
        (self.bin / "picky").touch()
        with self.assertRaises(R.NotRead) as e:
            self.convert()
        self.assertEqual(e.exception.why, "unreadable")
        self.assertEqual(R.troubles(), {})

    def test_a_program_that_fails_marks_nothing(self):
        (self.bin / "broken").touch()
        for _ in range(2):
            with self.assertRaises(R.NotLooked):
                self.convert()
        self.assertEqual(list(R.troubles()), ["textutil"])
        (self.bin / "broken").unlink()
        with self.assertRaises(R.NotLooked):             # till the next run
            self.convert()
        R.begin()
        self.assertEqual(self.convert(), b"a text")

    def test_a_program_that_fails_later_marks_nothing(self):
        self.convert()
        (self.bin / "broken").touch()
        with self.assertRaises(R.NotLooked):
            self.convert()

    def test_without_the_wall_word_files_are_read_and_pages_wait(self):
        patch(self, R, "SANDBOX_EXEC", "/usr/bin/false")
        self.assertEqual(self.convert(), b"a text")
        self.assertIn("without the wall", R.troubles()["textutil"])
        with self.assertRaises(R.NotLooked):
            self.convert(bare=False)

    def test_the_wall_comes_down_in_the_middle_of_a_run(self):
        self.convert()
        patch(self, R, "SANDBOX_EXEC", "/usr/bin/false")
        self.assertEqual(self.convert(), b"a text")
        self.assertIn("textutil", R.troubles())

    def test_what_comes_from_outside_never_takes_the_wall_away(self):
        real = R._run_tool
        for e in (R._Died(-15), R._Died(-9), R._Over("time"), R.NotLooked("no process can be started"), OSError(35, "x")):
            for times in (1, 2):
                came = []

                def runs(state, cmd, copy, *a):
                    came.append(state)
                    if len(came) <= times:
                        raise e
                    return real(state, cmd, copy, *a)
                R.begin()
                with self.subTest(e, times=times), mock.patch.object(R, "_run_tool", runs):
                    if times == 1:
                        self.assertEqual(self.convert(), b"a text")
                        self.assertEqual((came, R.troubles()), ([R.WALL] * 3, {}))
                    else:
                        with self.assertRaises(R.NotLooked):
                            self.convert()
                        self.assertEqual((came, R._STATE), ([R.WALL] * 2, {"textutil": R.DOWN}))

    def test_one_that_works_again_is_no_trouble(self):
        with mock.patch.object(R, "SANDBOX_EXEC", "/usr/bin/false"):
            self.convert()
        self.assertEqual(list(R.troubles()), ["textutil"])
        patch(self, R, "TRY_AGAIN_S", 0)
        self.convert()
        self.assertEqual((R._STATE, R.troubles()), ({"textutil": R.WALL}, {}))

    def test_a_mac_without_the_walls_program(self):
        patch(self, R, "SANDBOX_EXEC", str(self.bin / "not-there"))
        self.assertEqual(self.convert(), b"a text")
        self.assertIn("without the wall", R.troubles()["textutil"])

    def test_a_rule_this_macos_doesnt_know(self):
        """The profile then goes without that one, and the wall stands."""
        old, seen = self.bin / "old-wall", self.bin / "seen"
        old.write_text("#!/bin/sh\ncase $2 in *syscall-unix*) exit 65;; esac\nprintf %%s \"$2\" > '%s'\n"
                       "shift 2\nexec \"$@\"\n"
                       % seen)
        old.chmod(0o755)
        patch(self, R, "SANDBOX_EXEC", str(old))
        self.assertEqual(self.convert(), b"a text")
        self.assertEqual((R._STATE, R.troubles()), ({"textutil": R.WALL}, {}))
        self.assertIn("(deny default", seen.read_text())
        R.begin()
        with mock.patch.object(R, "SANDBOX_EXEC", "/usr/bin/false"):
            self.convert()
        self.assertTrue(R._RULES["ipc"], "it wasn't the rule")

    def test_limits(self):
        with self.assertRaises(R.NotRead) as e:
            self.convert(b"grow")
        self.assertEqual(e.exception.why, "memory")
        with self.assertRaises(R.NotLooked):
            self.convert(b"spin", seconds=1)
        patch(self, R, "MAX_OUTPUT", 10)
        with self.assertRaises(R.NotRead) as e:
            self.convert(b"a longer text than that")
        self.assertEqual(e.exception.why, "output")

    def test_a_web_page_may_have_more_memory(self):
        for page in (b"<html>grow</html>", b"<?xml version='1.0'?><a>grow</a>"):
            with self.subTest(page):
                self.assertEqual(self.convert(page), b"x" * 40)
        patch(self, R, "WEB_MEMORY", 600_000_000)
        with self.assertRaises(R.NotRead) as e:
            self.convert(b"<html>grow</html>")
        self.assertEqual(e.exception.why, "memory")

    def test_one_that_something_else_ends_leaves_its_file_unmarked(self):
        for s in OUTSIDE:
            with self.subTest(s), self.assertRaises(R.NotLooked):
                self.convert(b"signal %d" % s)
        with self.assertRaises(R.NotRead):
            self.convert(b"signal %d" % signal.SIGPIPE)
        self.assertEqual(R.troubles(), {})

    def test_it_sees_a_small_environment(self):
        with mock.patch.dict(os.environ, AN_INVENTED_VARIABLE="x"):
            self.tool.write_text(TOOL.replace("text[:40]", "text[:4000]"))
            seen = set(self.convert(b"environment").decode().split())
        self.assertLessEqual({"PATH", "HOME", "TMPDIR"}, seen)
        self.assertNotIn("AN_INVENTED_VARIABLE", seen)

    def test_it_is_tried_again_after_a_while(self):
        (self.bin / "broken").touch()
        with self.assertRaises(R.NotLooked):
            self.convert()
        (self.bin / "broken").unlink()
        with self.assertRaises(R.NotLooked):
            self.convert()
        patch(self, R, "TRY_AGAIN_S", 0)
        self.assertEqual(self.convert(), b"a text")

    def test_what_is_opened_for_a_program_of_the_users_own(self):
        home = os.path.expanduser("~")
        for program, folders, libs in (
                (home + "/pdftotext", [os.path.dirname(home) + "/share/poppler"], [home, os.path.dirname(home) + "/lib"]),
                (home + "/bin/pdftotext", [home + "/share/poppler"], [home + "/bin", home + "/lib"]),
                ("/opt/local/bin/pdftotext", ["/opt/local/" + d for d in ("lib", "libexec", "share")], []),
                ("/usr/bin/textutil", [], [])):
            with self.subTest(program):
                self.assertEqual(R._own_parts(program), (folders, libs))
        with mock.patch.object(sys, "base_prefix", os.path.realpath(home)):
            _real, _programs, folders, libs = R._python()
        self.assertEqual((folders, libs), ([os.path.dirname(os.path.realpath(os.__file__))],
                                           [os.path.realpath(home) + "/lib"]))

    def test_limits_hold_without_the_wall(self):
        patch(self, R, "SANDBOX_EXEC", "/usr/bin/false")
        with self.assertRaises(R.NotRead):
            self.convert(b"grow")
        with self.assertRaises(R.NotLooked):
            self.convert(b"spin", seconds=1)

    def test_one_that_isnt_there_is_no_failure_of_the_mac(self):
        self.tool.unlink()
        with self.assertRaises(R.NotRead):
            self.convert()
        self.assertEqual(R.troubles(), {})

    def test_a_disk_with_no_room_for_the_known_file(self):
        with mock.patch.object(R.tempfile, "mkstemp", side_effect=OSError(errno.ENOSPC, "no room")):
            with self.assertRaises(R.NotLooked):
                self.convert()


if __name__ == "__main__":
    unittest.main()
