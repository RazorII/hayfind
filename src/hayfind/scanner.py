"""scanner.py: the program that looks for secrets in staged files: which it is, how it's called, how its report reads.

Betterleaks where it is installed, gitleaks until then; the same rules for both (redact_rules). redact.py knows neither
by name: it stages files called N.txt, calls run() and reads positions counted the way gitleaks 8.30.1 counts them,
which redact's docstring describes. What is particular to one program is all in this file.

Which one (pick): the program the profile names (tools.betterleaks, then tools.gitleaks), else a Betterleaks found where
hayfind looks for its tools (common.tool), else a gitleaks found there. A program that is named and isn't there is not
replaced by another: the scan refuses, and nothing is stored.

What Betterleaks does otherwise than gitleaks, measured on 2.0.3 (tests/test_s_scanner.py):
  * its columns count from 1 on every line; gitleaks' count one more on every line but the first.
  * a match that begins with line breaks is reported from the first of them, but its end column is short by as many;
    an end column that comes to 0 isn't in the report. run() reads the staged file there, counts them in, and lets the
    finding begin after them, as gitleaks' does, so that they stay in the text. (Line breaks at a match's end aren't
    counted either: no secret's character is among them.)
  * it takes a text that begins like an archive for one and reads nothing of it, unless told to open none.
  * it reads nothing under a folder named node_modules and a few more, and rates a find under "test" or "docs" lower.
    run() names the staged folder from the scan's own, so that where hayfind keeps its state changes nothing.
  * --redact puts REDACTED for what was found wherever the report has the same characters, in the file's name and the
    rule's too: after a find of "x" or "password" nobody can tell which file or rule it was. So it isn't asked for, and
    its report, which then holds every find in plain, is never a file: it comes through a pipe (-o -), and run() reads
    places from it, never what was found.

No network. Betterleaks can ask a service whether a key it found is still good, or take it back there. It's never told
to, by a flag or by what the environment holds, and it runs behind a wall (_walled) that refuses it the network, any
other program and every file to write. A process in a sandbox can't put another one up: there the one hayfind runs in
has to refuse the network already. Whoever runs hayfind in one that doesn't sees collect end with exit 1 and the
sentence of OTHER_SANDBOX, and nothing is stored; gitleaks, named in the profile, needs no wall. One that refuses the
network but for a few hosts counts as refusing it: the system tells no more. What keeps Betterleaks from those is that
it's told to ask nobody (--validate=false, --analyze=false) and gets no proxy's address. The config is named outright,
and nothing a folder or a text holds (.betterleaks.toml, .gitleaks.toml, .betterleaksignore, .gitleaksignore, a
`betterleaks:allow` or `gitleaks:allow` in a line) changes what is found.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import ctypes
import json
import os
import re
import subprocess

from hayfind import common as C
from hayfind import redact_rules as R

GITLEAKS, BETTERLEAKS = "gitleaks", "betterleaks"
# The version of each that redact's bounds were read from and its positions measured on (redact, "big items").
MEASURED = {GITLEAKS: "8.30.1", BETTERLEAKS: "2.0.3"}
FOUND = 77                              # the exit code Betterleaks is told to give when it found something
MAX_MEGABYTES = "5"                     # both skip a larger file; redact.MAX_ITEM_BYTES is under it
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
NOWHERE = "/var/empty"                  # the folder of a run that needs none
_WALL = ('(version 1)(allow default)(deny network*)(deny file-write*)(allow file-write* (literal "/dev/null"))'
         '(deny process-exec*)(allow process-exec* (literal (param "PROGRAM")))')
OTHER_SANDBOX = ("hayfind runs in a sandbox that allows the network, so Betterleaks can't be kept from it: nothing is "
                 "stored. Run hayfind outside that sandbox")


class SecretScanError(Exception):
    pass


def _why(e):
    """What an error of a scan says in ours. Neither its own text nor itself (raised `from None`): either may hold what
    the scanner printed, and a find with it."""
    if isinstance(e, subprocess.TimeoutExpired):
        return "it took longer than %d seconds" % e.timeout
    return (isinstance(e, OSError) and e.strerror) or type(e).__name__


def _sandbox_check():
    f = ctypes.CDLL("/usr/lib/libSystem.B.dylib").sandbox_check
    f.argtypes, f.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int], ctypes.c_int
    return f


def _in_a_sandbox():
    """(whether this process runs in a sandbox, whether that one refuses the network)."""
    check = _sandbox_check()
    return check(os.getpid(), None, 0) != 0, check(os.getpid(), b"network-outbound", 0) != 0


def _walled(cmd):
    """cmd, to run behind the wall. Raises SecretScanError where there can't be one."""
    try:
        inside, refused = _in_a_sandbox()
    except (OSError, AttributeError) as e:
        raise SecretScanError("can't tell whether a sandbox is there: %s" % e)
    if inside:
        if refused:
            return cmd
        raise SecretScanError(OTHER_SANDBOX)
    program = os.path.realpath(cmd[0])
    return [SANDBOX_EXEC, "-D", "PROGRAM=" + program, "-p", _WALL, program] + cmd[1:]


