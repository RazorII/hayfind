"""report_pdf.py: the real-use report as a PDF with charts, mailed once at --min-found.

    render(rep, rows, path)     write it; rep is report.build()'s, rows are report.gather()'s
    plain_verdicts(rep)         the verdict in plain sentences (also the mail's body)

Page 1: the verdict, how often each setup put the confirmed answer first (with its 95 % interval), and the three
questions as better / same / worse bars. Page 2: the same by kind of source, and every number as a table.

The setups, the legend, the model names and the caveat follow the profile's models (report.MAIN, CHALLENGER and
RERANK, read when it renders): a setup needing a role the profile doesn't run is left out, and a pair the
profile can't compare says so.

Stdlib only, because /usr/bin/python3 3.9.6 runs it under launchd: a minimal PDF writer with the standard
Helvetica fonts, so nothing to install and no browser. Colours are the dataviz reference palette's light slots
1 and 2 (validated 2026-11-03, all checks pass): blue is the main model, orange the smaller one; a solid bar is
with the reranker, an outlined one without. Every bar carries a text label, so identity never rests on colour.
It prints model names and counts, never a query.
"""
from __future__ import annotations

import random
import re
import zlib

# The four setups (method key, name, note) on a profile that runs every role; setups() keeps the ones a profile runs.
SETUPS = [("rr_main", "Main model + reranker", "what you use now"),
          ("vec_main", "Main model alone", "fast mode"),
          ("rr_ch", "Smaller model + reranker", ""),
          ("vec_ch", "Smaller model alone", "")]
# Without a reranker the main model alone is what the user runs now.
SETUPS_NO_RERANK = [("vec_main", "Main model", "what you use now"),
                    ("vec_ch", "Smaller model", "")]
SETUPS_PHRASE = {1: "the one setup this profile runs", 2: "both setups this profile runs",
                 3: "all three setups this profile runs", 4: "all four setups"}


def setups(main, challenger, rerank):
    """SETUPS as a profile with these models runs them, in that order: none without a main model; the smaller
    model's only with a challenger; the reranked ones only with a reranker."""
    if not main:
        return []
    rows = SETUPS if rerank else SETUPS_NO_RERANK
    return [s for s in rows if challenger or not s[0].endswith("_ch")]


def setups_phrase(n):
    """How many setups each search was replayed with, in words ("all four setups")."""
    return SETUPS_PHRASE.get(n, "%d setups" % n)


def model_name(key):
    """A model's name as its repository calls it, without a dtype suffix ("Nemotron-3-Embed-8B" for nemotron3-8b);
    the key itself for a model the package doesn't pin; None for no model."""
    if not key:
        return None
    from hayfind import models as M
    row = M.MODELS.get(key) or M.RERANKERS.get(key)
    if not row:
        return str(key)
    return re.sub(r"-BF16\Z", "", row["id"].rsplit("/", 1)[-1])


def legend_labels(run, names, rerank):
    """[(setup key, label)] for the setups that run: each model named at its first setup, and with a reranker
    each setup said to be with it or alone."""
    out, named = [], set()
    for key, _, _ in run:
        who = "main" if key.endswith("main") else "challenger"
        label = "Main model" if who == "main" else "Smaller model"
        if who not in named:
            label += " (%s)" % names[who]
            named.add(who)
        if rerank:
            label += ", with the reranker" if key.startswith("rr_") else ", alone"
        out.append((key, label))
    return out


def models_line(names):
    parts = ["main %s" % names["main"]]
    if names.get("challenger"):
        parts.append("smaller %s" % names["challenger"])
    if names.get("rerank"):
        parts.append("reranker %s, re-sorting each search's top 20" % names["rerank"])
    return "Models: %s." % "; ".join(parts)


def caveat_line(rep, main, rerank):
    """report.caveat's rule in plain words: answers found through what full mode showed favour every pair side
    that is that method."""
    from hayfind import report
    if not main:
        return "Caveat: this profile runs no model by meaning, so no setup is compared."
    shown = "the main model with the reranker" if rerank else "the main model"
    if report.favoured(rep, main, rerank):
        return ("Caveat: you picked answers from the results you were shown, which came from %s. That favours it "
                "a little; answers you marked with --found reduce the bias." % shown)
    return ("Caveat: you picked answers from the results you were shown, which came from %s; no comparison on this "
            "profile has it on one side, so none is favoured." % shown)
