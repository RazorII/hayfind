"""report.py: how the owner's real searches judge the models.

    hayfind report [--min-found N] [--include-inferred] [--json] [--mail-once] [--pdf PATH] [--share FILE]

compare() is a verbatim port of eval_a2.cmd_compare's arithmetic: per-search reciprocal-rank differences,
wins and losses, a two-sided sign test, 5,000 bootstrap means with random.Random(64), the 95 % interval
from sorted indices 124 and 4874. "Measurably better" needs both: the interval excludes zero AND p < 0.05.

Three pairs, fixed before any data existed, each over all replayed searches, the ones the owner initiated (the
group named after the profile's log.owner_initiator), and per answer source:
  1. switch?            rr20:f2llm-v2-4b+…   (A)  vs  rr20:nemotron3-8b+…  (B)
  2. fast mode          vec:f2llm-v2-4b      (A)  vs  vec:nemotron3-8b     (B)
  3. keep the reranker? rr20:nemotron3-8b+…  (A)  vs  vec:nemotron3-8b     (B)
It recommends; it changes nothing. The decision goes into RESULTS.md through a session.

It also counts what the reranker did on full searches: where it had put the first result that was read (a show or an
app's read soon after, searchlog.record_open) or marked used, before and after reranking, and what it cost in time.
--share FILE writes those counts to FILE as JSON, for a test report, with hayfind's version, the tier, and the
embedder and reranker keys: never a question, a document, a path, a person's or a Mac's name, or a time of day, and
nothing is sent.

stdlib only; runs on /usr/bin/python3 3.9.6. The report prints counts and model names, never a query.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import sqlite3
import statistics
import sys

from hayfind import common as C
from hayfind import searchlog

def _model_keys():
    """The keys replay's rows carry: the space searches use, the challenger and the reranker the profile selects
    (tiers.current, as models sets MAIN, CHALLENGER and RERANK); None for one it doesn't run."""
    try:
        from hayfind import tiers
        sel = tiers.current()
    except Exception:                                # noqa: BLE001 — the report still counts what was logged
        return None, None, None
    return sel["main"], sel["challenger"], sel["reranker"]


MAIN, CHALLENGER, RERANK = _model_keys()                                            # models' keys


def method_names(main=MAIN, challenger=CHALLENGER, rerank=RERANK):
    return {"vec_main": "vec:%s" % main, "rr_main": "rr20:%s+%s" % (main, rerank),
            "vec_ch": "vec:%s" % challenger, "rr_ch": "rr20:%s+%s" % (challenger, rerank)}


def pairs(main=MAIN, challenger=CHALLENGER, rerank=RERANK):
    """The three pairs, always in this order (report_pdf reads them by position). A pair needing a role the
    profile doesn't run (no challenger, no reranker) is (title, None, None, why)."""
    m = method_names(main, challenger, rerank)
    off_ch = "no challenger configured" if not challenger else None
    off_rr = "no reranker configured" if not rerank else None
    out = [("switch?", m["rr_ch"], m["rr_main"], off_ch or off_rr),
           ("fast mode", m["vec_ch"], m["vec_main"], off_ch),
           ("keep the reranker?", m["rr_main"], m["vec_main"], off_rr)]
    return [(t, None, None, off) if off else (t, a, b, None) for t, a, b, off in out]