def _bare(env, home):
    """Betterleaks' environment: these four and nothing else, so no proxy, no token and none of its own variables. Its
    home is the scan's folder: whatever it might look for there isn't the user's."""
    return {"PATH": env.get("PATH", "/usr/bin:/bin"), "LANG": env.get("LANG", "en_US.UTF-8"), "HOME": home,
            "TMPDIR": home}


def _whole(v):
    """A number of the report as an int; not True, a fraction or a text."""
    if type(v) is not int:
        raise ValueError(v)
    return v


def _item(path):
    m = re.fullmatch(r"([0-9]+)\.txt", os.path.basename(path))
    if not m:
        raise ValueError("not a staged file")
    return int(m.group(1))


class _Breaks(object):
    """How many line breaks stand one after another at a place of a staged file."""

    def __init__(self, folder):
        self._dir, self._idx, self._lines = folder, None, None

    def at(self, idx, line, column):
        if self._idx != idx:
            with open(os.path.join(self._dir, "%d.txt" % idx), "rb") as f:
                self._lines = f.read().split(b"\n")
            self._idx = idx
        lines, n = self._lines, 0
        if not 1 <= line <= len(lines) or column != len(lines[line - 1]) + 1:
            return 0
        while line - 1 + n < len(lines) - 1 and (n == 0 or not lines[line - 1 + n]):
            n += 1
        return n


