"""_mcp_connect_checks.py: what `hayfind mcp connect claude-desktop` gives for the setup server and as an extension
file, which test_s_mcp_connect (/usr/bin/python3) and test_v_mcp_connect (the venv) both run, each on its own
interpreter.

  * --setup prints the block of the setup server, byte for byte, under a name of its own, and beside the search
    server's block in one settings file both stay; the command it names starts the setup server;
  * --mcpb writes a zip with the manifest and nothing else, the same bytes twice, with the version's three numbers and
    the command and arguments the block has; the other variant's launcher starts that same command; into a terminal it
    writes nothing; the file `hayfind setup` opens lies in a folder only this account can write to;
  * no extension file for a path with ${ in it, which Claude Desktop would fill in;
  * the app's asker goes into the profile once, only for the search server, and a profile that can't be written leaves
    the exit code 0.
Every path here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import io
import json
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from unittest import mock

from _harness import SRC                   # noqa: E402
import _mcp_checks as M                    # noqa: E402  (a scratch state home, as the package wants one)

from hayfind import cli                    # noqa: E402
from hayfind import cmd_mcp as MCP         # noqa: E402
from hayfind import cmd_mcp_setup          # noqa: E402
from hayfind import newcommands as N       # noqa: E402

COMMAND = "/Users/example/.local/bin/hayfind"

SETUP_GOLDEN = """{
  "mcpServers": {
    "hayfind-setup": {
      "command": "/Users/example/.local/bin/hayfind",
      "args": ["mcp", "--setup", "--asker", "claude-desktop"]
    }
  }
}
"""


class Base(M._Base):
    """A `hayfind` command in a throwaway folder, and a profile that knows both apps."""

    def setUp(self):
        super(Base, self).setUp()
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-co-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        self.cmd = self.dir / "a folder" / "hayfind"
        self.cmd.parent.mkdir()
        self.cmd.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(str(self.cmd), 0o755)
        self.profile = M.owners_profile(self, self.dir)
        p = mock.patch.dict(N.UNFINISHED, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def connect(self, *args, argv0=None):
        with mock.patch.object(sys, "argv", [str(self.cmd) if argv0 is None else argv0, "mcp", "connect"]):
            return M.run_cli(["mcp", "connect"] + list(args))

    def askers(self):
        return json.loads(self.profile.read_text(encoding="utf-8"))["log"]["owner_askers"]

    def asker_checks(self, app, *args):
        """`connect ARGS` adds `app` to the profile once, and works when the profile can't be written."""
        with_it = self.connect(*args)
        self.assertEqual(with_it[::2], (0, ""))
        M.owners_profile(self, self.dir, askers=("cli",))
        rc, out, err = self.connect(*args)
        self.assertEqual((rc, out), with_it[:2])
        self.assertEqual(err, M.ASKER_ADDED % (app, self.profile))
        self.assertEqual(self.askers(), ["cli", app])
        self.assertEqual(self.connect(*args), with_it)                          # there already: nothing said
        self.assertEqual(self.askers(), ["cli", app])
        self.profile.write_text("{", encoding="utf-8")                          # one hayfind can't read
        rc, out, err = self.connect(*args)
        self.assertEqual((rc, out), with_it[:2])
        self.assertIn("couldn't add %s to log.owner_askers" % app, err)
        self.assertEqual(self.profile.read_text(encoding="utf-8"), "{")