def compare(a_rr, b_rr):
    """eval_a2.cmd_compare's arithmetic over two equal-length lists of reciprocal ranks (the same searches,
    in the same order). Also gives ΔR@1 and ΔR@5, which cmd_compare reads from its rows; here they come
    from the reciprocal ranks (rank 1 ⇔ rr = 1, rank ≤ 5 ⇔ rr ≥ 1/5)."""
    a_rr, b_rr = [float(x) for x in a_rr], [float(x) for x in b_rr]
    if len(a_rr) != len(b_rr):
        raise ValueError("compare needs the same searches on both sides (%d vs %d)" % (len(a_rr), len(b_rr)))
    if not a_rr:
        return {"n": 0, "d_mrr": None, "lo": None, "hi": None, "wins": 0, "losses": 0, "p": 1.0,
                "d_r1": 0, "d_r5": 0, "verdict": "no data"}
    d = [x - y for x, y in zip(a_rr, b_rr)]
    wins = sum(1 for x in d if x > 1e-9); losses = sum(1 for x in d if x < -1e-9)
    n = wins + losses
    p = min(1.0, 2 * sum(math.comb(n, k) for k in range(0, min(wins, losses) + 1)) / 2 ** n) if n else 1.0
    rnd = random.Random(64)
    boots = sorted(statistics.fmean(rnd.choices(d, k=len(d))) for _ in range(5000))
    lo, hi = boots[124], boots[4874]
    r1 = sum(1 for x in a_rr if x >= 1 - 1e-12) - sum(1 for y in b_rr if y >= 1 - 1e-12)
    r5 = sum(1 for x in a_rr if x >= 0.2 - 1e-12) - sum(1 for y in b_rr if y >= 0.2 - 1e-12)
    verdict = "A better" if lo > 0 and p < 0.05 else "B better" if hi < 0 and p < 0.05 else "no measurable difference"
    return {"n": len(d), "d_mrr": statistics.fmean(d), "lo": lo, "hi": hi, "wins": wins, "losses": losses, "p": p,
            "d_r1": r1, "d_r5": r5, "verdict": verdict}


def format_compare(name, c):
    """cmd_compare's line format, so the two can be read side by side."""
    if not c["n"]:
        return "%-9s n=  0  no searches" % name
    return ("%-9s n=%3d  ΔMRR %+.3f [%+.3f, %+.3f]  ΔR@1 %+d  ΔR@5 %+d  wins %d / losses %d  p=%.3f  → %s"
            % (name, c["n"], c["d_mrr"], c["lo"], c["hi"], c["d_r1"], c["d_r5"], c["wins"], c["losses"], c["p"],
               c["verdict"]))

# ------------------------------------------------------------------ gathering

# What the built-in readers' doc ids start with before the ':', and their sources.
BUILTIN_ID_PREFIXES = {"convo": "convo", "file": "file", "page": "page", "note": "note", "rem": "reminder"}


def _id_prefixes():
    """{doc id prefix: source}: the built-ins', then the id_prefix of each other installed reader whose spec sets
    one. A reader that sets none counts as "other", as before the field (docs/contracts.md, amendment 9). A
    prefix that another reader's doc ids start with too (a built-in's, another reader's id_prefix, or the name of
    another reader that sets none) belongs to no reader here: its answers can't be told apart, so they count as
    "other" rather than as whichever reader came first."""
    from hayfind import sources as S
    out = dict(BUILTIN_ID_PREFIXES)
    claims = {}                                          # what each other reader's doc ids start with
    for name in S.names():
        if name in BUILTIN_ID_PREFIXES.values():
            continue
        spec = S.spec(name)
        own = spec.id_prefix if spec is not None else ""
        claims.setdefault(own or name, []).append((name, bool(own)))
    for prefix, who in claims.items():
        if prefix not in out and len(who) == 1 and who[0][1]:
            out[prefix] = who[0][0]
    return out


def answer_source(doc_id):
    """The source a found answer's doc id belongs to (by what it starts with before the ':'), else "other"."""
    p = (doc_id or "").split(":", 1)[0]
    return _id_prefixes().get(p, "other")