# The built-in readers' panels, titled and ordered as the report has always shown them (each only while its
# reader is installed); source_panels() adds a panel for any other source, placed by its listed_after.
SOURCE_LABELS = [("convo", "Conversations"), ("file", "Files"), ("page", "Web pages"), ("note", "Notes"),
                 ("reminder", "Reminders")]


def source_panels(rows=()):
    """[(source, title)]: a panel for every installed reader, the built-ins' in the order above and the others
    placed as every listing places them (sources.names_in: a reader whose listed_after names a source right after
    that source's panel, any other after the built-ins' in listing order), each other one titled by its spec's
    plural, else its label; then every source the rows hold whose reader is gone, titled by its name."""
    from hayfind import sources
    titles = dict(SOURCE_LABELS)
    have = sources.names_in([s for s, _ in SOURCE_LABELS])
    gone = [s for s in sources.code_order(r.get("src") for r in rows if isinstance(r.get("src"), str))
            if s not in have]
    out = []
    for s in have:
        spec = sources.spec(s)
        out.append((s, titles.get(s) or (spec.plural if spec is not None else "") or sources.label(s)))
    return out + [(s, sources.label(s)) for s in gone]
QUESTIONS = ["Should the smaller model replace the main one?",
             "In fast mode (no reranker), is the smaller model as good?",
             "Is the reranker worth the time it adds to a search?"]

BLUE, ORANGE = (0x2a, 0x78, 0xd6), (0xeb, 0x68, 0x34)
INK, INK2, MUTED = (0x0b, 0x0b, 0x0b), (0x52, 0x51, 0x4e), (0x8a, 0x89, 0x84)
GRID, TIE, WHITE = (0xe4, 0xe3, 0xdf), (0xcf, 0xcd, 0xc8), (0xff, 0xff, 0xff)
PAGE_W, PAGE_H, MARGIN = 595.28, 841.89, 48.0
CONTENT_W = PAGE_W - 2 * MARGIN

# Helvetica advance widths (AFM, per 1000 em) for 32..126; anything else counts as 556.
_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556,
         556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278,
         500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469,
         556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500,
         278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]


def text_width(s, size, bold=False):
    w = sum(_HELV[ord(ch) - 32] if 32 <= ord(ch) <= 126 else 556 for ch in s)
    return w * size / 1000.0 * (1.06 if bold else 1.0)


def wrap(s, size, max_w, bold=False):
    lines, cur = [], ""
    for word in s.split():
        trial = (cur + " " + word).strip()
        if cur and text_width(trial, size, bold) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines

# ------------------------------------------------------------------ a minimal PDF writer


def _esc(s):
    out = []
    for b in s.encode("cp1252", "replace"):
        c = chr(b)
        if c in "\\()":
            out.append("\\" + c)
        elif 32 <= b <= 126:
            out.append(c)
        else:
            out.append("\\%03o" % b)
    return "".join(out)


def _rgb(c):
    return "%.3f %.3f %.3f" % tuple(x / 255.0 for x in c)


