"""report.py: how the owner's real searches judge the models.

    hayfind report [--min-found N] [--include-inferred] [--json] [--mail-once] [--pdf PATH]

compare() is a verbatim port of eval_a2.cmd_compare's arithmetic: per-search reciprocal-rank differences,
wins and losses, a two-sided sign test, 5,000 bootstrap means with random.Random(64), the 95 % interval
from sorted indices 124 and 4874. "Measurably better" needs both: the interval excludes zero AND p < 0.05.

Three pairs, fixed before any data existed, each over all replayed searches, the ones the owner initiated (the
group named after the profile's log.owner_initiator), and per answer source:
  1. switch?            rr20:f2llm-v2-4b+…   (A)  vs  rr20:nemotron3-8b+…  (B)
  2. fast mode          vec:f2llm-v2-4b      (A)  vs  vec:nemotron3-8b     (B)
  3. keep the reranker? rr20:nemotron3-8b+…  (A)  vs  vec:nemotron3-8b     (B)
It recommends; it changes nothing. The decision goes into RESULTS.md through a session.

stdlib only; runs on /usr/bin/python3 3.9.6. The report prints counts and model names, never a query.
"""
from __future__ import annotations

import argparse
import json
import math
import random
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


def _sources_of(rows):
    """One group per installed source (sources.names()), then one per source the rows hold whose reader is
    gone, sorted."""
    from hayfind import sources as S
    return S.code_order(r.get("src") for r in rows if isinstance(r.get("src"), str))


def build(db, min_found=C.MIN_FOUND, include_inferred=False, keep_rows=False):
    """keep_rows puts gather()'s per-search rows in rep["_rows"] for the PDF; main() drops it before storing."""
    cnt, rows = gather(db, include_inferred)
    rep = {"at": C.now_iso(), "counts": cnt, "min_found": min_found, "ready": cnt["replayed"] >= min_found,
           "pairs": [], "verdicts": [], "reword_cosines": None}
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
    a = ap.parse_args(argv)
    try:
        db = searchlog.open_log()
    except FileNotFoundError as e:
        print("report: %s" % e, file=sys.stderr)
        return 3
    try:
        rep = build(db, a.min_found, a.include_inferred, keep_rows=True)
        body = render(rep)
        mailed = 0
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