class SetupBlockChecks(Base):
    def test_the_block_byte_for_byte(self):
        self.assertEqual(MCP.claude_desktop_block(COMMAND, setup=True), SETUP_GOLDEN)
        rc, out, err = self.connect("claude-desktop", "--setup")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out.decode("utf-8"), SETUP_GOLDEN.replace(COMMAND, str(self.cmd)))

    def test_both_blocks_in_one_settings_file(self):
        servers = {}
        for args in ((), ("--setup",)):
            rc, out, _ = self.connect("claude-desktop", *args)
            self.assertEqual(rc, 0)
            servers.update(json.loads(out.decode("utf-8"))["mcpServers"])
        self.assertEqual(servers, {
            "hayfind": {"command": str(self.cmd), "args": ["mcp", "--asker", "claude-desktop"]},
            "hayfind-setup": {"command": str(self.cmd), "args": ["mcp", "--setup", "--asker", "claude-desktop"]}})
        self.assertEqual(MCP.SETUP_SERVER_NAME, cmd_mcp_setup.NAME)             # the name the server gives itself

    def test_each_blocks_command_line_starts_its_own_server(self):
        for setup, line in ((False, None), (True, "mcp --setup")):
            block = json.loads(MCP.claude_desktop_block(COMMAND, setup=setup))["mcpServers"]
            (server,) = block.values()
            a = cli.parser({}).parse_args(server["args"])
            self.assertEqual(N.line(a), line)
            self.assertEqual(a.asker, "claude-desktop")
            self.assertTrue(MCP.ASKER.match(a.asker))

    def test_a_script_that_isnt_executable(self):
        script = self.dir / "libexec-hayfind"
        script.write_text("print()\n", encoding="utf-8")
        with mock.patch.object(sys, "executable", "/opt/example/bin/python3.14"):
            rc, out, _ = self.connect("claude-desktop", "--setup", argv0=str(script))
        self.assertEqual(json.loads(out.decode("utf-8"))["mcpServers"]["hayfind-setup"],
                         {"command": "/opt/example/bin/python3.14",
                          "args": [str(script), "mcp", "--setup", "--asker", "claude-desktop"]})

    def test_no_command_to_name(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.dir / "nothing")}):
            rc, out, err = self.connect("claude-desktop", "--setup", argv0=str(self.dir / "not-there"))
        self.assertEqual((rc, out), (2, b""))
        self.assertIn("full path", err)

    def test_no_asker(self):
        """The setup server runs no searches, so nothing is written or said about them: for its block and for its
        extension file."""
        M.owners_profile(self, self.dir, askers=("cli",))
        before = self.profile.read_bytes()
        for args in (("--setup",), ("--setup", "--mcpb")):
            with self.subTest(args=args):
                rc, _, err = self.connect("claude-desktop", *args)
                self.assertEqual((rc, err, self.profile.read_bytes()), (0, "", before))


MANIFEST = {
    "manifest_version": "0.3", "name": "hayfind", "display_name": "hayfind", "version": "0.1.7",
    "description": "Searches what hayfind has indexed on this Mac. Read-only.",
    "author": {"name": "RazorII", "url": "https://github.com/RazorII"},
    "homepage": "https://github.com/RazorII/hayfind", "license": "MIT",
    "server": {"type": "binary", "entry_point": COMMAND,
               "mcp_config": {"command": COMMAND, "args": ["mcp", "--asker", "claude-desktop"]}},
    "compatibility": {"platforms": ["darwin"]}}
IN_A_TERMINAL = r"""import sys
sys.path.insert(0, %r)
from hayfind import cli, newcommands as N
N.UNFINISHED.clear()
sys.exit(cli.main(["mcp", "connect", "claude-desktop"] + sys.argv[1:]))
"""


def in_a_terminal(code, args, env, answer=None, at="[y/N] "):
    """(exit code, all it wrote) of `code` with a terminal as its stdin, stdout and stderr. `answer` is typed once, at
    the question, or once what it wrote ends with `at`."""
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execve(sys.executable, [sys.executable, "-B", "-c", code] + list(args), env)
        finally:
            os._exit(99)
    said, end = b"", time.monotonic() + 60
    try:
        while time.monotonic() < end:
            if select.select([fd], [], [], 0.2)[0]:
                try:
                    got = os.read(fd, 65536)
                except OSError:
                    break
                if not got:
                    break
                said += got
                if answer is not None and said.endswith(at.encode()):
                    time.sleep(0.4)                      # the terminal's settings change right after the question
                    os.write(fd, answer.encode())
                    answer = None
        else:
            os.kill(pid, 9)
    finally:
        _, status = os.waitpid(pid, 0)
        os.close(fd)
    return (os.WEXITSTATUS(status) if os.WIFEXITED(status) else -os.WTERMSIG(status),
            said.decode("utf-8", "replace").replace("\r\n", "\n"))