def gather(db, include_inferred=False):
    """Counts over the whole log, plus every replayed search's rr per method."""
    cnt = {"searches": 0, "by_asker": {}, "by_initiator": {}, "by_mode": {}, "by_mode_used": {},
           "outcomes": {}, "marked": 0, "found": 0, "inferred_rewords": 0, "exact_found": 0, "answer_source": {},
           "replayed": 0}

    def inc(d, k):
        d[k] = d.get(k, 0) + 1

    searches = {}
    for sid, asker, ini, mode, used in db.execute(
            "SELECT search_id, asker, initiator, mode, mode_used FROM searches"):
        searches[sid] = {"initiator": ini, "mode": mode, "mode_used": used}
        cnt["searches"] += 1
        inc(cnt["by_asker"], asker)
        inc(cnt["by_initiator"], ini)
        inc(cnt["by_mode"], mode)
        inc(cnt["by_mode_used"], used)
    explicit, inferred_only = set(), set()
    for sid, outcome, inferred in db.execute("SELECT search_id, outcome, inferred FROM outcomes"):
        if inferred:
            cnt["inferred_rewords"] += 1
            inferred_only.add(sid)
        else:
            explicit.add(sid)
            inc(cnt["outcomes"], outcome)
    inferred_only -= explicit
    cnt["marked"] = len(explicit) + (len(inferred_only) if include_inferred else 0)
    found = searchlog.found_searches(modes=("full", "fast", "exact"), db=db)
    cnt["found"] = len(found)
    answers = {}
    for f in found:
        answers[f["search_id"]] = f["answers"]
        inc(cnt["answer_source"], answer_source(f["answers"][0]) if f["answers"] else "other")
        if f["mode"] == "exact" or f["mode_used"] == "exact":
            cnt["exact_found"] += 1
    rr = {}
    for sid, method, value in db.execute("SELECT search_id, method, rr FROM replays"):
        if sid in answers:
            rr.setdefault(sid, {})[method] = value
    cnt["replayed"] = len(rr)
    rows = [{"search_id": sid, "initiator": searches.get(sid, {}).get("initiator"),
             "src": answer_source(answers[sid][0]) if answers.get(sid) else "other", "m": m}
            for sid, m in sorted(rr.items())]
    return cnt, rows


def reword_cosines(db):
    """Cosines of explicit `reworded` marks against the session's next search (shown once ~50
    exist, so the threshold can be re-set from real rewords)."""
    out = []
    for sid, in db.execute("SELECT DISTINCT search_id FROM outcomes WHERE inferred=0 AND outcome='reworded'"):
        s = db.execute("SELECT session_id, asker, qvec FROM searches WHERE search_id=?", (sid,)).fetchone()
        if not s or s[2] is None:
            continue
        nxt = db.execute("SELECT qvec FROM searches WHERE search_id>? AND (session_id IS ? OR (? IS NULL AND asker=?)) "
                         "AND qvec IS NOT NULL ORDER BY search_id LIMIT 1", (sid, s[0], s[0], s[1])).fetchone()
        if nxt:
            c = searchlog.cosine(searchlog.qvec_floats(s[2]), searchlog.qvec_floats(nxt[0]))
            if c is not None:
                out.append(c)
    return sorted(out)

# ------------------------------------------------------------------ what the reranker did

BUCKETS = ("1", "2-3", "4-5", "6-20", "lower")      # a result's place (from 1); lower: past 20, or not in the list
TOPS = ("1", "3", "5")                               # moved into or out of the top N
SKIPPED_FOR_MEMORY = "reranker skipped: memory"      # the note server.ensure_reranker logs
SHARE_CONTRACT = "hayfind-reranker-counts"
SHARE_VERSION = 1
# The shared file's counts as a fixed key list, never the report filtered: each key, with a nested one's keys.
COUNT_KEYS = (("full_searches", None), ("reranked", None), ("skipped_for_memory", None),
              ("opened", ("searches", "by_read", "by_mark")), ("before", BUCKETS), ("after", BUCKETS),
              ("moved_into_top", TOPS), ("moved_out_of_top", TOPS), ("rerank_ms", ("median", "p90")))
SHARE_KEYS = ("contract", "version", "hayfind", "tier", "embedder", "reranker") + tuple(k for k, _ in COUNT_KEYS)


def _json_of(s, default):
    """A log column's JSON, when it is of default's type; else default."""
    try:
        v = json.loads(s) if s else default
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def _place(doc_id, ids):
    """doc_id's place in ids, from 1; None when it isn't there."""
    return ids.index(doc_id) + 1 if doc_id in ids else None


def _bucket(place):
    if place is None or place > 20:
        return "lower"
    return "1" if place == 1 else "2-3" if place <= 3 else "4-5" if place <= 5 else "6-20"


def _median_ms(ms):
    """The median of whole milliseconds, rounded half up; 0 for none."""
    return int(math.floor(statistics.median(ms) + 0.5)) if ms else 0


def _p90_ms(ms):
    """The 90th percentile of whole milliseconds, by nearest rank; 0 for none."""
    return sorted(ms)[max(0, int(math.ceil(0.9 * len(ms))) - 1)] if ms else 0