class Pdf(object):
    """A4 pages drawn in top-down coordinates (y from the top edge, in points)."""

    def __init__(self):
        self.pages = []
        self.ops = None

    def new_page(self):
        self.ops = []
        self.pages.append(self.ops)

    def rect(self, x, y, w, h, fill=None, stroke=None, lw=1.0, round_right=0.0):
        if w <= 0 or h <= 0:
            return
        X, Y = x, PAGE_H - y - h                              # PDF origin is bottom-left
        r = min(round_right, h / 2.0, w / 2.0)
        if r > 0:
            k = 0.5523 * r
            path = ("%.2f %.2f m %.2f %.2f l %.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f l "
                    "%.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f l h"
                    % (X, Y, X + w - r, Y, X + w - r + k, Y, X + w, Y + r - k, X + w, Y + r, X + w, Y + h - r,
                       X + w, Y + h - r + k, X + w - r + k, Y + h, X + w - r, Y + h, X, Y + h))
        else:
            path = "%.2f %.2f %.2f %.2f re" % (X, Y, w, h)
        if fill is not None and stroke is not None:
            self.ops.append("%s rg %s RG %.2f w %s B" % (_rgb(fill), _rgb(stroke), lw, path))
        elif fill is not None:
            self.ops.append("%s rg %s f" % (_rgb(fill), path))
        elif stroke is not None:
            self.ops.append("%s RG %.2f w %s S" % (_rgb(stroke), lw, path))

    def line(self, x1, y1, x2, y2, color, lw=1.0):
        self.ops.append("%s RG %.2f w %.2f %.2f m %.2f %.2f l S"
                        % (_rgb(color), lw, x1, PAGE_H - y1, x2, PAGE_H - y2))

    def text(self, x, y, s, size=10.0, bold=False, color=INK):
        """y is the baseline, from the top."""
        self.ops.append("BT /%s %.1f Tf %s rg %.2f %.2f Td (%s) Tj ET"
                        % ("F2" if bold else "F1", size, _rgb(color), x, PAGE_H - y, _esc(s)))

    def paragraph(self, x, y, s, size=10.0, max_w=CONTENT_W, bold=False, color=INK, leading=1.35):
        for ln in wrap(s, size, max_w, bold):
            self.text(x, y, ln, size, bold, color)
            y += size * leading
        return y

    def save(self, path):
        objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
                "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
                "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
        kids = []
        for ops in self.pages:
            data = zlib.compress("\n".join(ops).encode("latin-1"))
            objs.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")
            objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Resources << /Font << /F1 3 0 R "
                        "/F2 4 0 R >> >> /Contents %d 0 R >>" % (PAGE_W, PAGE_H, len(objs)))
            kids.append("%d 0 R" % len(objs))
        objs[1] = "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(kids), len(kids))
        out, offsets = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
        for i, o in enumerate(objs, 1):
            offsets.append(len(out))
            body = o if isinstance(o, bytes) else o.encode("latin-1")
            out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
        out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
        with open(path, "wb") as f:
            f.write(bytes(out))

# ------------------------------------------------------------------ the numbers


def setup_stats(rows, methods, run=None):
    """Per setup in `run` (SETUPS by default) over the searches every one of them was replayed on: n, share first
    (R@1) with a 95 % bootstrap interval, share in the top 5 (R@5) and the mean reciprocal rank."""
    run = SETUPS if run is None else run
    keys = [methods[k] for k, _, _ in run]
    full = [r for r in rows if all(k in r["m"] for k in keys)] if keys else []
    out = {}
    for key, _, _ in run:
        v = [float(r["m"][methods[key]]) for r in full]
        first = [1 if x >= 1 - 1e-12 else 0 for x in v]
        st = {"n": len(v), "r1": None, "lo": None, "hi": None, "r5": None, "mrr": None}
        if v:
            rnd = random.Random(64)
            boots = sorted(sum(rnd.choices(first, k=len(first))) / float(len(first)) for _ in range(2000))
            st.update(r1=sum(first) / float(len(v)), lo=boots[49], hi=boots[1949],
                      r5=sum(1 for x in v if x >= 0.2 - 1e-12) / float(len(v)), mrr=sum(v) / len(v))
        out[key] = st
    return out, full