class ExtensionChecks(Base):
    def files(self, data):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            return {i.filename: (i.external_attr >> 16, z.read(i)) for i in z.infolist()}

    def manifest(self, data):
        return json.loads(self.files(data)["manifest.json"][1].decode("utf-8"))

    def test_the_manifest(self):
        with mock.patch("hayfind.__version__", "0.1.7"):
            data = MCP.mcpb(COMMAND)
        self.assertEqual(list(self.files(data)), ["manifest.json"])
        self.assertEqual(self.manifest(data), MANIFEST)
        self.assertEqual(MCP.MCPB_VARIANT, "A")

    def test_what_the_command_writes(self):
        rc, out, err = self.connect("claude-desktop", "--mcpb")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(list(self.files(out)), ["manifest.json"])
        rc, block, _ = self.connect("claude-desktop")
        self.assertEqual(self.manifest(out)["server"]["mcp_config"],
                         json.loads(block.decode("utf-8"))["mcpServers"]["hayfind"])
        self.assertEqual(self.manifest(out)["server"]["entry_point"], str(self.cmd))

    def test_the_same_bytes_twice(self):
        for variant in "AB":
            with self.subTest(variant=variant):
                one = MCP.mcpb(COMMAND, variant=variant)
                with mock.patch("time.time", lambda: 4000000000.0), mock.patch("time.localtime", time.gmtime):
                    self.assertEqual(MCP.mcpb(COMMAND, variant=variant), one)
                with zipfile.ZipFile(io.BytesIO(one)) as z:
                    self.assertEqual({i.date_time for i in z.infolist()}, {(1980, 1, 1, 0, 0, 0)})

    def test_a_candidates_version(self):
        for version, want in (("0.1.7rc1", "0.1.7"), ("0.1.7", "0.1.7"), ("0.1.7.dev3", "0.1.7"), ("1.12.30", "1.12.30")):
            with self.subTest(version=version), mock.patch("hayfind.__version__", version):
                self.assertEqual(self.manifest(MCP.mcpb(COMMAND))["version"], want)

    def test_the_setup_servers_own(self):
        rc, out, err = self.connect("claude-desktop", "--setup", "--mcpb")
        self.assertEqual((rc, err), (0, ""))
        got, search = self.manifest(out), self.manifest(self.connect("claude-desktop", "--mcpb")[1])
        self.assertEqual((got["name"], got["display_name"]), ("hayfind-setup", "hayfind setup"))
        self.assertEqual(got["server"]["mcp_config"],
                         {"command": str(self.cmd), "args": ["mcp", "--setup", "--asker", "claude-desktop"]})
        self.assertNotEqual(got["description"], search["description"])
        self.assertEqual({k for k in got if got[k] != search[k]}, {"name", "display_name", "description", "server"})
        self.assertEqual(self.connect("claude-desktop", "--mcpb", "--setup")[1], out)

    def test_a_script_that_isnt_executable(self):
        lead = ["/Users/example/x/libexec-hayfind"]
        got = self.manifest(MCP.mcpb("/usr/bin/python3", lead))["server"]
        self.assertEqual(got, {"type": "binary", "entry_point": lead[0], "mcp_config": {
            "command": "/usr/bin/python3", "args": lead + ["mcp", "--asker", "claude-desktop"]}})

    def test_the_variant_with_a_launcher(self):
        """It is run here as Claude Desktop would, against a command whose path a shell would trip over."""
        odd = self.dir / "it's $(a) \"folder\"; `x`" / "hayfind"
        odd.parent.mkdir()
        odd.write_text("#!/bin/sh\nprintf '%s\\n' \"$0\" \"$@\"\n", encoding="utf-8")
        os.chmod(str(odd), 0o755)
        for lead in ((), ("/a b/it's",)):
            with self.subTest(lead=lead), mock.patch.object(MCP, "MCPB_VARIANT", "B"):
                files = self.files(MCP.mcpb(str(odd), lead))
                self.assertEqual(list(files), ["manifest.json", "server/hayfind-mcp"])
                self.assertEqual(files["server/hayfind-mcp"][0] & 0o777, 0o755)
                server = json.loads(files["manifest.json"][1].decode("utf-8"))["server"]
                self.assertEqual(server, {"type": "binary", "entry_point": "server/hayfind-mcp", "mcp_config": {
                    "command": "${__dirname}/server/hayfind-mcp", "args": ["mcp", "--asker", "claude-desktop"]}})
                launcher = self.dir / "launcher"
                launcher.write_bytes(files["server/hayfind-mcp"][1])
                os.chmod(str(launcher), 0o755)
                r = subprocess.run([str(launcher)] + server["mcp_config"]["args"], stdout=subprocess.PIPE,
                                   stdin=subprocess.DEVNULL, timeout=60)
                self.assertEqual(r.stdout.decode("utf-8").splitlines(),
                                 [str(odd)] + list(lead) + ["mcp", "--asker", "claude-desktop"])

    def test_into_a_terminal(self):
        env = dict(os.environ, HAYFIND_PROFILE=str(self.profile))
        before = self.profile.read_bytes()
        for args, line in ((("--mcpb",), "hayfind: " + MCP.TEXT_MCPB_TERMINAL + "\n"),
                           (("--mcpb", "--setup"), "hayfind: " + MCP.TEXT_MCPB_TERMINAL_SETUP + "\n")):
            with self.subTest(args=args):
                self.assertEqual(in_a_terminal(IN_A_TERMINAL % str(SRC), args, env), (2, line))
        self.assertEqual(self.profile.read_bytes(), before)
        self.assertEqual(MCP.TEXT_MCPB_TERMINAL, "--mcpb writes a zip file: send it to a file, as in `hayfind mcp connect "
                                                 "claude-desktop --mcpb > hayfind.mcpb`")

    def test_no_command_to_name(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.dir / "nothing")}):
            rc, out, err = self.connect("claude-desktop", "--mcpb", argv0=str(self.dir / "not-there"))
        self.assertEqual((rc, out), (2, b""))
        self.assertIn("full path", err)

    def test_a_path_claude_desktop_would_change(self):
        """It fills in ${…} in a manifest, so the command would be another one."""
        odd = self.dir / "a ${HOME} folder" / "hayfind"
        odd.parent.mkdir()
        shutil.copy2(str(self.cmd), str(odd))
        for more in ((), ("--setup",)):
            with self.subTest(more=more):
                self.assertEqual(self.connect("claude-desktop", "--mcpb", *more, argv0=str(odd)), (
                    2, b"", "hayfind: hayfind's path holds \"${\", which Claude Desktop reads as a placeholder, so there "
                            "can't be an extension for it\n"))
        with self.assertRaises(MCP.ConnectError):
            MCP.mcpb("/usr/bin/python3", ["/x/${y}/hayfind"])
        self.assertIn(str(odd), json.loads(self.connect("claude-desktop", argv0=str(odd))[1].decode("utf-8"))[
            "mcpServers"]["hayfind"]["command"])                                 # the printed block still works
        self.assertEqual(list(self.files(MCP.mcpb("/x/a $ {b}/hayfind"))), ["manifest.json"])

    def test_the_asker(self):
        self.asker_checks("claude-desktop", "claude-desktop", "--mcpb")

    def opened(self, folder, setup=False):
        """open_extension with a stand-in for /usr/bin/open: (what it returned, the stand-in's arguments or None)."""
        opener, seen = self.dir / "open", self.dir / "seen"
        opener.write_text("#!/bin/sh\nprintf '%%s\\n' \"$@\" > '%s'\n" % seen, encoding="utf-8")
        os.chmod(str(opener), 0o755)
        if seen.exists():
            seen.unlink()
        with mock.patch.object(sys, "argv", [str(self.cmd)]):
            got = MCP.open_extension(folder, setup, dict(os.environ, _HAYFIND_OPEN=str(opener)))
        return got, seen.read_text(encoding="utf-8").splitlines() if seen.exists() else None

    def test_opening_it(self):
        """With Claude Desktop, whatever app the file's kind belongs to; the folder is made for this account only."""
        at = self.dir / "made" / "extensions"
        for setup, name in ((False, "hayfind.mcpb"), (True, "hayfind-setup.mcpb")):
            for _ in range(2):                                                   # the second time over the first file
                self.assertEqual(self.opened(at, setup),
                                 (True, ["-b", "com.anthropic.claudefordesktop", str(at / name)]))
                self.assertEqual((at / name).read_bytes(), MCP.mcpb(str(self.cmd), setup=setup))
                self.assertEqual(os.stat(str(at / name)).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(str(at)).st_mode & 0o777, 0o700)
        self.assertEqual(sorted(os.listdir(str(at))), ["hayfind-setup.mcpb", "hayfind.mcpb"])
        with mock.patch.object(sys, "argv", [str(self.cmd)]):
            self.assertFalse(MCP.open_extension(at, False, dict(os.environ)))      # no stand-in: nothing is opened

    def test_a_relative_folder(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.dir))
        self.assertEqual(self.opened("-R"), (True, ["-b", "com.anthropic.claudefordesktop",
                                                    str(self.dir / "-R" / "hayfind.mcpb")]))

    def test_a_folder_others_can_write_to(self):
        mine = self.dir / "mine"
        mine.mkdir(mode=0o700)
        link, dangling, file = (self.dir / x for x in ("link", "dangling", "file"))
        os.symlink(str(mine), str(link))
        os.symlink(str(self.dir / "nothing"), str(dangling))
        file.write_text("x", encoding="utf-8")
        shared = {}
        for mode in (0o720, 0o702, 0o1777):
            shared[mode] = self.dir / ("%o" % mode)
            shared[mode].mkdir()
            os.chmod(str(shared[mode]), mode)
        for at in [link, dangling, file] + list(shared.values()):
            with self.subTest(folder=at), self.assertRaises(MCP.ConnectError) as e:
                self.opened(at)
            self.assertIn(str(at), str(e.exception))
        with mock.patch.object(MCP.os, "getuid", lambda: os.stat(str(mine)).st_uid + 1), \
                self.assertRaises(MCP.ConnectError):
            self.opened(mine)                                                    # another account's
        self.assertFalse((self.dir / "seen").exists())
        self.assertEqual([os.listdir(str(x)) for x in [mine] + list(shared.values())], [[]] * 4)
        self.assertFalse((self.dir / "nothing").exists())
        self.assertEqual(self.opened(mine)[0], True)

    def test_a_file_that_lies_there_already(self):
        """A link under the extension's name is replaced, not followed; one under the name it's written with first, if
        somebody guessed it, stops hayfind, and what it points to stays as it was."""
        at, kept = self.dir / "mine", self.dir / "kept"
        at.mkdir(mode=0o700)
        kept.write_text("kept", encoding="utf-8")
        os.symlink(str(kept), str(at / "hayfind.mcpb"))
        self.assertTrue(self.opened(at)[0])
        self.assertFalse(os.path.islink(str(at / "hayfind.mcpb")))
        import secrets
        with mock.patch.object(secrets, "token_hex", lambda n: "guessed"):
            for lay in (lambda p: os.symlink(str(kept), p), lambda p: shutil.copy(str(kept), p)):
                lay(str(at / ".hayfind.mcpb.guessed"))
                with self.assertRaises(FileExistsError):
                    self.opened(at)
                self.assertFalse((self.dir / "seen").exists())
                self.assertEqual((at / ".hayfind.mcpb.guessed").read_text(encoding="utf-8"), "kept")
                (at / ".hayfind.mcpb.guessed").unlink()
        self.assertEqual(kept.read_text(encoding="utf-8"), "kept")
        self.assertNotEqual(secrets.token_hex(16), secrets.token_hex(16))