def reranker_counts(db):
    """What the reranker did on the log's full searches, as counts (report --json's "reranker" and the shared file's
    counts); it never reads a search's query or query vector.

    A full search is one asked full and answered by meaning (mode_used full or fast): one answered exactly after a
    fallback (mode_used exact) is left out. It was reranked when it has an rr_top (mode_used full), skipped for
    memory when its notes say so; the rest ran on a profile with no reranker. For each reranked search, its first
    opened result counts once: the earliest read the opens table holds for it, else the first document of its
    earliest explicit `used` mark. Its place before reranking (in vec_top) and after (in shown) go in BUCKETS, and
    it moved into the top N when it was below N before and within N after, out of it the other way round. A log
    with no opens table yet (a version 1 log opened read-only) has no reads. rerank_ms: the median and the 90th
    percentile of the reranked searches' timings."""
    c = {"full_searches": 0, "reranked": 0, "skipped_for_memory": 0,
         "opened": {"searches": 0, "by_read": 0, "by_mark": 0},
         "before": dict.fromkeys(BUCKETS, 0), "after": dict.fromkeys(BUCKETS, 0),
         "moved_into_top": dict.fromkeys(TOPS, 0), "moved_out_of_top": dict.fromkeys(TOPS, 0),
         "rerank_ms": {"median": 0, "p90": 0}}
    lists, ms = {}, []
    for sid, used, vec_top, rr_top, shown, timings, notes in db.execute(
            "SELECT search_id, mode_used, vec_top, rr_top, shown, timings, notes FROM searches "
            "WHERE mode='full' AND mode_used IN ('full','fast') ORDER BY search_id"):
        c["full_searches"] += 1
        if used == "full" and rr_top is not None:
            c["reranked"] += 1
            lists[sid] = ([v[0] for v in _json_of(vec_top, []) if isinstance(v, list) and v],
                          _json_of(shown, []))
            t = _json_of(timings, {}).get("rerank_ms")
            if isinstance(t, (int, float)) and not isinstance(t, bool):
                ms.append(int(t))
        elif rr_top is None and SKIPPED_FOR_MEMORY in _json_of(notes, []):
            c["skipped_for_memory"] += 1
    first = {}
    try:
        for sid, doc in db.execute("SELECT search_id, doc_id FROM opens ORDER BY julianday(ts), rowid"):
            if sid in lists and sid not in first:
                first[sid] = (doc, "by_read")
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
    for sid, ids in db.execute("SELECT search_id, doc_ids FROM outcomes WHERE inferred=0 AND outcome='used' "
                               "AND doc_ids IS NOT NULL ORDER BY id"):
        docs = _json_of(ids, [])
        if sid in lists and sid not in first and docs:
            first[sid] = (docs[0], "by_mark")
    for sid, (doc, how) in first.items():
        before, after = _place(doc, lists[sid][0]), _place(doc, lists[sid][1])
        c["opened"]["searches"] += 1
        c["opened"][how] += 1
        c["before"][_bucket(before)] += 1
        c["after"][_bucket(after)] += 1
        for n in TOPS:
            was, now = before is not None and before <= int(n), after is not None and after <= int(n)
            if now and not was:
                c["moved_into_top"][n] += 1
            elif was and not now:
                c["moved_out_of_top"][n] += 1
    c["rerank_ms"] = {"median": _median_ms(ms), "p90": _p90_ms(ms)}
    return c


def reranker_lines(counts, rerank=None):
    """The text report's reranker block, after the pairs and before the caveat: one line when this profile has no
    reranker (rerank) and no search in the log was reranked, else the counts and the line on their bias."""
    if not rerank and not counts["reranked"]:
        return ["reranker on full searches: none ran (this profile has no reranker)"]

    def places(d):
        return "1st %d, 2nd-3rd %d, 4th-5th %d, 6th-20th %d, lower %d" % tuple(d[b] for b in BUCKETS)

    into, out = counts["moved_into_top"], counts["moved_out_of_top"]
    return ["reranker on full searches: %d reranked, %d skipped for memory; a result was read or marked used after "
            "%d of them" % (counts["reranked"], counts["skipped_for_memory"], counts["opened"]["searches"]),
            "  that result before reranking: " + places(counts["before"]),
            "  and after:                    " + places(counts["after"]),
            "  moved into the top 1, 3, 5: %d, %d, %d; out of it: %d, %d, %d"
            % tuple([into[n] for n in TOPS] + [out[n] for n in TOPS]),
            "  rerank time: median %d ms, 90th percentile %d ms" % (counts["rerank_ms"]["median"],
                                                                   counts["rerank_ms"]["p90"]),
            "  Results are read in the order shown, so these counts favour the reranker's order."]


