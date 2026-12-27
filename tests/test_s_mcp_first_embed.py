"""test_s_mcp_first_embed.py: `hayfind mcp`'s search before the first embed, on /usr/bin/python3.

    scripts/run-tests.sh test_s_mcp_first_embed

The tool always asks with fallback_exact, so before the first embed the server answers in exact mode with a note
saying there are no vectors. When those exact words find nothing, the tool says so and names the next step, as the
command line's no-vectors refusal does, instead of suggesting the exact mode it already used. With hits, the
note is shown as before; a search asked in exact mode, or a fallback for another reason, keeps the usual words.
The search server is never reached (client.request answers from the test); invented data only.
"""
from __future__ import annotations

import json
import unittest
from unittest import mock

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_checks as K                     # noqa: E402

from hayfind import common as C             # noqa: E402
from hayfind import config                  # noqa: E402

NOTHING_YET = ("hayfind has no vectors yet, so it searched by exact words, and nothing matched. Its first vectors "
               "are built by `hayfind embed run --full`, run in Terminal with the Mac on power, or, once "
               "`hayfind setup --load all` has loaded the jobs, by its index job while the Mac is idle and on "
               "power. Until then, ask with other exact words: a name, a number or a phrase.")
NOTHING_YET_BY_HAND = ("hayfind has no vectors yet, so it searched by exact words, and nothing matched. Its first "
                       "vectors are built by `hayfind embed run --full`, run in Terminal with the Mac on power. "
                       "Until then, ask with other exact words: a name, a number or a phrase.")
NONE = "No results for that search. Try other words, or mode exact for a name, a number or a phrase."


def scheduled(**schedule):
    """The profile in force with that schedule object."""
    data = {"contract": "profile", "contract_version": 1, "schedule": schedule}
    return mock.patch.object(C, "PROFILE", config.loads(json.dumps(data).encode()))


class TestMcpBeforeTheFirstEmbed(unittest.TestCase):

    def search(self, answer, **args):
        with K.fake_server(answer) as f:
            r = K.call(K.new_server(), "search", dict({"query": "which lantern fits the shed"}, **args))
        return r["result"], K.text_of(r), f.calls

    def test_no_hits_by_exact_words_names_the_next_step(self):
        for note in ("no-vectors; answered in exact mode", "no vectors for m-key yet; answered in exact mode"):
            for mode in ("fast", "full"):
                with scheduled(policy="idle"):
                    res, text, calls = self.search(K.found(mode_used="exact", notes=[note]), mode=mode)
                self.assertTrue(res.get("isError"), text)
                self.assertEqual(text, NOTHING_YET, (note, mode))
                self.assertTrue(calls[0].get("fallback_exact"))

    def test_a_policy_that_never_builds_the_first_vectors_leaves_the_index_job_out(self):
        for policy in ({"policy": "light"}, {"policy": "off"}, {"big": "never", "new": "now"}):
            with scheduled(**policy):
                res, text, _ = self.search(K.found(mode_used="exact", notes=["no-vectors; answered in exact mode"]))
            self.assertTrue(res.get("isError"))
            self.assertEqual(text, NOTHING_YET_BY_HAND, policy)

    def test_at_night_it_names_the_hours(self):
        with scheduled(big="night", new="now", night="23:00-07:00"):
            _, text, _ = self.search(K.found(mode_used="exact", notes=["no-vectors; answered in exact mode"]))
        self.assertEqual(text, NOTHING_YET.replace("while the Mac is idle and on power",
                                                   "at night, 23:00 to 07:00, on power"))

    def test_with_hits_the_note_is_shown_as_before(self):
        res, text, _ = self.search(K.found(K.hit(1, K.SHED, title="Plan for the shed"), mode_used="exact",
                                           notes=["no-vectors; answered in exact mode"]), query="lantern")
        self.assertFalse(res.get("isError"))
        self.assertIn("note: no-vectors; answered in exact mode", text)
        self.assertNotIn("embed run", text)

    def test_other_empty_answers_keep_the_usual_words(self):
        for answer, mode in ((K.found(mode_used="exact"), "exact"),
                             (K.found(mode_used="fast"), "fast"),
                             (K.found(mode_used="exact", notes=["GPU busy; answered in exact mode"]), "full"),
                             (K.found(mode_used="exact", notes=["no vectors for two words yet; answered in exact "
                                                                "mode"]), "full")):
            res, text, _ = self.search(answer, mode=mode)
            self.assertTrue(res.get("isError"))
            self.assertEqual(text, NONE, (answer, mode))


if __name__ == "__main__":
    unittest.main()