class Scanner(object):
    """One of the two programs, at `path`."""
    _versions = {}                      # path -> what its `version` printed, once per process

    def __init__(self, name, path):
        self.name, self.path, self.measured = name, path, MEASURED[name]

    def __repr__(self):
        return "Scanner(%r, %r)" % (self.name, self.path)

    def there(self):
        return os.path.isfile(self.path) and os.access(self.path, os.X_OK)

    def rules(self):
        """hayfind's rules in the form this program reads, as the config of a scan (without the canary's)."""
        return R.render_betterleaks() if self.name == BETTERLEAKS else R.render_toml()

    def version(self, env):
        """What its `version` prints (8.30.1 prints "8.30.1"), asked once per path and process; "" when it won't say."""
        if self.path not in self._versions:
            try:
                cmd = [self.path, "version"]
                if self.name == BETTERLEAKS:
                    cmd, env = _walled(cmd), _bare(env, NOWHERE)
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, env=env)
                self._versions[self.path] = r.stdout.strip() if r.returncode == 0 else ""
            except (OSError, ValueError, subprocess.SubprocessError, SecretScanError):
                self._versions[self.path] = ""
        return self._versions[self.path]

    def state(self, env):
        """What a stored text's scan depends on beside hayfind's own code: another value, and a text that couldn't be
        scanned is worth another try (collect._Aside)."""
        now = (self.version(env), self.rules())
        return now if self.name == GITLEAKS else (self.name,) + now

    def run(self, work, in_dir, extra, timeout, env):
        """The findings in the files of in_dir by item index (the file's number), read in at most `timeout` seconds
        under hayfind's rules and `extra` (the canary's): {"rule", "sl", "sc", "el", "ec"} in gitleaks' lines and
        columns, and "decoded": True for one made in decoded text. Raises SecretScanError."""
        if not self.there():
            raise SecretScanError("%s is missing at %s: refusing to store unscanned text" % (self.name, self.path))
        cfg = os.path.join(work, "rules.toml")
        if not os.path.exists(cfg):
            with open(cfg, "w", encoding="utf-8") as f:
                f.write(self.rules() + ("\n" + extra if extra else ""))
        rep = os.path.join(work, "%s-%s.json" % (self.name, os.path.basename(in_dir)))       # gitleaks' alone
        cmd, env, codes = self._command(work, in_dir, cfg, rep, env)
        try:
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=timeout, cwd=work, env=env)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            raise SecretScanError("%s didn't run: %s" % (self.name, _why(e))) from None
        if r.returncode not in codes:                    # what it printed may hold a find: only its exit code is told
            raise SecretScanError("%s failed (exit %d)" % (self.name, r.returncode))
        try:
            if self.name == GITLEAKS:
                with open(rep, encoding="utf-8") as f:
                    res = json.load(f)
            else:
                res = json.loads(r.stdout)
        except (OSError, ValueError) as e:
            raise SecretScanError("%s left no readable report: %s" % (self.name, _why(e))) from None
        if self.name == GITLEAKS:
            return self._read_gitleaks(res)
        out = self._read_betterleaks(res, in_dir)
        if bool(out) != (r.returncode == FOUND):
            raise SecretScanError("betterleaks' report and its exit code (%d) don't agree" % r.returncode)
        return out

    def _command(self, work, in_dir, cfg, rep, env):
        """(the command, its environment, the exit codes of a scan that went through)."""
        if self.name == GITLEAKS:
            ign = os.path.join(work, "no-ignore")
            os.makedirs(ign, exist_ok=True)
            return [self.path, "dir", in_dir, "--config", cfg, "--report-format", "json", "--report-path", rep,
                    "--redact=100", "--no-banner", "--exit-code", "0", "--max-target-megabytes", MAX_MEGABYTES,
                    "--log-level", "error",
                    "--ignore-gitleaks-allow",      # a transcript that quotes "gitleaks:allow" must not silence a line
                    "--gitleaks-ignore-path", ign], env, (0,)       # and no .gitleaksignore from anywhere else
        cmd = [self.path, "fs", os.path.relpath(in_dir, work), "--config", cfg, "-o", "-", "-s", "--no-banner",
               "--exit-code=%d" % FOUND, "--log-level", "error", "--no-allow-signatures", "--validate=false",
               "--analyze=false", "--max-archive-depth=0", "--max-target-megabytes=" + MAX_MEGABYTES]
        return _walled(cmd), _bare(env, work), (0, FOUND)

    @staticmethod
    def _read_gitleaks(res):
        if res is None:
            res = []
        if not isinstance(res, list):
            raise SecretScanError("gitleaks' report isn't a list")
        out = collections.defaultdict(list)
        for g in res:
            try:
                idx = int(os.path.basename(g["File"]).split(".", 1)[0])
                f = {"rule": str(g["RuleID"]), "sl": int(g["StartLine"]), "sc": int(g["StartColumn"]),
                     "el": int(g["EndLine"]), "ec": int(g["EndColumn"])}
                if f["sl"] > 1 and f["sc"] == 1 and f["rule"] != R.CANARY_RULE:
                    # Its match begins with the line break before this line, and its end is counted without that one.
                    f.update(sc=2, ec=f["ec"] + 1)
                if any(str(x).startswith("decoded:") for x in (g.get("Tags") or [])):
                    f["decoded"] = True
            except (KeyError, TypeError, ValueError):
                raise SecretScanError("gitleaks' report has a finding this code can't read") from None
            out[idx].append(f)
        return out

    @staticmethod
    def _read_betterleaks(res, in_dir):
        try:
            state, rows = res["scan"]["state"], res["findings"]
        except (KeyError, TypeError):
            raise SecretScanError("betterleaks' report isn't one this hayfind reads") from None
        if state != "complete" or not isinstance(rows, list):
            raise SecretScanError("betterleaks didn't finish its scan")
        got = []
        for g in rows:
            try:
                at = g["location"]
                got.append((_item(at["path"]), R.public_name(g["rule_id"]), _whole(at["start_line"]),
                            _whole(at["start_column"]), _whole(at["end_line"]), _whole(at.get("end_column", 0)),
                            bool(g.get("encodings"))))
            except (KeyError, TypeError, ValueError, AttributeError):
                raise SecretScanError("betterleaks' report has a finding this code can't read") from None
        breaks, out = _Breaks(in_dir), collections.defaultdict(list)
        for idx, rule, sl, sc, el, ec, decoded in sorted(got):
            if el > sl:
                try:
                    n = breaks.at(idx, sl, sc)
                except OSError as e:
                    raise SecretScanError("betterleaks reported a file that can't be read: %s" % _why(e)) from None
                ec += n
                if n and sl + n <= el and not decoded and rule != R.CANARY_RULE:
                    sl, sc = sl + n, 1
            f = {"rule": rule, "sl": sl, "sc": sc + (sl > 1), "el": el, "ec": ec + (el > 1)}
            if decoded:
                f["decoded"] = True
            out[idx].append(f)
        return collections.defaultdict(list, {idx: _one_each(sorted(fs, key=_place)) for idx, fs in out.items()})


def _place(f):
    return f["rule"], f["sl"], f["sc"], f["el"], f["ec"]


def _one_each(fs):
    """One file's findings, in order, without the same one twice: where a rule of Betterleaks' and the one of gitleaks'
    kept under the same name (redact_rules.public_name) report places that overlap, the place both make together."""
    out, last = [], {}
    for f in fs:                                         # sorted by rule, then by where it begins
        k = f["rule"], f.get("decoded", False)
        g = last.get(k)
        if g is not None and f["rule"] != R.CANARY_RULE and (f["sl"], f["sc"]) <= (g["el"], g["ec"]):
            if (f["el"], f["ec"]) > (g["el"], g["ec"]):
                g.update(el=f["el"], ec=f["ec"])
        else:
            last[k] = f
            out.append(f)
    return out


def pick():
    """The scanner this process uses (the module's docstring)."""
    for name in (BETTERLEAKS, GITLEAKS):
        if C.SETTINGS.get("tools." + name):
            return Scanner(name, C.tool(name))
    for name in (BETTERLEAKS, GITLEAKS):
        s = Scanner(name, C.tool(name))
        if s.there():
            return s
    return s