def share_profile():
    """(tier name, embedder key, reranker key) as share_doc takes them: the tier's name as tiers.select reads the
    profile, and the profile's models.embedder and models.reranker as written."""
    from hayfind import tiers
    return tiers.select(C.PROFILE)["tier_name"], C.SETTINGS.get("models.embedder"), C.SETTINGS.get("models.reranker")


def share_doc(counts, version, tier, embedder, reranker):
    """The document `--share FILE` writes, built from SHARE_KEYS and COUNT_KEYS alone: the contract and its version,
    hayfind's version (X.Y.Z, else "other"), the tier's name (one of hayfind's, else "other"), the embedder and
    reranker keys when they are hayfind's own models (else "other"; the reranker None for none), and every count
    as a whole number. Nothing else of the log or the profile goes in."""
    from hayfind import models as M
    from hayfind import tiers

    def own(key, rows):
        return key if isinstance(key, str) and key in rows else "other"

    doc = {"contract": SHARE_CONTRACT, "version": SHARE_VERSION,
           "hayfind": version if isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
           else "other",
           "tier": own(tier, tiers.NAMES), "embedder": own(embedder, M.MODELS),
           "reranker": None if reranker is None else own(reranker, M.RERANKERS)}
    for key, inner in COUNT_KEYS:
        doc[key] = int(counts[key]) if inner is None else {k: int(counts[key][k]) for k in inner}
    return doc


def write_share(doc, path):
    """doc as JSON at path (ASCII, keys sorted, two-space indent), replacing a file that is there; OSError when it
    can't be written (a missing folder, a folder)."""
    text = json.dumps(doc, ensure_ascii=True, sort_keys=True, indent=2) + "\n"
    with open(path, "w", encoding="ascii") as f:
        f.write(text)


def _sources_of(rows):
    """One group per installed source (sources.names()), then one per source the rows hold whose reader is
    gone, sorted."""
    from hayfind import sources as S
    return S.code_order(r.get("src") for r in rows if isinstance(r.get("src"), str))


def build(db, min_found=C.MIN_FOUND, include_inferred=False, keep_rows=False):
    """keep_rows puts gather()'s per-search rows in rep["_rows"] for the PDF; main() drops it before storing."""
    cnt, rows = gather(db, include_inferred)
    rep = {"at": C.now_iso(), "counts": cnt, "min_found": min_found, "ready": cnt["replayed"] >= min_found,
           "pairs": [], "verdicts": [], "reword_cosines": None, "reranker": reranker_counts(db)}
    groups = [("all", lambda r: True), (searchlog.OWNER_INITIATOR, lambda r: r["initiator"] == searchlog.OWNER_INITIATOR)]
    groups += [(s, (lambda s: lambda r: r["src"] == s)(s)) for s in _sources_of(rows)]
    for title, a, b, off in pairs():
        entry = {"pair": title, "A": a, "B": b, "groups": []}
        if off:
            entry["off"] = off
        for gname, pick in groups if not off else ():
            both = [(r["m"][a], r["m"][b]) for r in rows if pick(r) and a in r["m"] and b in r["m"]]
            if not both:
                continue
            c = compare([x for x, _ in both], [y for _, y in both])
            c["group"] = gname
            entry["groups"].append(c)
        rep["pairs"].append(entry)

    def verdict_of(i):
        g = [c for c in rep["pairs"][i]["groups"] if c["group"] == "all"]
        return g[0]["verdict"] if g else "no data"

    v1, v3 = verdict_of(0), verdict_of(2)
    rep["verdicts"] = [
        "switch the embedder: %s" % rep["pairs"][0]["off"] if rep["pairs"][0].get("off") else
        "switch the embedder to %s: %s (pair 1 %s)" % (CHALLENGER, "yes" if v1 == "A better" else "no", v1),
        "keep the reranker: %s" % rep["pairs"][2]["off"] if rep["pairs"][2].get("off") else
        "keep the reranker: %s (pair 3 %s)" % ("yes" if v3 == "A better" else "no, drop it" if rep["ready"] else "undecided", v3),
    ]
    cos = reword_cosines(db)
    if len(cos) >= C.MIN_FOUND:
        q = lambda f: cos[min(len(cos) - 1, int(f * len(cos)))]          # noqa: E731
        rep["reword_cosines"] = {"n": len(cos), "p10": q(0.1), "p20": q(0.2), "median": q(0.5),
                                 "threshold": searchlog.reword_sim()}
    if keep_rows:
        rep["_rows"] = rows
    return rep