def plain_verdicts(rep):
    """The report's own verdict rule (report.build), in plain sentences. A pair the profile can't run (no
    challenger, no reranker: its "off") is said to be off, never read as a tie. No sentence states a model's
    memory or speed: those differ from tier to tier."""
    groups = [{g["group"]: g for g in p["groups"]}.get("all") for p in rep["pairs"]]
    if not rep["ready"]:
        return ["Not enough searches yet: %d of the %d confirmed searches the comparison needs have been replayed, "
                "so these charts are a preview and nothing is decided."
                % (rep["counts"]["replayed"], rep["min_found"])]
    v = [(g or {}).get("verdict", "no data") for g in groups]
    off = [p.get("off") for p in rep["pairs"]]
    out = []
    if off[0]:
        out.append("Switch: not compared on this profile (%s)." % off[0])
    elif v[0] == "A better":
        out.append("Switch: the smaller model with the reranker found your answers measurably better than the main "
                   "model, and it is the smaller of the two.")
    elif v[0] == "B better":
        out.append("Keep the main model: it found your answers measurably better than the smaller one.")
    else:
        out.append("Keep the main model: the smaller one did no measurably better on your searches, and the rule "
                   "agreed before any data existed switches only for a measurable gain. A tie does mean the smaller "
                   "model would serve you as well.")
    if off[2]:
        out.append("The reranker: not compared on this profile (%s)." % off[2])
    elif v[2] == "A better":
        out.append("Keep the reranker: it put your answer measurably higher than the main model alone.")
    else:
        out.append("Drop the reranker: it did no measurably better than the main model alone, and every search "
                   "is faster without it.")
    if off[1]:
        out.append("Fast mode: not compared on this profile (%s)." % off[1])
    elif v[1] == "A better":
        out.append("In fast mode the smaller model was measurably better.")
    elif v[1] == "B better":
        out.append("In fast mode the main model was measurably better.")
    else:
        out.append("In fast mode the two models did about the same.")
    return out


def _pct(x):
    return "-" if x is None else "%d%%" % round(100 * x)

# ------------------------------------------------------------------ drawing


def _bar_style(key):
    color = BLUE if key.endswith("main") else ORANGE
    return (color, None) if key.startswith("rr_") else (WHITE, color)          # (fill, outline)


def _setup_bar(pdf, x, y, w, h, key):
    fill, outline = _bar_style(key)
    if outline is None:
        pdf.rect(x, y, w, h, fill=fill, round_right=3)
    else:
        pdf.rect(x + 0.75, y + 0.75, max(0.0, w - 1.5), h - 1.5, fill=WHITE, stroke=outline, lw=1.5, round_right=3)


