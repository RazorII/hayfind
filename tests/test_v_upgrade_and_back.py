"""test_v_upgrade_and_back.py: an installed 0.1.6 upgraded to this version, taken back to 0.1.6 and forward again.

    HAYFIND_TEST_OLD_WHEEL=/path/to/hayfind-0.1.6-py3-none-any.whl scripts/run-tests.sh 'test_v_upgrade_*'

One test a step about the index of _upgrade_harness.STEPS (its docstring says what runs, on what, and how a step waits
for a unit that isn't built); those about the profile are in test_v_upgrade_settings, those about folders in
test_v_upgrade_folders. Without the wheel the steps skip; HAYFIND_TEST_KEEP_HOME=1 leaves each step's home for looking
at; HAYFIND_RELEASE_STRICT=1 turns every skip into a failure. A few minutes with the wheel.
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from _harness import PKG, require_temp_home   # noqa: E402

require_temp_home("test_v_upgrade_and_back")

import _upgrade_harness as H   # noqa: E402

TestUpgradeAndBack = H.test_case(H.INDEX, "TestUpgradeAndBack", __name__)


class TestTheHarness(unittest.TestCase):
    """What the harness itself promises; needs no wheel."""

    def tree(self):
        d = Path(tempfile.mkdtemp(prefix="hf-uh-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(d), True)
        for name in ("collect.py", "scheduler.py"):
            shutil.copy(str(PKG / name), str(d / name))
        return d

    def test_a_step_starts_to_count_when_its_last_unit_is_in_the_tree(self):
        step = H.Step("made_up", "a made-up step", ("RW", "N1a"), None, H.INDEX)
        d = self.tree()
        self.assertEqual(H.missing_units(step, d), ["RW", "N1a"])
        (d / "profile_store.py").write_text("")
        self.assertEqual(H.missing_units(step, d), ["N1a"])
        (d / "readers").mkdir()
        (d / "readers" / "names.py").write_text("")
        self.assertEqual(H.missing_units(step, d), [])

    def test_a_command_counts_as_built_once_newcommands_has_it_finished(self):
        d = self.tree()
        self.assertFalse(H._built(d, "exclude"))                                     # no such file
        for unfinished, want in (('{"exclude": "RP"}', False), ("{}", True)):
            (d / "newcommands.py").write_text('BODIES = {"exclude": "a:b"}\nUNFINISHED = %s\n' % unfinished)
            self.assertEqual(H._built(d, "exclude"), want)
        self.assertFalse(H._built(d, "exclude", "apps off"))                         # a line it doesn't know

    def test_the_list_names_every_waiting_step_and_exits_1_until_there_is_none(self):
        made_up = [H.Step("ready", "a step that runs", (), None, H.INDEX),
                   H.Step("later", "a step that waits", ("XX",), None, H.INDEX)]
        for there in (False, True):
            unit = H.Unit("a made-up unit", "a made-up sign", lambda p, there=there: there)
            out = io.StringIO()
            with mock.patch.object(H, "STEPS", made_up), mock.patch.dict(H.UNITS, {"XX": unit}), \
                    mock.patch.object(H, "going_back_lines", lambda: ["a", "b", "c"]), contextlib.redirect_stdout(out):
                rc = H.main(["--waiting"])
            self.assertEqual(rc, 0 if there else 1)
            self.assertEqual("later: a step that waits" in out.getvalue(), not there)
            self.assertNotIn("ready", out.getvalue())

    def test_print_what_still_waits(self):
        """The list, on every run, so nobody has to remember to ask for it; a failure once it has to be empty."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = H.main(["--waiting"])
        sys.stderr.write("\n" + out.getvalue())
        self.assertEqual(rc, 1 if H.waiting() or H.going_back_lines() is None else 0)
        if os.environ.get(H.STRICT_VAR) == "1":
            self.assertEqual(rc, 0, "steps still wait, or docs/upgrading.md doesn't say how to go back:\n"
                             + out.getvalue())

    def test_the_removal_counts_as_built_wherever_its_clean_up_stands(self):
        d = self.tree()
        self.assertFalse(H.UNITS["RR"].present(d))
        (d / "cleanup.py").write_text("db.execute(\"INSERT INTO fts(fts) VALUES('rebuild')\")\n")
        self.assertTrue(H.UNITS["RR"].present(d))

    def test_the_text_for_going_back_has_to_be_there_once_a_file_for_it_is_written(self):
        d = self.tree()
        readme = d / "README.md"
        cp = "cp ~/.hayfind/the-file.json ~/.config/hayfind/profile.json"
        part = "# hayfind\n\n%s\n\nText.\n\n```\n%s\n```\n\n## Next\n"
        self.assertIsNone(H.going_back_lines(d, readme))                             # the harness's own commands
        (d / "profile_store.py").write_text("")
        good = part % (H.GOING_BACK, "\n".join((cp, H.UV_LINE, H.SETUP_LINE, H.DELETES_LINE)))
        for text in ("# hayfind\n", good.replace("Going back", "Return"), part % (H.GOING_BACK, cp),
                     good.replace("```", ""), good.replace("\n" + H.DELETES_LINE, "")):
            readme.write_text(text)
            with self.assertRaises(H.StepFailed):
                H.going_back_lines(d, readme)
        readme.write_text(good)
        self.assertEqual(H.going_back_lines(d, readme), [cp, H.UV_LINE, H.SETUP_LINE, H.DELETES_LINE])

    def test_an_answer_of_the_other_version_fails_whoever_gave_it(self):
        """Two versions made of this tree, one of them with a line more: an answer of the wrong server, job or program
        never passes for the asking version's."""
        d = self.tree()
        with zipfile.ZipFile(str(d / "other.whl"), "w") as z:
            for f in sorted(PKG.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts:
                    z.writestr("hayfind/" + f.relative_to(PKG).as_posix(),
                               f.read_bytes() + (b"\n# another version\n" if f.name == "__init__.py" else b""))
        w = H.World(d / "other.whl")
        self.addCleanup(w.close)
        w.write_documents()
        w.new.setup("--root", str(w.home / H.KITCHEN), "--load", "all")
        w.new.collect()
        w.new.embed()
        question = H.ASK[H.KITCHEN + "/kettle.md"]
        self.assertTrue(w.new.finds(question))
        self.assertIs(w.server_owner(), w.new)
        with self.assertRaisesRegex(H.StepFailed, "a mix-up of versions.*the server of this version"):
            w.old.cli("search", question, "--json")                                  # asked without its own deploy
        self.assertTrue(w.old.finds(question))                                       # asked as the steps ask
        self.assertIs(w.server_owner(), w.old)
        with self.assertRaisesRegex(H.StepFailed, "a mix-up of versions.*the program of this version"):
            w.old.tick()                                                             # the installed job is the other's
        with self.assertRaisesRegex(H.StepFailed, "a mix-up of versions.*the program of no version known here"):
            w.old._run(["/bin/echo", "ok"], "(a stranger)")
        w.old.cli("deploy").ok()
        there = w.state / "code" / "hayfind" / "__init__.py"                         # a deploy whose record is right
        self.assertIs(w.owner(w.state / "code"), w.old)                              # and whose files are not
        there.parent.chmod(0o700)
        there.unlink()
        shutil.copy(str(w.new.package / "__init__.py"), str(there))
        self.assertIsNone(w.owner(w.state / "code"))

    def test_another_wheel_is_refused(self):
        p = self.tree() / "hayfind-0.1.6-py3-none-any.whl"
        p.write_bytes(b"another wheel")
        with self.assertRaisesRegex(H.StepFailed, "isn't the published 0.1.6 wheel"):
            H.check_wheel(str(p))


if __name__ == "__main__":
    unittest.main()
