"""test_v_first_embed.py: a search before the first embed, and an embed that waits for the GPU.

    scripts/run-tests.sh test_v_first_embed

Before the main space holds any vector, the server answers a search by meaning no-vectors before it takes the
GPU lock or loads a model (Server.vectors_missing), so the lock stays free and an embed started right after runs
at once; once vectors exist, the same server loads and answers as before. An embed run that has to wait says who
holds the GPU, by role and pid only. Fake models only (HAYFIND_FAKE_MODELS=1); the worlds, the server and the
embed children are test_v_server's (its Tree), each in its own temp tree under /tmp.
"""
from __future__ import annotations

import unittest

import test_v_server as V                  # noqa: E402  (its temp tree, Tree and holder; sets the env up)
from test_v_server import C, G, M          # noqa: E402

from hayfind import cmd_search             # noqa: E402

NO_VECTORS = {"ok": False, "error": "no-vectors", "detail": "no vectors for %s yet" % M.MAIN}


class TestASearchBeforeTheFirstEmbed(V.Base):

    def assert_gpu_free(self, st):
        self.assertEqual(st["loaded"], {"embedder": None, "reranker": None}, "no model loaded")
        self.assertIsNone(st["gpu_owner"], "the server never took the GPU lock")
        self.assertTrue(G.wait_free(0), "the GPU lock is free")
        self.assertFalse(C.GPU.owner.exists(), "no owner label was written")

    def test_a_search_before_the_first_embed_leaves_the_gpu_free_and_an_embed_runs_at_once(self):
        w = self.w
        w.standard()
        p = w.server()
        for mode in ("fast", "full"):
            self.assertEqual(w.search("which butter churn fits the pantry", mode=mode), NO_VECTORS)
        self.assert_gpu_free(w.ask({"v": 1, "op": "status"}))
        self.assertTrue(cmd_search.NO_VECTORS_YET.fullmatch(NO_VECTORS["detail"]), "the refusal naming the next step")
        self.assertIsNone(p.poll(), "the server stays up for exact searches and the rest")
        code, err = w.embed("--model", "main", "--wait-gpu", "0.05")       # held, it would wait 3 s and exit 5
        self.assertEqual(code, 0, err)
        self.assertNotIn("waiting for the GPU", err, "it never waited")
        self.assertEqual(w.vid_count(), w.n_chunks())
        r = w.search("which butter churn fits the pantry", mode="fast")
        self.assertEqual((r["error"], r["retry"]), ("restarting", True), "the first embed recorded the space")
        self.assertEqual(p.wait(10), 0, w.err(p))
        self.assertNotIn(" loaded in ", w.err(p), "it leaves having loaded nothing")
        p = w.server()                                   # what launchd, or the client, starts for the retry
        r = w.search("which butter churn fits the pantry", mode="fast")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["results"][0]["doc_id"], "convo:" + V.S1)
        st = w.ask({"v": 1, "op": "status"})
        self.assertEqual((st["gpu_owner"]["role"], st["gpu_owner"]["pid"]), ("server", p.pid))

    def test_an_empty_vector_folder_is_no_vectors_too(self):
        w = self.w
        w.standard()
        from hayfind import embed
        db = embed.open_vec(M.MAIN, create=True)          # what a first embed makes before its first commit
        db.close()
        self.assertTrue((M.vec_folder(M.MAIN) / "vec.db").exists())
        self.assertEqual(w.vid_count(), 0)
        w.server()
        self.assertEqual(w.search("orchids sunday", mode="full"), NO_VECTORS)
        self.assert_gpu_free(w.ask({"v": 1, "op": "status"}))

    def test_fallback_exact_before_the_first_embed_never_takes_the_gpu(self):
        w = self.w
        w.standard()
        w.server()
        r = w.search("butter churn", mode="full", fallback_exact=True, log=False)   # the stub log takes no exact row
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["mode_used"], r["notes"]), ("exact", ["no-vectors; answered in exact mode"]))
        self.assert_gpu_free(w.ask({"v": 1, "op": "status"}))


class TestAnEmbedSaysWhoHoldsTheGpu(V.Base):

    def waiting_lines(self, err):
        return [x for x in err.splitlines() if "waiting for the GPU" in x]

    def test_it_names_the_server_and_its_pid_once_and_the_way_to_free_it(self):
        w = self.w
        w.standard()
        h = w.hold("server")
        code, err = w.embed("--model", "main", "--wait-gpu", "0.05")          # 3 s, under the 60 s interval
        self.assertEqual(code, 5, err)
        self.assertEqual(self.waiting_lines(err),
                         ["%s: waiting for the GPU, held by the server (pid %d); `hayfind server stop` lets it go "
                          "now" % (M.MAIN, h.pid)])
        self.assertNotIn(str(w.t), err, "no path")
        self.assertNotIn("texts to embed", err, "never loaded a model")

    def test_other_holders_by_role_and_pid_without_the_server_hint(self):
        for role, said in (("bench", "the benchmark"), ("embed", "the embed"), ("check", "the check")):
            w = V.Tree()
            try:
                w.standard()
                h = w.hold(role)
                code, err = w.embed("--model", "main", "--wait-gpu", "0.03")
                self.assertEqual(code, 5, err)
                self.assertEqual(self.waiting_lines(err),
                                 ["%s: waiting for the GPU, held by %s (pid %d)" % (M.MAIN, said, h.pid)], role)
                self.assertNotIn(str(w.t), err)
            finally:
                w.close()

    def test_a_wait_that_ends_in_the_lock_runs_the_embed(self):
        w = self.w
        w.standard()
        h = w.hold("server")
        e = w.embed_bg("--model", "main", "--wait-gpu", "1")
        self.assertTrue(w.wait_for(lambda: "waiting for the GPU" in w.err(e)), w.err(e))
        self.assertIsNone(e.poll(), "still waiting")
        h.kill()
        h.wait()
        self.assertEqual(e.wait(30), 0, w.err(e))
        self.assertEqual(len(self.waiting_lines(w.err(e))), 1)
        self.assertEqual(w.vid_count(), w.n_chunks())


if __name__ == "__main__":
    unittest.main()
