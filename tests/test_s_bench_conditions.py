"""test_s_bench_conditions.py - the conditions the benchmarks record: scripts/bench_conditions.py is the shared
recorder byte for byte (RazorII/bench-conditions, its SHA-256 pinned here), the hayfind server a run starts is found
by the socket it binds inside the test home and only there, the recorder is made only for a run that asks for it
with real models, a --sensors command needs a --sensors-label unless it is the recorder's own macmon reader, and a
reader that gives nothing stops the run before it waits.

    scripts/run-tests.sh test_s_bench_conditions

Standard library only. Nothing reaches the network; every folder it writes is a temp folder.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
RECORDER = ROOT / "scripts" / "bench_conditions.py"
# The shared copy's release this copy is, and its SHA-256: a new release is copied in byte for byte, and both change
# together (scripts/release.sh compares the copy with the shared one before a release).
RECORDER_VERSION = "0.1.10"
RECORDER_SHA256 = "26c82d381007a3fa270aaa7ae4ade8b7f15b55d1df4b5189c53ad8296cc6d228"
SCRIPTS = ("bench_scifact", "bench_files", "bench_belebele")
WITH_SERVER = ("bench_scifact", "bench_files")       # Belebele's model process is its own child: no server


def load(name):
    path = ROOT / "scripts" / (name + ".py")
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(name + "_c", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MODS = {name: load(name) for name in SCRIPTS}


def options(**kw):
    a = dict(no_conditions=False, fake_models=False, sensors=None, sensors_label=None, gate=0)
    a.update(kw)
    return SimpleNamespace(**a)


@unittest.skipUnless(RECORDER.is_file(), "scripts/ is only in a work tree")
class TestTheVendoredRecorder(unittest.TestCase):
    def test_it_is_the_shared_release_byte_for_byte(self):
        self.assertEqual(hashlib.sha256(RECORDER.read_bytes()).hexdigest(), RECORDER_SHA256)
        bc = MODS["bench_scifact"].bench_conditions()
        self.assertEqual(bc.VERSION, RECORDER_VERSION)

    def test_each_script_loads_the_copy_beside_it(self):
        for name in SCRIPTS:
            with self.subTest(name):
                self.assertEqual(MODS[name].bench_conditions().__file__, str(RECORDER.resolve()))

    def test_the_script_says_so_when_the_copy_is_missing(self):
        tmp = Path(tempfile.mkdtemp(prefix="hf-bc-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(tmp), ignore_errors=True)
        shutil.copy(str(ROOT / "scripts" / "bench_scifact.py"), str(tmp / "bench_scifact.py"))
        spec = importlib.util.spec_from_file_location("bench_scifact_alone", str(tmp / "bench_scifact.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with self.assertRaises(mod.CheckFailed) as cm:
            mod.bench_conditions()
        self.assertIn("--no-conditions", str(cm.exception))


@unittest.skipUnless(all(MODS[n] is not None for n in WITH_SERVER), "scripts/ is only in a work tree")
class TestTheServerIsFound(unittest.TestCase):
    """A stand-in for the server the client starts in its own session: a process whose command line binds the
    direct socket inside a test home."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-bc-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), ignore_errors=True)
        self.th = self.tmp / "th"
        self.other = self.tmp / "other"
        sock = self.th / ".hayfind-b2" / "run" / "server-direct.sock"
        self.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "server", "serve",
                                      "--bind", str(sock)], start_new_session=True)
        self.addCleanup(self.stop)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and self.proc.pid not in MODS["bench_scifact"].server_pids(str(self.th)):
            time.sleep(0.1)

    def stop(self):
        self.proc.kill()
        self.proc.wait(timeout=10)

    def test_it_is_found_inside_its_test_home_only(self):
        for name in WITH_SERVER:
            with self.subTest(name):
                self.assertIn(self.proc.pid, MODS[name].server_pids(str(self.th)))
                self.assertNotIn(self.proc.pid, MODS[name].server_pids(str(self.other)))
                self.assertNotIn(self.proc.pid, MODS[name].server_pids(str(self.tmp / "t")))   # a name's prefix

    def test_a_path_through_a_link_finds_it_too(self):
        link = self.tmp / "link"
        link.symlink_to(self.th)
        for name in WITH_SERVER:
            with self.subTest(name):
                self.assertIn(self.proc.pid, MODS[name].server_pids(str(link)))

    def test_a_stopped_server_is_gone(self):
        self.stop()
        for name in WITH_SERVER:
            with self.subTest(name):
                self.assertNotIn(self.proc.pid, MODS[name].server_pids(str(self.th)))