def write_pdf(rep, path=None):
    """The charts (report_pdf) at path, by default reports/report-<date>.pdf. Returns the path."""
    from hayfind import report_pdf
    from pathlib import Path
    if path is None:
        from hayfind import statefolder as SF
        SF.make(C.P.reports, C.HOME)                     # never the state folder itself (statefolder.Missing)
        path = C.P.reports / ("report-%s.pdf" % rep["at"][:10])
    report_pdf.render(rep, rep.get("_rows") or [], str(path))
    return Path(path)


def mail_report(rep):
    """The once-only mail at --min-found: the verdict in plain words, the charts attached as a PDF. A PDF that
    fails to build never stops the mail: it goes out without the attachment and says why."""
    from hayfind import report_pdf
    from hayfind import notify
    c = rep["counts"]
    run = report_pdf.setups(MAIN, CHALLENGER, RERANK)
    lines = ["%d searches where you confirmed the answer have now been replayed with %s."
             % (c["replayed"], report_pdf.setups_phrase(len(run))), ""] + report_pdf.plain_verdicts(rep)
    attachments = []
    try:
        pdf = write_pdf(rep)
        attachments.append((pdf.name, pdf.read_bytes(), "application/pdf"))
        lines += ["", "The charts are in the attached PDF (also at %s)." % pdf]
    except Exception as e:                                  # noqa: BLE001 — the mail still goes
        lines += ["", "The PDF with the charts failed to build (%s: %s); the numbers: hayfind report"
                  % (type(e).__name__, e)]
    lines += ["", "Nothing changes by itself: the models change only when you change the profile (hayfind profile "
              "set-tier)."]
    return notify.alert("report", "which setup found your answers best (%d searches)" % c["replayed"],
                        "\n".join(lines), debounce_s=0, attachments=attachments)


def favoured(rep, main=MAIN, rerank=RERANK):
    """["pair N's A|B"]: the pair sides that are the method full mode shows (the main model, reranked when the
    profile runs a reranker); [] without a main model."""
    if not main:
        return []
    shown = method_names(main, rerank=rerank)["rr_main" if rerank else "vec_main"]
    sides = []
    for i, p in enumerate(rep.get("pairs") or []):
        for side in ("A", "B"):
            if p.get(side) and p.get(side) == shown:
                sides.append("pair %d's %s" % (i + 1, side))
    return sides


def caveat(rep, main=MAIN, rerank=RERANK):
    """The bias the scored set carries, named from the profile's models: an answer found THROUGH the shown results
    was found in what full mode showed (the main model, reranked when the profile runs a reranker), which favours
    every pair side that is that same method (favoured)."""
    if not main:
        return "Caveat: no model by meaning is selected on this profile, so no pair is scored."
    sides = favoured(rep, main, rerank)
    what = "%s reranked by %s" % (main, rerank) if rerank else str(main)
    favour = " and ".join(sides) if sides else "no pair on this profile"
    return ("Caveat: answers found THROUGH the shown results (full mode, %s) favour %s. Answers marked with "
            "--found reduce that bias." % (what, favour))


