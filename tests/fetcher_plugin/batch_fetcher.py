"""batch_fetcher.py: a page fetcher plug-in for the tests (a plug-in folder of its own; never deployed or installed).

The page tests and the end-to-end world fetch through a fetcher that runs an outside helper on batches of URLs and
reads one JSON result per URL, retrying thin pages in a browser mode. The package's own fetcher is the plain one
(curl, one page at a time, no browser); a user's batch fetcher comes from a plug-in. The tests use the owner's when
the private folder is here (_owner), else this one, which keeps the same helper protocol so the tests' fakes answer
for either:

    <PF_PYTHON> <pf_script()> URL… --out DIR --json --timeout 30 [--mode static|browser] [--ttl 0]
    stdout: one JSON object per URL, in order ({"url", "status": OK|ERROR|BLOCKED|NO_TEXT|ROUTED, "path", …});
    exit 0 when every URL is OK, 1 when one isn't, None on a timeout (RUNNER's answer)

Nothing here runs anything itself: every process goes through hayfind.fetch.RUNNER, which the tests replace. The
interpreter and the helper are placeholders the tests make stub files for (hayfind.fetch._require wants them).

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
from pathlib import Path

PF_PYTHON = Path("/nonexistent/batch-fetcher/python")   # the tests patch it to a stub file
LABEL = "batch fetcher"                                 # its name in the reasons the core stores
BATCH = 25                                              # URLs per helper call
PF_TIMEOUT = 30                                         # the helper's --timeout
PF_PER_URL_S = 150                                      # wall-clock budget per URL of a call


def pf_script():
    from hayfind import common as C
    return C.P.code / "helpers" / "batchfetch.py"


def _installed():
    p = pf_script()
    return p.is_file() or p.parent.is_dir()


def fetch_batch(run, urls, mode="auto", ttl0=False):
    """One helper call → (results by position, timed_out); timed_out is False when only the run's deadline cut it."""
    from hayfind import common as C
    from hayfind import fetch as F
    F._require(PF_PYTHON, pf_script())
    F._mkdir_private(C.P.pages)
    F._mkdir_private(C.P.pages / ".incoming")
    F._mkdir_private(run.incoming)
    argv = [str(PF_PYTHON), str(pf_script())] + list(urls) + ["--out", str(run.incoming), "--json",
                                                              "--timeout", str(PF_TIMEOUT)]
    if mode != "auto":
        argv += ["--mode", mode]
    if ttl0 or run.ttl0:
        argv += ["--ttl", "0"]
    timeout, cut = run.budget(PF_PER_URL_S * len(urls) + 60)
    rc, out, err = F.RUNNER.run(argv, timeout)
    results = []
    for line in (out or b"").decode("utf-8", "replace").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict):
                results.append(d)
    if rc not in (0, 1, None) or (rc is not None and len(results) != len(urls)):
        raise F.EngineError("%s exit %s, %d of %d results: %s"
                            % (LABEL, rc, len(results), len(urls),
                               F._one_line((err or b"").decode("utf-8", "replace")[-400:])))
    return results, rc is None and not run.cut_by_deadline(cut)


def fetch_live(run, rows):
    """The helper in batches, then the browser retry for the thin pages."""
    from hayfind import fetch as F
    thin = []
    for i in range(0, len(rows), BATCH):
        if run.deadline_passed():
            return
        batch = rows[i:i + BATCH]
        try:
            results, timed_out = fetch_batch(run, [r["url"] for r in batch])
        except F.EngineError as e:
            run.engine_error(str(e))
            return
        for j, row in enumerate(batch):
            if j < len(results):
                if F.handle_pf(run, row, results[j], "auto", label=LABEL):
                    thin.append(F._row(run.db, row["url_norm"]))
            elif timed_out and j == len(results):        # the one the helper hung on
                F.live_failure(run, row, "error", "%s timed out" % LABEL)
    for i in range(0, len(thin), BATCH):
        if run.deadline_passed():
            return
        batch = thin[i:i + BATCH]
        try:
            results, timed_out = fetch_batch(run, [r["url"] for r in batch], mode="browser", ttl0=True)
        except F.EngineError as e:
            run.engine_error(str(e))
            return
        for j, row in enumerate(batch):
            if j < len(results):
                F.handle_pf(run, row, results[j], "browser", browser_retry=True, label=LABEL)
            elif timed_out and j == len(results):
                F.record(run, row, F.Outcome("thin", "browser retry timed out", row.get("snapshot"),
                                             row.get("fetched_at"), row.get("origin")))


_BUILT = {}


def __getattr__(name):
    if name == "PAGE_FETCHERS":
        if not _BUILT:
            from hayfind import fetch as F
            _BUILT[name] = [F.Fetcher("batch", live=lambda run, rows: fetch_live(run, rows),
                                      capture=lambda run, url: fetch_batch(run, [url], mode="static"),
                                      installed=lambda: _installed(), order=50)]
        return _BUILT[name]
    raise AttributeError(name)