@unittest.skipUnless(all(MODS[n] is not None for n in SCRIPTS), "scripts/ is only in a work tree")
class TestTheRecorderIsMade(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-bc-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), ignore_errors=True)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("BENCH_CONDITIONS_SENSORS", None)

    def runner(self, mod, a):
        """A stand-in for the script's runner: the options, the out folder and the test home."""
        return SimpleNamespace(a=a, out=self.tmp, th=str(self.tmp / "th"))

    def cls(self, mod):
        return mod.Runner if hasattr(mod, "Runner") else mod.Run

    def test_only_a_run_with_real_models_that_asks_records(self):
        for name in SCRIPTS:
            mod = MODS[name]
            for what, a in (("--no-conditions", options(no_conditions=True)),
                            ("fake models", options(fake_models=True)),
                            ("options built without the flags", SimpleNamespace(fake_models=False))):
                with self.subTest(name=name, what=what):
                    r = SimpleNamespace(a=a, make_recorder=lambda: self.fail("made a recorder"))
                    self.assertIsNone(self.cls(mod).recorder(r))
            with self.subTest(name=name, what="asked"):
                r = SimpleNamespace(a=options(), make_recorder=lambda: "made")
                self.assertEqual(self.cls(mod).recorder(r), "made")

    def test_a_sensor_command_needs_its_words(self):
        for name in SCRIPTS:
            mod = MODS[name]
            for a in (options(sensors="/usr/bin/true"), options()):
                if a.sensors is None:
                    os.environ["BENCH_CONDITIONS_SENSORS"] = "/usr/bin/true"
                with self.subTest(name=name, sensors=a.sensors):
                    with self.assertRaises(mod.CheckFailed) as cm:
                        self.cls(mod).make_recorder(self.runner(mod, a))
                    self.assertIn("--sensors needs --sensors-label", str(cm.exception))
                os.environ.pop("BENCH_CONDITIONS_SENSORS", None)

    def test_the_recorders_own_macmon_reader_needs_no_words(self):
        bc = MODS["bench_scifact"].bench_conditions()
        for name in SCRIPTS:
            mod = MODS[name]
            with self.subTest(name):
                with mock.patch.object(mod, "bench_conditions", return_value=bc), \
                        mock.patch.object(bc.Recorder, "probe", return_value=[]):
                    rec = self.cls(mod).make_recorder(self.runner(
                        mod, options(sensors="python3 scripts/bench_conditions.py macmon")))
                self.assertEqual(rec.sensors_label, bc.MACMON_LABEL)
                self.assertEqual(rec.series, str(self.tmp / "conditions-series.csv"))
                self.assertEqual(rec.also is not None, name in WITH_SERVER)

    def test_a_reader_that_gives_nothing_stops_the_run(self):
        for name in SCRIPTS:
            mod = MODS[name]
            with self.subTest(name):
                with self.assertRaises(mod.CheckFailed) as cm:
                    self.cls(mod).make_recorder(self.runner(
                        mod, options(sensors="/usr/bin/true", sensors_label="a stand-in")))
                # in a sandbox the unreadable process list comes first ("processes: ..."), then the sensors
                self.assertRegex(str(cm.exception), r"^the conditions readers: (.*; )?sensors: ")

    def test_a_process_list_that_reads_empty_stops_the_run(self):
        # what a sandbox does to /bin/ps: the recorder's probe names it, and the run stops before it starts
        bc = MODS["bench_scifact"].bench_conditions()
        for name in SCRIPTS:
            mod = MODS[name]
            with self.subTest(name):
                with mock.patch.object(mod, "bench_conditions", return_value=bc), \
                        mock.patch.object(bc, "_ps_rows", return_value=[]):
                    with self.assertRaises(mod.CheckFailed) as cm:
                        self.cls(mod).make_recorder(self.runner(mod, options()))
                self.assertIn("the conditions readers: processes: /bin/ps listed no processes", str(cm.exception))

    def test_the_words_reach_the_recorder_and_nothing_reads_the_room(self):
        # a recorder before 0.1.9 has a room reader, unset here; 0.1.9 has none at all
        bc = MODS["bench_scifact"].bench_conditions()
        for name in SCRIPTS:
            mod = MODS[name]
            with self.subTest(name):
                with mock.patch.object(mod, "bench_conditions", return_value=bc), \
                        mock.patch.object(bc.Recorder, "probe", return_value=[]):
                    rec = self.cls(mod).make_recorder(self.runner(
                        mod, options(sensors="/usr/bin/true", sensors_label="a stand-in")))
                self.assertEqual((rec.sensors, rec.sensors_label, getattr(rec, "ambient_cmd", None),
                                  getattr(rec, "_read_ambient", None)), ("/usr/bin/true", "a stand-in", None, None))

    def test_run_takes_the_flags(self):
        for name in SCRIPTS:
            mod = MODS[name]
            with self.subTest(name):
                ap = mod.build_parser()
                sub = next(a for a in ap._actions if a.__class__.__name__ == "_SubParsersAction")
                run = sub.choices["run"]
                got = {a.dest: a.default for a in run._actions}
                self.assertEqual({k: got.get(k, "missing") for k in ("sensors", "sensors_label", "gate",
                                                                      "no_conditions")},
                                 {"sensors": None, "sensors_label": None, "gate": mod.COOL_WAIT_S,
                                  "no_conditions": False})
                self.assertNotIn("ambient", got)


if __name__ == "__main__":
    unittest.main()