def _legend(pdf, x, y, items):
    for i, (key, label) in enumerate(items):
        cx, cy = x + (i % 2) * (CONTENT_W / 2.0), y + (i // 2) * 14
        _setup_bar(pdf, cx, cy - 8, 16, 9, key)
        pdf.text(cx + 22, cy, label, 8.5, color=INK2)
    return y + 14 * ((len(items) + 1) // 2)


def _axis(pdf, x, y_top, y_bot, w, ticks=(0, 0.25, 0.5, 0.75, 1.0)):
    for t in ticks:
        gx = x + w * t
        pdf.line(gx, y_top, gx, y_bot, GRID, 0.6)
        lab = "%d%%" % round(100 * t)
        pdf.text(gx - text_width(lab, 7.5) / 2.0, y_bot + 10, lab, 7.5, color=MUTED)


def _chart_first(pdf, y, stats, n, run):
    pdf.text(MARGIN, y, "How often each setup put your answer first", 12.5, bold=True)
    y += 15
    pdf.paragraph(MARGIN, y, "Share of the %d confirmed searches where the answer you used was the top result. "
                  "The thin line is the 95%% range: with this many searches the true share lies in it." % n,
                  9, color=INK2)
    y += 30
    bar_x, bar_w, bar_h, gap = MARGIN, 300.0, 13.0, 30.0
    top = y - 4
    for i, (key, name, note) in enumerate(run):
        st = stats[key]
        by = y + i * gap
        pdf.text(bar_x, by + 9, name + (" (%s)" % note if note else ""), 9.5, bold=(key == "rr_main"))
        if st["r1"] is not None:
            _setup_bar(pdf, bar_x, by + 12, bar_w * st["r1"], bar_h, key)
            yy = by + 12 + bar_h / 2.0
            pdf.line(bar_x + bar_w * st["lo"], yy, bar_x + bar_w * st["hi"], yy, INK, 1.0)
            for edge in (st["lo"], st["hi"]):
                pdf.line(bar_x + bar_w * edge, yy - 3, bar_x + bar_w * edge, yy + 3, INK, 1.0)
            lab = "%s first  ·  top 5: %s  ·  score %.2f" % (_pct(st["r1"]), _pct(st["r5"]), st["mrr"])
            pdf.text(bar_x + bar_w + 10, by + 22, lab, 9, color=INK2)
    bottom = y + len(run) * gap
    _axis(pdf, bar_x, top + 8, bottom, bar_w)
    return bottom + 22


def _chart_questions(pdf, y, rep, methods_by_key, run):
    pdf.text(MARGIN, y, "The three questions, search by search", 12.5, bold=True)
    y += 15
    pdf.paragraph(MARGIN, y, "Each search counts once: which setup put your answer higher, or both the same. "
                  "\"Measurably\" means the difference holds up statistically (95% range clear of zero, sign test "
                  "p < 0.05).", 9, color=INK2)
    y += 32
    pair_keys = [("rr_ch", "rr_main"), ("vec_ch", "vec_main"), ("rr_main", "vec_main")]
    for qi, p in enumerate(rep["pairs"]):
        g = {x["group"]: x for x in p["groups"]}.get("all")
        a_key, b_key = pair_keys[qi]
        pdf.text(MARGIN, y, "%d. %s" % (qi + 1, QUESTIONS[qi]), 10.5, bold=True)
        y += 8
        if p.get("off"):
            pdf.text(MARGIN, y + 12, "not compared on this profile (%s)" % p["off"], 9, color=MUTED)
            y += 34
            continue
        if not g or not g["n"]:
            pdf.text(MARGIN, y + 12, "no searches replayed with both setups yet", 9, color=MUTED)
            y += 34
            continue
        n, wins, losses = g["n"], g["wins"], g["losses"]
        ties = n - wins - losses
        x, segs = MARGIN, [(wins, a_key), (ties, None), (losses, b_key)]
        for cnt, key in segs:
            w = CONTENT_W * cnt / float(n)
            if w <= 0:
                continue
            seg_w = max(0.0, w - 2)                                   # a 2-pt surface gap between segments
            if key is None:
                pdf.rect(x, y, seg_w, 16, fill=TIE)
            else:
                fill, outline = _bar_style(key)
                if outline is None:
                    pdf.rect(x, y, seg_w, 16, fill=fill)
                else:
                    pdf.rect(x + 0.75, y + 0.75, max(0.0, seg_w - 1.5), 14.5, fill=WHITE, stroke=outline, lw=1.5)
            x += w
        y += 28
        a_name = dict((k, nm) for k, nm, _ in run)[a_key]
        b_name = dict((k, nm) for k, nm, _ in run)[b_key]
        pdf.text(MARGIN, y, "%s higher: %d     same: %d     %s higher: %d" % (a_name, wins, ties, b_name, losses),
                 9, color=INK2)
        y += 13
        verdict = {"A better": "%s measurably better" % a_name, "B better": "%s measurably better" % b_name}.get(
            g["verdict"], "No measurable difference")
        pdf.text(MARGIN, y, "%s  (score difference %+.3f, 95%% range %+.3f to %+.3f, p = %.3f)"
                 % (verdict, g["d_mrr"], g["lo"], g["hi"], g["p"]), 9, bold=True)
        y += 24
    return y


def _chart_sources(pdf, y, rows, methods, run):
    pdf.text(MARGIN, y, "By kind of source", 12.5, bold=True)
    y += 15
    pdf.paragraph(MARGIN, y, "The same share-first measure, split by where your answer was. A panel with fewer "
                  "than 10 searches is too small to judge on its own.", 9, color=INK2)
    y += 30
    col_w, panel_h = (CONTENT_W - 24) / 2.0, 104.0
    panels = source_panels(rows)
    for i, (src, label) in enumerate(panels):
        px, py = MARGIN + (i % 2) * (col_w + 24), y + (i // 2) * (panel_h + 14)
        sub = [r for r in rows if r["src"] == src]
        stats, full = setup_stats(sub, methods, run)
        n = len(full)
        pdf.text(px, py, "%s  ·  %d search%s%s" % (label, n, "" if n == 1 else "es",
                                                  "  (too few to judge)" if 0 < n < 10 else ""), 10, bold=True)
        if not n:
            pdf.text(px, py + 18, "no confirmed searches yet", 9, color=MUTED)
            continue
        bw = col_w - 70
        for j, (key, name, _) in enumerate(run):
            st = stats[key]
            by = py + 10 + j * 22
            pdf.text(px, by + 8, name, 8, color=INK2)
            _setup_bar(pdf, px, by + 11, bw * st["r1"], 8, key)
            pdf.text(px + bw * st["r1"] + 6, by + 18, _pct(st["r1"]), 8.5, color=INK)
    return y + ((len(panels) + 1) // 2) * (panel_h + 14)


def _table(pdf, y, stats, run):
    pdf.text(MARGIN, y, "The numbers", 12.5, bold=True)
    y += 18
    cols = [(MARGIN, "Setup"), (MARGIN + 230, "First"), (MARGIN + 290, "Top 5"), (MARGIN + 350, "Score"),
            (MARGIN + 410, "Searches")]
    for x, h in cols:
        pdf.text(x, y, h, 9, bold=True, color=INK2)
    y += 5
    pdf.line(MARGIN, y, MARGIN + CONTENT_W, y, GRID, 0.8)
    for key, name, note in run:
        st = stats[key]
        y += 15
        vals = [name + (" (%s)" % note if note else ""), _pct(st["r1"]), _pct(st["r5"]),
                "-" if st["mrr"] is None else "%.3f" % st["mrr"], str(st["n"])]
        for (x, _), v in zip(cols, vals):
            pdf.text(x, y, v, 9)
    return y + 22


def render(rep, rows, path):
    """Two A4 pages. Returns the path."""
    from hayfind import report
    main, challenger, rerank = report.MAIN, report.CHALLENGER, report.RERANK
    run = setups(main, challenger, rerank)
    names = {"main": model_name(main), "challenger": model_name(challenger), "rerank": model_name(rerank)}
    methods = report.method_names(main, challenger, rerank)
    stats, full = setup_stats(rows, methods, run)
    c = rep["counts"]
    pdf = Pdf()
    pdf.new_page()
    y = MARGIN + 14
    pdf.text(MARGIN, y, "hayfind: which setup found your answers", 18, bold=True)
    y += 18
    sub = ("%d searches where you confirmed the answer, each replayed with %s  ·  %s"
           % (len(full), setups_phrase(len(run)), rep["at"][:10]))
    if not rep["ready"]:
        sub = "Preview: %d of %d confirmed searches so far  ·  %s" % (c["replayed"], rep["min_found"], rep["at"][:10])
    pdf.text(MARGIN, y, sub, 9.5, color=INK2)
    y += 26
    pdf.text(MARGIN, y, "The verdict", 12.5, bold=True)
    y += 16
    for s in plain_verdicts(rep):
        y = pdf.paragraph(MARGIN, y, s, 10.5) + 4
    y += 8
    y = _legend(pdf, MARGIN, y, legend_labels(run, names, rerank))
    y = _chart_first(pdf, y + 6, stats, len(full), run)
    _chart_questions(pdf, y + 4, rep, methods, run)
    pdf.new_page()
    y = MARGIN + 14
    y = _chart_sources(pdf, y, rows, methods, run)
    y = _table(pdf, y + 6, stats, run)
    pdf.text(MARGIN, y, "How to read it", 10.5, bold=True)
    y += 14
    for s in ["Score is the average of 1 / the answer's rank: 1.00 means always first, 0.50 means second on "
              "average. \"First\" and \"Top 5\" are shares of the searches.",
              models_line(names) if main else "Models: none by meaning on this profile.",
              caveat_line(rep, main, rerank),
              "Counts: %d searches logged, %d marked, %d with a confirmed answer, %d replayed."
              % (c["searches"], c["marked"], c["found"], c["replayed"])]:
        y = pdf.paragraph(MARGIN, y, s, 8.5, color=INK2) + 4
    pdf.text(MARGIN, PAGE_H - 28, "hayfind real-use report  ·  generated %s" % rep["at"],
             7.5, color=MUTED)
    pdf.save(path)
    return path
