"""test_s_client_home.py: the client reaches the launchd server for any state home the agent serves.

    scripts/run-tests.sh test_s_client_home

serves_this_home() reads the server job's installed plist (the profile's label prefix) and compares its listener
socket, resolved, with this home's run/server.sock. So a non-default HAYFIND_HOME, or a home reached through a
link, still uses launchd's socket once `hayfind setup --load server` installed the job for it, while a scratch
or test home (another socket) never does: without that every search on such a home would start a direct
server. Each case runs in a subprocess: setup renders and installs the job through the launchctl stand-in, a
listener at the home's socket stands in for launchd, and a ping must come back "via": "launchd".

test_v_setup runs the same tests on the venv's Python. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from _harness import SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_client_home")

from test_s_setup import World    # noqa: E402

PROBE = r'''
import json, os, socket, sys, threading
sys.path.insert(0, sys.argv[1])
from hayfind import client, common as C
out = {"serves": client.serves_this_home(), "launchd": client.use_launchd(), "label": client.LABEL_SERVER,
       "sock": str(C.P.sock)}
if out["launchd"]:
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    os.makedirs(os.path.dirname(str(C.P.sock)), exist_ok=True)
    srv.bind(str(C.P.sock))
    srv.listen(1)

    def answer():
        c, _ = srv.accept()
        buf = b""
        while b"\n" not in buf:
            buf += c.recv(4096)
        req = json.loads(buf.decode())
        c.sendall((json.dumps({"ok": True, "pong": True, "v": 1, "op": req.get("op")}) + "\n").encode())
        c.close()
    t = threading.Thread(target=answer)
    t.start()
    r = client.request("ping", timeout_s=20)
    t.join(10)
    out["via"] = r.get("via")
    out["pong"] = r.get("pong")
print(json.dumps(out))
'''


class TestServesThisHome(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def probe(self, **env):
        env.setdefault("HAYFIND_NO_LAUNCHD", None)
        e = self.w.env(STUB_LOADED="1", **env)
        r = subprocess.run([sys.executable, "-I", "-B", "-c", PROBE, str(SRC)], env=e, capture_output=True,
                           text=True, timeout=120, cwd=self.w.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def install(self, **env):
        r = self.w.setup("--no-deploy", "--load", "server", **env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_non_default_home_reaches_the_agent(self):
        state = os.path.join(self.w.root, "st")
        prof = os.path.join(self.w.root, "p.json")
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1}, f)
        self.install(HAYFIND_HOME=state, HAYFIND_PROFILE=prof)
        got = self.probe(HAYFIND_HOME=state, HAYFIND_PROFILE=prof)
        self.assertEqual((got["serves"], got["launchd"], got["via"], got["pong"]), (True, True, "launchd", True))
        self.assertEqual(got["sock"], os.path.join(state, "run", "server.sock"))

    def test_a_home_reached_through_a_link_is_the_same_home(self):
        state = os.path.join(self.w.root, "st")
        link = os.path.join(self.w.root, "ln")
        self.install(HAYFIND_HOME=state)
        os.symlink(state, link)
        got = self.probe(HAYFIND_HOME=link)
        self.assertEqual((got["serves"], got["launchd"], got["via"]), (True, True, "launchd"))

    def test_the_default_home_reaches_the_agent(self):
        self.install()
        got = self.probe()
        self.assertEqual((got["serves"], got["launchd"], got["via"]), (True, True, "launchd"))

    def test_another_home_never_uses_the_agent(self):
        state = os.path.join(self.w.root, "st")
        other = os.path.join(self.w.root, "other")
        os.mkdir(other, 0o700)
        self.install(HAYFIND_HOME=state)
        got = self.probe(HAYFIND_HOME=other)                      # the agent is loaded, but serves another home
        self.assertEqual((got["serves"], got["launchd"]), (False, False))
        got = self.probe(HAYFIND_HOME=state, HAYFIND_NO_LAUNCHD="1")
        self.assertEqual((got["serves"], got["launchd"]), (True, False))

    def test_the_profiles_prefix_names_the_agent(self):
        prof = os.path.join(self.w.root, "p.json")
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1,
                       "launchd": {"label_prefix": "org.example.test-home"}}, f)
        self.install(HAYFIND_PROFILE=prof)
        got = self.probe(HAYFIND_PROFILE=prof)
        self.assertEqual((got["label"], got["serves"], got["via"]), ("org.example.test-home.server", True, "launchd"))
        got = self.probe()                                        # the default prefix: no such agent installed
        self.assertEqual((got["label"], got["serves"], got["launchd"]),
                         ("io.github.razorii.hayfind.server", False, False))

    def test_a_directly_spawned_server_gets_the_jobs_offline_and_telemetry_variables(self):
        # The server the client starts itself runs as offline, and with telemetry as off, as launchd's server job.
        code = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind import client\n"
                "print(json.dumps(client.spawn_env()))")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(SRC)], env=self.w.env(), capture_output=True,
                           text=True, timeout=120, cwd=self.w.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = json.loads(r.stdout.strip().splitlines()[-1])
        import plistlib
        with open(os.path.join(str(SRC), "hayfind", "launchd", "server.plist.in"), "rb") as f:
            want = plistlib.load(f)["EnvironmentVariables"]
        self.assertTrue({"HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK", "ORT_DISABLE_TELEMETRY"} <= set(want), want)
        for k, v in want.items():
            self.assertEqual(got.get(k), v, k)

    def test_no_plist_or_a_broken_one_serves_nothing(self):
        got = self.probe()
        self.assertEqual((got["serves"], got["launchd"]), (False, False))
        la = os.path.join(self.w.home, "Library", "LaunchAgents")
        os.makedirs(la)
        with open(os.path.join(la, "io.github.razorii.hayfind.server.plist"), "w") as f:
            f.write("not a plist")
        got = self.probe()
        self.assertEqual((got["serves"], got["launchd"]), (False, False))


if __name__ == "__main__":
    unittest.main()
