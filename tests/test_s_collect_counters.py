"""test_s_collect_counters.py: the collect counters status passes on (docs/contracts.md 4.6, sources.STAT_KEYS).

A collect run's stats keep every counter it writes, but status (and the owner's status over the socket) shows only
the names sources.STAT_KEYS lists for the kind, plus the access and redaction prefixes. Two counters came after
that list was written: forgotten_skipped (what a reader yielded that the owner forgot) and roots_unreachable (the
roots a collect couldn't reach). Both reach status now; a name nobody lists still doesn't.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from _harness import SRC, require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_s_collect_counters")

from hayfind import sources as S         # noqa: E402

CHILD = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C, cmd_status
db = C.open_index()
stats = {"docs_changed": 1, "forgotten_skipped": 2, "roots_unreachable": 1, "access.file": "ok", "not_listed": 5}
db.execute("INSERT INTO runs(run_id, kind, started, ended, ok, stats) VALUES ('collect-1', 'collect', "
           "'2026-11-18T03:00:00+00:00', '2026-11-18T03:01:00+00:00', 1, ?)", (json.dumps(stats),))
db.commit()
db.close()
print(json.dumps(cmd_status.gather_status(scan=False, server=False)["runs"]["collect"]["stats"], sort_keys=True))
"""


class TestCollectCounters(unittest.TestCase):
    def test_both_follow_the_old_names(self):
        keys = S.STAT_KEYS["collect"]
        self.assertEqual(keys[-18:], ("forgotten_skipped", "roots_unreachable", "roots_denied", "roots_refused",
                                     "cant_tell", "docs_kept_left_out", "docs_removed", "pages_removed",
                                     "docs_refused", "chats_kept_left_out", "clean_up_due",
                                     "names_added", "names_removed", "names_withheld", "truncated", "put_aside", "left",
                                     "not_looked"))
        self.assertEqual(len(set(keys)), len(keys))

    def test_status_shows_them(self):
        tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-cc-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(tmp), True)
        home, state = tmp / "home", tmp / "state"
        for d in (home, state):
            d.mkdir(mode=0o700)
        prof = tmp / "profile.json"
        prof.write_text(json.dumps({"contract": "profile", "contract_version": 1}))
        env = {"HOME": str(home), "HAYFIND_HOME": str(state), "HAYFIND_PROFILE": str(prof), "PATH": "/usr/bin:/bin",
               "HAYFIND_FAKE_MODELS": "1", "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_DRY_MAIL": "1"}
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", CHILD, str(SRC)], env=env, capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(json.loads(r.stdout), {"docs_changed": 1, "forgotten_skipped": 2, "roots_unreachable": 1,
                                                "access.file": "ok"})


if __name__ == "__main__":
    unittest.main()