def render(rep):
    c = rep["counts"]
    lines = ["hayfind · real-use report · %s" % rep["at"], ""]

    def kv(d):
        return ", ".join("%s %d" % (k, v) for k, v in sorted(d.items(), key=lambda x: (-x[1], str(x[0])))) or "none"

    lines += ["searches %d · marked %d · found %d (exact, not replayed: %d) · inferred rewords %d · replayed %d"
              % (c["searches"], c["marked"], c["found"], c["exact_found"], c["inferred_rewords"], c["replayed"]),
              "  by asker: " + kv(c["by_asker"]), "  by initiator: " + kv(c["by_initiator"]),
              "  by mode: " + kv(c["by_mode"]) + " · used: " + kv(c["by_mode_used"]),
              "  outcomes: " + kv(c["outcomes"]), "  answer source: " + kv(c["answer_source"]), ""]
    if not rep["ready"]:
        lines.append("%d more replayed found searches needed (have %d of %d) before the comparison means anything."
                     % (rep["min_found"] - c["replayed"], c["replayed"], rep["min_found"]))
        lines.append("")
    for p in rep["pairs"]:
        if p.get("off"):
            lines += ["%s  not on this profile (%s)" % (p["pair"], p["off"]), ""]
            continue
        lines.append("%s  A = %s · B = %s" % (p["pair"], p["A"], p["B"]))
        if not p["groups"]:
            lines.append("  no replayed searches with both methods yet")
        for g in p["groups"]:
            lines.append("  " + format_compare(g["group"], g))
        lines.append("")
    if rep["ready"]:
        lines += rep["verdicts"]
    else:
        lines.append("verdicts: not yet (below --min-found)")
    if rep.get("reranker") is not None:
        lines += [""] + reranker_lines(rep["reranker"], RERANK)
    lines += ["", caveat(rep)]
    if rep["reword_cosines"]:
        r = rep["reword_cosines"]
        lines.append("Explicit rewords: %d, cosine to the re-ask p10 %.2f · p20 %.2f · median %.2f (threshold %.2f)"
                     % (r["n"], r["p10"], r["p20"], r["median"], r["threshold"]))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hayfind report", description=__doc__.split("\n\n")[0])
    ap.add_argument("--min-found", type=int, default=C.MIN_FOUND)
    ap.add_argument("--include-inferred", action="store_true", help="count searches with only an inferred mark as marked")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--mail-once", action="store_true", help="email once, the first time --min-found is reached "
                    "(the verdict, with the charts attached as a PDF)")
    ap.add_argument("--pdf", metavar="PATH", help="also write the charts as a PDF to PATH (a preview below --min-found)")
    ap.add_argument("--share", metavar="FILE", help="write the reranker's counts to FILE for a test report, with "
                    "hayfind's version, the tier and the model keys")
    a = ap.parse_args(argv)
    if a.share == "-":                                  # a file only: stdout is the report's own
        print("report: --share takes a file; stdout isn't offered", file=sys.stderr)
        return 2
    try:
        db = searchlog.open_log()
    except FileNotFoundError as e:
        print("report: %s" % e, file=sys.stderr)
        return 3
    try:
        rep = build(db, a.min_found, a.include_inferred, keep_rows=True)
        body = render(rep)
        mailed = 0
        if a.share is not None:                         # written first: a FILE that can't be written stops the rest
            from hayfind import __version__
            try:
                write_share(share_doc(rep["reranker"], __version__, *share_profile()), a.share)
            except OSError as e:
                print("report: --share %s can't be written (%s)" % (a.share, e.strerror or type(e).__name__),
                      file=sys.stderr)
                return 2
            print("share: %s" % a.share, file=sys.stderr)
        if a.pdf:
            print("pdf: %s" % write_pdf(rep, a.pdf), file=sys.stderr)
        if a.mail_once and rep["ready"]:
            already = db.execute("SELECT 1 FROM reports WHERE mailed=1 LIMIT 1").fetchone()
            if not already:
                mailed = 1 if mail_report(rep) in ("sent", "dry run") else 0
        rep.pop("_rows", None)
        with db:
            db.execute("INSERT INTO reports(at, n_found, body, mailed) VALUES (?, ?, ?, ?)",
                       (rep["at"], rep["counts"]["replayed"], json.dumps(rep, ensure_ascii=False), mailed))
        print(json.dumps(rep, ensure_ascii=False, indent=1) if a.json else body)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