HELP = {
    (): "Print the settings an app needs to start `hayfind mcp`, with this Mac's full path of the hayfind command. "
        "hayfind never edits another app's files: Claude Desktop installs the extension itself, and Osaurus applies "
        "its document with its own command.",
    ("claude-desktop",): "Print the mcpServers block for Claude Desktop's configuration file, or with --mcpb an "
                         "extension file Claude Desktop installs.",
    ("osaurus",): "Print a document for `osaurus config plan` and `apply`: the hayfind MCP server and a hayfind agent "
                  "with only its three tools; for a model in Ollama, also the Ollama provider, the model defaults and "
                  "thinking off. With --apply, Osaurus applies it."}


class HelpChecks(Base):
    def test_the_descriptions(self):
        for args, text in HELP.items():
            with self.subTest(args=args):
                rc, out, _ = self.connect(*args, "-h")
                self.assertEqual(rc, 0)
                self.assertIn(text, " ".join(out.decode("utf-8").split()))
        with mock.patch.dict(N.UNFINISHED, {"mcp connect claude-desktop --mcpb": "x", "mcp connect osaurus --apply": "x"}):
            for args in HELP:                                                    # not offered, so not named
                out = self.connect(*args, "-h")[1].decode("utf-8")
                self.assertNotIn("--mcpb", out)
                self.assertNotIn("--apply", out)
