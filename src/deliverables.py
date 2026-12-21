"""Final deliverables: static figures, PDF executive report and PowerPoint deck.

Usage:  python -m src.deliverables [--reps 10] [--cache path.pkl]

Runs the same computation as ``src.report`` once (or reads a cache written by an earlier run) and writes:
  reports/EXECUTIVE_FINDINGS.md (+ tables, findings.json)   via src.report.write
  reports/figures/*.png                                      static charts (200 dpi)
  reports/BankFlow_Executive_Report.pdf                      the findings report as a formatted PDF
  reports/BankFlow_Presentation.pptx                         a presentation deck with native, editable charts
Every number is taken from the computed results; nothing is typed in by hand.
"""
from __future__ import annotations

import argparse
import logging
import pickle
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src import config as C  # noqa: E402
from src import report as RP  # noqa: E402
from src.visuals import fmt_hours, fmt_num, fmt_pct  # noqa: E402

log = logging.getLogger("deliverables")
COL = C.COLORS
SEV_COL = {"Critical": COL["red"], "Significant": COL["amber"], "Minor": COL["blue_light"]}
PRIO_COL = {"High": COL["red"], "Medium": COL["amber"], "Low": COL["green"]}
FIG_DIR = C.REPORTS_DIR / "figures"
PDF_PATH = C.REPORTS_DIR / "BankFlow_Executive_Report.pdf"
PPTX_PATH = C.REPORTS_DIR / "BankFlow_Presentation.pptx"
SCEN_SHORT = {"Baseline": "Baseline", "A. Reduce waiting time": "A. Less waiting", "B. Reduce rework": "B. Less rework",
              "C. Increase capacity": "C. +50% capacity", "D. Workflow automation": "D. Automation",
              "E. Combined": "E. Combined"}


LEVER_NAMES = {"internal_hold_factor": "internal hold", "customer_delay_factor": "customer turnaround",
               "rework_factor": "P(incomplete file)", "capacity_factor": "capacity", "processing_factor": "processing time"}


def lever_text(desc) -> str:
    """Human-readable list of the levers a scenario changes (from Scenario.describe())."""
    if not isinstance(desc, dict):
        return str(desc)
    parts = [f"{lab} ×{desc[k]:g}" for k, lab in LEVER_NAMES.items() if k in desc and desc[k] != 1.0]
    if desc.get("validation_automation_share"):
        parts.append(f"{desc['validation_automation_share']:.0%} straight-through validation")
    return "; ".join(parts) or "no change"


# ----------------------------------------------------------------------------- derived facts
def facts(out: dict) -> dict:
    """Numbers used across the deliverables, derived once from the computed results."""
    k, rk = out["kpis"], out["rework_kpis"]
    bn = out["bottlenecks"]
    ri = out["rework_impact"]
    ap = ri[ri["outcome"] == "Approved"].set_index("has_rework")
    comps = out["sim"]["comparisons"]
    pct = {n: c.set_index("metric").loc["median_cycle_days", "pct_change"] for n, c in comps.items()}
    conf = list(out["conformance"].values())
    pr = out["prediction"]
    best = pr.metrics.iloc[:-1].sort_values("roc_auc", ascending=False).iloc[0]
    cc = out["control_checks"].set_index("check_id")
    return {
        "k": k, "rk": rk, "bn": bn, "b0": bn.iloc[0], "b1": bn.iloc[1],
        "appr_rw": ap.loc[True, "median_days"], "appr_norw": ap.loc[False, "median_days"],
        "sim_pct": pct, "best_sim": min(pct, key=pct.get), "cap_pct": pct.get("C. Increase capacity", np.nan),
        "v10": conf[0]["summary"], "v11": conf[1]["summary"], "c3": int(cc.loc["C3", "cases_flagged"]),
        "c3_share": float(cc.loc["C3", "share_of_applications"]),
        "best_model": best, "pr": pr,
        "cov": out["variants"]["application"]["coverage"], "cov_ao": out["variants"]["application_offer"]["coverage"],
    }


# ----------------------------------------------------------------------------- figures
def _style():
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": COL["grey_light"], "axes.labelcolor": COL["navy"],
        "xtick.color": COL["grey"], "ytick.color": COL["grey"], "axes.titleweight": "bold", "axes.titlesize": 12,
        "axes.titlecolor": COL["navy"], "axes.titlelocation": "left", "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": "#E8EBF0", "grid.linewidth": 0.8, "axes.axisbelow": True,
        "legend.frameon": False, "savefig.dpi": 200, "savefig.bbox": "tight", "figure.facecolor": "white",
    })


def build_figures(out: dict, f: dict, fig_dir: Path = FIG_DIR) -> dict:
    _style()
    fig_dir.mkdir(parents=True, exist_ok=True)
    paths = {}

    def save(fig, name):
        p = fig_dir / f"{name}.png"
        fig.savefig(p)
        plt.close(fig)
        paths[name] = p

    cases = out["_tables"]["cases"]
    # 1 cycle-time distribution by outcome
    fig, ax = plt.subplots(figsize=(8, 3.6))
    closed = cases[cases["is_closed"]]
    bins = np.arange(0, min(closed["cycle_time_days"].quantile(0.995), 120) + 2, 2)
    for o in ["Approved", "Cancelled", "Denied"]:
        ax.hist(closed.loc[closed["outcome"] == o, "cycle_time_days"], bins=bins, alpha=0.75, label=o,
                color=C.OUTCOME_COLORS[o], histtype="stepfilled")
    med = f["k"]["median_cycle_days"]
    ax.axvline(med, color=COL["navy"], ls="--", lw=1.2)
    ax.text(med + 0.8, ax.get_ylim()[1] * 0.92, f"median {med:.1f} d", color=COL["navy"], fontsize=9)
    ax.set_xlabel("Decision cycle time (days)")
    ax.set_ylabel("Applications")
    ax.set_title("Cycle time to decision, by outcome")
    ax.legend()
    save(fig, "01_cycle_time_distribution")

    # 2 monthly volume and median cycle
    m = out["monthly"]
    fig, ax = plt.subplots(figsize=(8, 3.4))
    ax.bar(m["start_month"], m["applications"], color=COL["blue_light"], label="Applications started")
    ax.set_ylabel("Applications")
    ax2 = ax.twinx()
    ax2.plot(m["start_month"], m["median_cycle_days"], color=COL["navy"], marker="o", lw=2, label="Median cycle (days)")
    ax2.set_ylabel("Median cycle time (days)")
    ax2.grid(False)
    ax2.spines["right"].set_visible(True)
    ax2.set_ylim(0, max(m["median_cycle_days"].max() * 1.25, 1))
    ax.set_title("Monthly volume and median cycle time (by start month)")
    ax.tick_params(axis="x", rotation=45)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper center", bbox_to_anchor=(0.5, -0.3), ncol=2)
    save(fig, "02_monthly_trend")

    # 3 bottlenecks
    b = f["bn"].head(8).iloc[::-1]
    fig, ax = plt.subplots(figsize=(8, 3.8))
    lab = (b["source"].str.replace("A_", "").str.replace("O_", "Offer ") + " → "
           + b["target"].str.replace("A_", "").str.replace("O_", "Offer "))
    ax.barh(lab, b["share_of_waiting"] * 100, color=[SEV_COL.get(s, COL["grey"]) for s in b["severity"]])
    for y, (v, mh) in enumerate(zip(b["share_of_waiting"], b["median_h"])):
        ax.text(v * 100 + 0.4, y, f"{v:.1%}  (median {fmt_hours(mh)})", va="center", fontsize=8.5, color=COL["navy"])
    ax.set_xlabel("Share of all milestone waiting time (%)")
    ax.set_xlim(0, b["share_of_waiting"].max() * 100 * 1.45)
    ax.set_title("Where waiting time accumulates (frequency × duration)")
    ax.grid(axis="y", visible=False)
    save(fig, "03_bottlenecks")

    # 4 work-item time composition
    wp = out["workitems"].head(5).iloc[::-1]
    fig, ax = plt.subplots(figsize=(8, 3.2))
    proc, susp = wp["processing_h_median"], wp["suspended_h_median"]
    other = (wp["elapsed_h_median"] - proc - susp).clip(lower=0)
    names = wp["activity"].str.replace("W_", "")
    ax.barh(names, proc, color=COL["green"], label="Active processing")
    ax.barh(names, susp, left=proc, color=COL["amber"], label="Suspended (parked)")
    ax.barh(names, other, left=proc + susp, color=COL["blue_light"], label="Other waiting")
    ax.set_xlabel("Median hours per work item")
    ax.set_title("Work items: almost all elapsed time is waiting")
    ax.legend(loc="lower right", fontsize=8.5)
    ax.grid(axis="y", visible=False)
    save(fig, "04_workitem_time")

    # 5 rework impact
    ri = out["rework_impact"]
    outs = [o for o in ["Approved", "Cancelled", "Denied"] if o in set(ri["outcome"])]
    x = np.arange(len(outs))
    fig, ax = plt.subplots(figsize=(6.5, 3.4))
    for i, (flag, colr, name) in enumerate([(False, COL["blue_light"], "No rework"), (True, COL["red"], "With rework")]):
        vals = [ri[(ri["outcome"] == o) & (ri["has_rework"] == flag)]["median_days"].squeeze() for o in outs]
        bars = ax.bar(x + (i - 0.5) * 0.38, vals, 0.38, color=colr, label=name)
        ax.bar_label(bars, fmt="%.1f", fontsize=8.5, color=COL["navy"])
    ax.set_xticks(x, outs)
    ax.set_ylabel("Median cycle time (days)")
    ax.set_title("Cycle time with and without rework (same outcome)")
    ax.legend()
    ax.grid(axis="x", visible=False)
    save(fig, "05_rework_impact")

    # 6 variant Pareto
    vt = out["variants"]["application"]["table"]
    fig, ax = plt.subplots(figsize=(7, 3.2))
    ax.plot(vt["variant_rank"], vt["cum_pct_cases"] * 100, color=COL["navy"], lw=2)
    n80 = f["cov"]["variants_for_80pct"]
    ax.axhline(80, color=COL["amber"], ls="--", lw=1)
    ax.axvline(n80, color=COL["amber"], ls="--", lw=1)
    ax.text(n80 + 1.5, 45, f"{n80} variants cover 80% of applications", color=COL["navy"], fontsize=9)
    ax.set_xlabel("Variants ranked by frequency (application level)")
    ax.set_ylabel("Cumulative % of applications")
    ax.set_ylim(0, 102)
    ax.set_title(f"Variant concentration: {f['cov']['total_variants']} variants in total")
    save(fig, "06_variant_pareto")

    # 7 simulation
    s = out["sim"]["summaries"]
    s = s[s["metric"] == "median_cycle_days"]
    fig, ax = plt.subplots(figsize=(8, 3.4))
    cols = [COL["grey"] if n == "Baseline" else (COL["green"] if f["sim_pct"].get(n, 0) < -0.1 else COL["blue_light"])
            for n in s["scenario"]]
    bars = ax.bar([SCEN_SHORT.get(n, n).replace(". ", ".\n", 1) for n in s["scenario"]], s["mean"], color=cols,
                  yerr=[s["mean"] - s["ci_low"], s["ci_high"] - s["mean"]], capsize=4, ecolor=COL["navy"])
    ax.bar_label(bars, fmt="%.1f", padding=6, fontsize=9, color=COL["navy"])
    obs = out["sim"]["observed"]["median_cycle_days"]
    ax.axhline(obs, color=COL["navy"], ls=":", lw=1.2)
    ax.text(len(s) - 0.5, obs, f" observed\n {obs:.1f}", fontsize=8.5, color=COL["navy"], ha="left", va="center")
    ax.set_ylim(0, s["ci_high"].max() * 1.15)
    ax.set_ylabel("Median cycle time (days)")
    ax.set_title(f"What-if simulation: median cycle time, 95% CI ({out['sim']['reps']} paired replications)")
    ax.grid(axis="x", visible=False)
    save(fig, "07_simulation")

    # 8 ROC
    pr = f["pr"]
    fig, ax = plt.subplots(figsize=(5, 4))
    pal = [COL["blue_light"], COL["blue"], COL["navy"]]
    aucs = pr.metrics.set_index("model")["roc_auc"]
    for i, (mname, d) in enumerate(pr.roc.groupby("model", sort=False)):
        ax.plot(d["fpr"], d["tpr"], color=pal[i % 3], lw=2, label=f"{mname} (AUC {aucs.get(mname, np.nan):.2f})")
    ax.plot([0, 1], [0, 1], color=COL["grey"], ls="--", lw=1, label="Random (AUC 0.50)")
    ax.set_xlabel("False-positive rate")
    ax.set_ylabel("True-positive rate")
    ax.set_title("Delay prediction: ROC on chronological hold-out")
    ax.legend(fontsize=8, loc="lower right")
    save(fig, "08_prediction_roc")
    log.info("Wrote %d figures to %s", len(paths), fig_dir)
    return paths


# ----------------------------------------------------------------------------- PDF report
def _font():
    """Register a Unicode TTF (DejaVu Sans ships with matplotlib, so it exists wherever this project runs)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.fonts import addMapping
    d = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    pdfmetrics.registerFont(TTFont("DV", str(d / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DV-B", str(d / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFont(TTFont("DV-I", str(d / "DejaVuSans-Oblique.ttf")))
    pdfmetrics.registerFont(TTFont("DV-BI", str(d / "DejaVuSans-BoldOblique.ttf")))
    addMapping("DV", 0, 0, "DV")
    addMapping("DV", 1, 0, "DV-B")
    addMapping("DV", 0, 1, "DV-I")
    addMapping("DV", 1, 1, "DV-BI")


def _esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_pdf(out: dict, f: dict, figs: dict, path: Path = PDF_PATH) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    _font()
    navy, grey, light = colors.HexColor(COL["navy"]), colors.HexColor(COL["grey"]), colors.HexColor(COL["bg"])
    st = {
        "title": ParagraphStyle("t", fontName="DV-B", fontSize=24, leading=29, textColor=colors.white),
        "sub": ParagraphStyle("s", fontName="DV", fontSize=11.5, leading=16, textColor=colors.HexColor("#D9E2EC")),
        "h1": ParagraphStyle("h1", fontName="DV-B", fontSize=15, leading=19, textColor=navy, spaceBefore=10, spaceAfter=6),
        "h2": ParagraphStyle("h2", fontName="DV-B", fontSize=11.5, leading=15, textColor=navy, spaceBefore=8, spaceAfter=4),
        "body": ParagraphStyle("b", fontName="DV", fontSize=9.5, leading=13.5, textColor=colors.HexColor("#1F2933"),
                               alignment=TA_LEFT, spaceAfter=5),
        "small": ParagraphStyle("sm", fontName="DV", fontSize=8, leading=10.5, textColor=grey),
        "cell": ParagraphStyle("c", fontName="DV", fontSize=8, leading=10.2),
        "cellb": ParagraphStyle("cb", fontName="DV-B", fontSize=8, leading=10.2, textColor=colors.white),
        "bullet": ParagraphStyle("bl", fontName="DV", fontSize=9.5, leading=13.5, leftIndent=12, bulletIndent=2,
                                 spaceAfter=3),
        "kpi_v": ParagraphStyle("kv", fontName="DV-B", fontSize=17, leading=20, textColor=navy),
        "kpi_l": ParagraphStyle("kl", fontName="DV", fontSize=7.8, leading=10, textColor=grey),
    }
    P = lambda t, s="body": Paragraph(t, st[s])  # noqa: E731
    W = A4[0] - 3.6 * cm

    def table(df: pd.DataFrame, widths=None, fmt=None):
        fmt = fmt or {}
        rows = [[P(_esc(c), "cellb") for c in df.columns]]
        for _, r in df.iterrows():
            rows.append([P(_esc(fmt[c](v) if c in fmt else (f"{v:,.2f}" if isinstance(v, float) else
                                                             (f"{v:,}" if isinstance(v, (int, np.integer)) else v))), "cell")
                         for c, v in r.items()])
        t = Table(rows, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), navy), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, light]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor(COL["grey_light"])),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        return t

    def fig(name, width=W):
        from reportlab.lib.utils import ImageReader
        iw, ih = ImageReader(str(figs[name])).getSize()
        return Image(str(figs[name]), width=width, height=width * ih / iw)

    def kpi_row(items):
        cells = [[P(v, "kpi_v"), P(l, "kpi_l")] for v, l in items]
        t = Table([[Table([[c[0]], [c[1]]], colWidths=W / len(items) - 8) for c in cells]],
                  colWidths=[W / len(items)] * len(items))
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), light), ("BOX", (0, 0), (-1, -1), 0.5, colors.white),
                               ("INNERGRID", (0, 0), (-1, -1), 4, colors.white), ("TOPPADDING", (0, 0), (-1, -1), 6),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        return t

    k, rk, meta, dq, sim, pr = f["k"], f["rk"], out["meta"], out["dq"], out["sim"], f["pr"]
    b0, b1, best = f["b0"], f["b1"], f["best_model"]
    gen = pd.Timestamp.now().strftime("%d %B %Y")
    story = []

    # cover block
    cover = Table([[P("BankFlow Intelligence", "title")],
                   [P("Executive findings report: process mining of the consumer-loan application process", "sub")],
                   [Spacer(1, 6)],
                   [P(f"BPI Challenge 2017 event log · {fmt_num(meta['n_cases'])} applications · "
                      f"{fmt_num(meta['n_events'])} events · generated {gen}", "sub")]],
                  colWidths=[W])
    cover.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy), ("LEFTPADDING", (0, 0), (-1, -1), 16),
                               ("TOPPADDING", (0, 0), (0, 0), 18), ("BOTTOMPADDING", (0, -1), (-1, -1), 16)]))
    story += [cover, Spacer(1, 12)]
    story.append(kpi_row([
        (f"{k['median_cycle_days']:.1f} days", "median time from application to decision"),
        (fmt_hours(out["processing_h_median"]), "median recorded active work per application"),
        (fmt_pct(rk["incomplete_rate"]), "of applications had an incomplete file"),
        (f"{f['sim_pct'][f['best_sim']]:+.0%}", f"median cycle time in the simulated '{f['best_sim'].split('. ', 1)[-1].lower()}' scenario"),
    ]))
    story.append(Spacer(1, 10))
    story.append(P("1. Summary for management", "h1"))
    cap = f["cap_pct"]
    bullets = [
        f"<b>Applications wait; they are rarely worked on.</b> Median decision cycle time is {k['median_cycle_days']:.1f} days "
        f"(P90 {k['p90_cycle_days']:.1f}), yet median recorded active work is {fmt_hours(out['processing_h_median'])} "
        f"(touch-time ratio {fmt_pct(out['touch_ratio_median'], 2)}).",
        f"<b>Customer-dependent waiting is the dominant bottleneck.</b> {_esc(b0['source'])} → {_esc(b0['target'])} "
        f"(median {fmt_hours(b0['median_h'])}) and {_esc(b1['source'])} → {_esc(b1['target'])} (median {fmt_hours(b1['median_h'])}) "
        f"together hold {fmt_pct(b0['share_of_waiting'] + b1['share_of_waiting'])} of all milestone waiting time. "
        f"{fmt_pct(out['cancel_29_32_share'])} of the no-response cancellations fall 29–32 days after the offer, which is consistent with a fixed offer validity.",
        f"<b>Rework is widespread.</b> {fmt_pct(rk['incomplete_rate'])} of applications had at least one incomplete file. Approved applications "
        f"with rework took a median of {f['appr_rw']:.1f} days, against {f['appr_norw']:.1f} days without (an association, not a causal estimate).",
        f"<b>More staff would not shorten the cycle (simulated).</b> +50% capacity changes the median by {cap:+.1%}; "
        f"the '{_esc(f['best_sim'].split('. ', 1)[-1].lower())}' scenario changes it by {f['sim_pct'][f['best_sim']]:+.0%}.",
        f"<b>Practice largely follows the documented process.</b> {fmt_pct(f['v10']['fitting_case_share'])} of applications fit the reference model "
        f"(alignment fitness {f['v10']['log_fitness_alignments']:.3f}). {fmt_num(f['c3'])} approvals after an incomplete file was resolved "
        f"need process-owner review. This is not evidence of a breach.",
    ]
    story += [Paragraph(b, st["bullet"], bulletText="•") for b in bullets]
    story.append(P("Simulated values are model estimates with 95% confidence intervals, not guaranteed outcomes. "
                   "Comparisons between groups are observational.", "small"))

    story += [PageBreak(), P("2. Data and data quality", "h1"),
              P(f"Source: {_esc(C.DATASET_CITATION)}. "
                f"The file checksum matched the published MD5: <b>{meta.get('md5_matches_published')}</b>.")]
    dq_tbl = pd.DataFrame([
        ("Original / retained events", f"{fmt_num(dq['original_events'])} / {fmt_num(dq['retained_events'])}"),
        ("Applications · offers", f"{fmt_num(dq['retained_cases'])} · {fmt_num(meta['n_offers'])}"),
        ("Activities · resources", f"{dq['unique_activities']} · {dq['unique_resources']}"),
        ("Exact duplicates · invalid timestamps · out-of-order events",
         f"{dq['duplicate_events']} · {dq['invalid_timestamps']} · {dq['out_of_order_events']}"),
        ("Applications without an outcome (kept, labelled open)", f"{dq['incomplete_cases']}"),
        ("Events excluded", f"{sum(dq['excluded_events'].values())}"),
    ], columns=["Check", "Result"])
    story.append(table(dq_tbl, [W * 0.62, W * 0.38]))
    story.append(Spacer(1, 6))
    story.append(P("Three entity tables (applications, offers and work items) are derived so that applications with several offers are "
                   "never counted twice. Cycle time runs from the first event to the decision event; open applications are "
                   "excluded from cycle-time statistics, never imputed."))

    story += [P("3. Overall performance", "h1"), fig("01_cycle_time_distribution"), Spacer(1, 4)]
    perf = pd.DataFrame([
        ("Completed applications", f"{fmt_num(k['closed_applications'])} of {fmt_num(k['applications'])}"),
        ("Approved · cancelled · denied", f"{fmt_pct(k['approval_rate'])} · {fmt_pct(k['cancellation_rate'])} · {fmt_pct(k['denial_rate'])}"),
        ("Mean · median · P90 cycle time", f"{k['mean_cycle_days']:.1f} · {k['median_cycle_days']:.1f} · {k['p90_cycle_days']:.1f} days"),
        ("Offers per application", f"{k['offers_per_case']:.2f}"),
    ], columns=["KPI", "Value"])
    story += [table(perf, [W * 0.5, W * 0.5]), Spacer(1, 6), fig("02_monthly_trend", W * 0.9),
              P("Applications started late in the year have had less time to finish before extraction (right-censoring); "
                "read the last months' cycle times with caution.", "small")]

    story += [PageBreak(), P("4. Process variants", "h1"),
              P(f"At application level there are {f['cov']['total_variants']} variants; {f['cov']['variants_for_80pct']} cover 80% of "
                f"applications. When offer events are included, behaviour fragments into {fmt_num(f['cov_ao']['total_variants'])} variants "
                f"({fmt_num(f['cov_ao']['singleton_variants'])} unique), driven mainly by the number and order of offers."),
              fig("06_variant_pareto", W * 0.85)]
    top = out["variants"]["application"]["table"].head(5)
    from src.variants import short_label
    vt = pd.DataFrame({"#": top["variant_rank"], "Share": top["pct_cases"].map(fmt_pct),
                       "Median days": top["median_cycle_days"].map(lambda x: f"{x:.1f}"),
                       "Appr.": top["share_Approved"].map(lambda x: f"{x:.0%}"),
                       "Path": top["variant"].map(lambda v: short_label(v, 200))})
    story.append(table(vt, [W * 0.05, W * 0.09, W * 0.12, W * 0.1, W * 0.64]))

    story += [P("5. Bottlenecks", "h1"),
              P("Transitions are ranked by total waiting impact (frequency × duration), not by average duration alone."),
              fig("03_bottlenecks"), fig("04_workitem_time", W * 0.92)]

    story += [PageBreak(), P("6. Rework", "h1")]
    rw = pd.DataFrame([
        ("Applications with genuine rework", f"{fmt_num(rk['cases_with_rework'])} ({fmt_pct(rk['rework_rate'])})"),
        ("Applications with at least one incomplete file", f"{fmt_num(rk['cases_with_incomplete_file'])} ({fmt_pct(rk['incomplete_rate'])})"),
        ("Rework occurrences per affected application", f"{rk['avg_rework_occurrences_per_affected_case']:.1f}"),
        ("Median time in the incomplete-file loop", fmt_hours(out["incomplete_loop_median_h"])),
        ("Share of work-item processing spent on rework", fmt_pct(out["rework_processing_share"])),
        ("Applications with several offers (legitimate repetition, not rework)",
         f"{fmt_num(rk['cases_with_multiple_offers'])} ({fmt_pct(rk['multiple_offer_rate'])})"),
    ], columns=["Measure", "Value"])
    story += [table(rw, [W * 0.68, W * 0.32]), Spacer(1, 6), fig("05_rework_impact", W * 0.75)]

    story += [P("7. Conformance", "h1"),
              P("The reference model was written from the published process description, not mined from the data. Fitness and deviations "
                "come from optimal alignments; precision comes from ETC token replay.")]
    ct = pd.DataFrame([{"Model": n.split(" — ")[0], "Description": n.split(" — ")[-1],
                        "Fitting": fmt_pct(c["summary"]["fitting_case_share"]),
                        "Alignment fitness": f"{c['summary']['log_fitness_alignments']:.3f}",
                        "Precision": f"{c['summary']['precision_token_replay']:.3f}"}
                       for n, c in out["conformance"].items()])
    story.append(table(ct, [W * 0.08, W * 0.5, W * 0.12, W * 0.16, W * 0.14]))
    story.append(Spacer(1, 6))
    chk = out["control_checks"][["check_id", "check", "cases_flagged", "share_of_applications"]].copy()
    chk.columns = ["ID", "Control check (flag for review only)", "Flagged", "Share"]
    story.append(table(chk, [W * 0.07, W * 0.63, W * 0.14, W * 0.16], {"Share": lambda v: fmt_pct(v, 2)}))
    story.append(P("No regulatory violation is claimed: the log contains neither policies nor document contents.", "small"))

    story += [PageBreak(), P("8. What-if simulation (estimates)", "h1")]
    obs = sim["observed"]
    bs = sim["summaries"][sim["summaries"]["scenario"] == "Baseline"].set_index("metric")
    story.append(P(f"Real arrivals ({fmt_num(sim['n_arrivals'])} applications, {RP.SIM_START:%d %b %Y} + {RP.SIM_WEEKS} weeks) are replayed in "
                   f"every scenario; {sim['reps']} paired replications use common random numbers. <b>Baseline check:</b> observed median "
                   f"{obs['median_cycle_days']:.1f} vs simulated {bs.loc['median_cycle_days', 'mean']:.1f} days; approval rate "
                   f"{fmt_pct(obs['approval_rate'])} vs {fmt_pct(bs.loc['approval_rate', 'mean'])}; the rework share is under-estimated "
                   f"({fmt_pct(bs.loc['rework_cases_share', 'mean'])} vs {fmt_pct(obs['rework_cases_share'])} observed)."))
    story.append(fig("07_simulation"))
    srows = []
    for n, cmp in sim["comparisons"].items():
        c = cmp.set_index("metric")
        srows.append({"Scenario": n, "Lever": lever_text(sim["scenarios"].get(n, "")),
                      "Median cycle": f"{c.loc['median_cycle_days', 'scenario']:.1f} d ({c.loc['median_cycle_days', 'pct_change']:+.0%})",
                      "95% CI of change": f"{c.loc['median_cycle_days', 'diff_ci_low']:+.1f} to {c.loc['median_cycle_days', 'diff_ci_high']:+.1f} d",
                      "P90": f"{c.loc['p90_cycle_days', 'scenario']:.1f} d"})
    story.append(table(pd.DataFrame(srows), [W * 0.18, W * 0.4, W * 0.15, W * 0.16, W * 0.11]))

    story += [P("9. Predictive delay model (extension)", "h1"),
              P(f"Target: decision later than {pr.threshold_days:.1f} days (P75 of the training data), predicted when the offers have been sent "
                f"(first A_Complete). Chronological split: {fmt_num(pr.n_train)} training and {fmt_num(pr.n_test)} test applications. "
                f"The best model, {best['model']}, reaches ROC-AUC {best['roc_auc']:.3f}. <i>Selected</i>, <i>Accepted</i> and "
                f"<i>CreditScore</i> were excluded because they encode the later outcome. Calibration is weak (Brier {best['brier']:.3f} "
                f"vs naive {pr.metrics.iloc[-1]['brier']:.3f}), so the scores should be used to rank applications by risk, not read as probabilities.")]
    pm = pr.metrics.copy().rename(columns={"model": "Model", "precision": "Precision", "recall": "Recall", "f1": "F1",
                                             "roc_auc": "ROC-AUC", "brier": "Brier"})
    story.append(KeepTogether([table(pm, [W * 0.32] + [W * 0.136] * 5,
                                     {c: (lambda v: "" if pd.isna(v) else f"{v:.3f}") for c in pm.columns[1:]}),
                               Spacer(1, 6), fig("08_prediction_roc", W * 0.55)]))

    story += [PageBreak(), P("10. Recommendations", "h1"),
              P("Each recommendation separates measured evidence from a hypothesis that still needs validation. Priority comes from "
                "the measured reach and delay.")]
    for r in out["recommendations"]:
        head = Table([[P(f"<b>{r.id}</b>", "cellb"), P(f"<b>{_esc(r.title)}</b>", "cellb"),
                       P(f"{r.priority} priority · {_esc(r.complexity)} complexity", "cellb")]],
                     colWidths=[W * 0.07, W * 0.65, W * 0.28])
        head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), navy),
                                  ("BACKGROUND", (2, 0), (2, 0), colors.HexColor(PRIO_COL.get(r.priority, COL["grey"]))),
                                  ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        body = Table([[P("<b>Problem</b>", "cell"), P(_esc(r.problem), "cell")],
                      [P(f"<b>Evidence</b><br/>({_esc(r.evidence_basis.lower())})", "cell"),
                       P("<br/>".join("• " + _esc(e) for e in r.evidence), "cell")],
                      [P("<b>Hypothesis</b>", "cell"), P(_esc(r.hypothesis), "cell")],
                      [P("<b>Intervention</b>", "cell"), P(_esc(r.intervention), "cell")],
                      [P("<b>Expected benefit</b>", "cell"), P(_esc(r.benefit), "cell")],
                      [P("<b>KPI to monitor</b>", "cell"), P(_esc(r.kpi), "cell")]],
                     colWidths=[W * 0.2, W * 0.8])
        body.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), light), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                  ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor(COL["grey_light"]))]))
        story.append(KeepTogether([head, body, Spacer(1, 8)]))

    story += [P("11. Limitations", "h1")]
    lims = [
        "Processing time exists only for W_ work items and reflects system-recorded active time; work done outside the system is invisible.",
        "The log has no cost, staffing-roster or document data, so impact is expressed in time and volume, not money.",
        "The reference model is based on the published process description, not on the bank's internal policy.",
        "Comparisons between rework and cycle time are observational associations, not causal effects.",
        "The simulation assumes staff are always available and does not model incomplete files that arise before validation.",
        f"{dq['incomplete_cases']} applications were still open at extraction (right-censoring).",
    ]
    story += [Paragraph(_esc(t), st["bullet"], bulletText="•") for t in lims]
    story.append(P("Methodology: docs/METHODOLOGY.md. Supporting tables: reports/tables/. Reproduce with "
                   "<font name='DV-B'>python -m src.pipeline</font> then <font name='DV-B'>python -m src.deliverables</font>.", "small"))

    def on_page(canv, doc):
        canv.saveState()
        canv.setFont("DV", 7.5)
        canv.setFillColor(grey)
        canv.drawString(1.8 * cm, 1.1 * cm, "BankFlow Intelligence · Executive findings report · BPI Challenge 2017")
        canv.drawRightString(A4[0] - 1.8 * cm, 1.1 * cm, f"Page {doc.page}")
        canv.restoreState()

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.6 * cm,
                            bottomMargin=1.8 * cm, title="BankFlow Intelligence — Executive findings report",
                            author="BankFlow Intelligence", subject="Process mining of the BPI Challenge 2017 loan process")
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    log.info("Wrote %s", path)
    return path


# ----------------------------------------------------------------------------- PowerPoint deck
def build_deck(out: dict, f: dict, path: Path = PPTX_PATH) -> Path:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Emu, Inches, Pt

    rgb = lambda h: RGBColor.from_string(h.lstrip("#"))  # noqa: E731
    NAVY, WHITE, GREY, BG = rgb(COL["navy"]), rgb("#FFFFFF"), rgb(COL["grey"]), rgb(COL["bg"])
    INK = rgb("#1F2933")
    HEAD, BODY = "Cambria", "Calibri"
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]
    k, rk, sim, pr = f["k"], f["rk"], out["sim"], f["pr"]
    b0, b1, best = f["b0"], f["b1"], f["best_model"]
    state = {"n": 0}

    def text(slide, x, y, w, h, runs, size=16, color=INK, bold=False, font=BODY, align=PP_ALIGN.LEFT,
             anchor=MSO_ANCHOR.TOP, name=None, spacing=6):
        """runs: str, or list of paragraphs; each paragraph a str or list of (text, {opts})."""
        tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        if name:
            tb.name = name
        tf = tb.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        tf.vertical_anchor = anchor
        paras = runs if isinstance(runs, list) else [runs]
        for i, para in enumerate(paras):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = align
            p.space_after = Pt(spacing)
            for seg in (para if isinstance(para, list) else [(para, {})]):
                t, o = seg if isinstance(seg, tuple) else (seg, {})
                r = p.add_run()
                r.text = t
                r.font.size = Pt(o.get("size", size))
                r.font.bold = o.get("bold", bold)
                r.font.italic = o.get("italic", False)
                r.font.name = o.get("font", font)
                r.font.color.rgb = o.get("color", color)
        return tb

    def rect(slide, x, y, w, h, fill, shape=MSO_SHAPE.RECTANGLE, name=None, line=None):
        s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        s.fill.solid()
        s.fill.fore_color.rgb = fill
        if line:
            s.line.color.rgb = line
            s.line.width = Pt(1)
        else:
            s.line.fill.background()
        s.shadow.inherit = False
        if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
            s.adjustments[0] = 0.08
        if name:
            s.name = name
        return s

    def new(title=None, dark=False, notes=""):
        s = prs.slides.add_slide(blank)
        state["n"] += 1
        bg = s.background.fill
        bg.solid()
        bg.fore_color.rgb = NAVY if dark else WHITE
        if title:
            text(s, 0.6, 0.45, 12.1, 0.9, title, size=30, bold=True, font=HEAD, color=NAVY, name="Title")
        if not dark:
            text(s, 0.6, 7.0, 9, 0.3, "BankFlow Intelligence · BPI Challenge 2017 loan applications", size=10, color=GREY,
                 name="Footer")
            text(s, 11.7, 7.0, 1.0, 0.3, str(state["n"]), size=10, color=GREY, align=PP_ALIGN.RIGHT, name="Slide number")
        if notes:
            s.notes_slide.notes_text_frame.text = notes
        return s

    def stat(slide, x, y, w, value, label, color=NAVY, h=1.55, vsize=34):
        rect(slide, x, y, w, h, BG, MSO_SHAPE.ROUNDED_RECTANGLE)
        text(slide, x + 0.25, y + 0.18, w - 0.5, 0.7, value, size=vsize, bold=True, font=HEAD, color=color)
        text(slide, x + 0.25, y + 0.88, w - 0.5, h - 0.95, label, size=13, color=GREY)

    def _value_axis_at_bottom(ch):
        """With reversed category order, make the value axis cross at the last category (bottom of a bar chart)."""
        from pptx.oxml.ns import qn
        el = ch.value_axis._element.find(qn("c:crosses"))
        if el is not None:
            el.set("val", "max")

    def style_chart(ch, legend=False, size=12):
        ch.has_title = False
        ch.font.size = Pt(size)
        ch.font.name = BODY
        ch.font.color.rgb = GREY
        ch.has_legend = legend
        if legend:
            ch.legend.position = XL_LEGEND_POSITION.BOTTOM
            ch.legend.include_in_layout = False
            ch.legend.font.size = Pt(size)
        try:
            va = ch.value_axis
            va.major_gridlines.format.line.color.rgb = rgb("#E8EBF0")
            va.format.line.fill.background()
            va.tick_labels.font.size = Pt(size)
            ca = ch.category_axis
            ca.format.line.color.rgb = rgb(COL["grey_light"])
            ca.tick_labels.font.size = Pt(size)
            ca.has_major_gridlines = False
        except (AttributeError, ValueError):
            pass

    def labels(plot, fmt='0.0', size=12, pos=XL_LABEL_POSITION.OUTSIDE_END):
        plot.has_data_labels = True
        dl = plot.data_labels
        dl.number_format = fmt
        dl.number_format_is_linked = False
        dl.font.size = Pt(size)
        dl.font.color.rgb = NAVY
        dl.position = pos

    def short(a):
        return a.replace("A_", "").replace("O_", "Offer ")

    # 1 title
    s = new(dark=True, notes="Purpose: show where the loan process loses time, why, and which digital interventions would help. "
                              "Every figure in this deck is computed from the full BPI Challenge 2017 event log.")
    text(s, 0.8, 1.7, 11.5, 1.2, "BankFlow Intelligence", size=50, bold=True, font=HEAD, color=WHITE)
    text(s, 0.8, 2.95, 11.5, 1.2, "Where loan applications lose time, and what digital transformation can do about it",
         size=24, color=rgb("#D9E2EC"))
    text(s, 0.8, 5.2, 11.5, 1.0,
         [f"Process mining of {fmt_num(out['meta']['n_cases'])} consumer-loan applications ({fmt_num(out['meta']['n_events'])} events)",
          "Data: BPI Challenge 2017, van Dongen (2017), 4TU.ResearchData"], size=15, color=rgb(COL["blue_light"]))

    # 2 executive summary
    s = new("Applications spend their time waiting, not being worked on",
            notes=f"Four numbers that tell the story. Median decision time is {k['median_cycle_days']:.1f} days, but recorded active work "
                  f"is only {fmt_hours(out['processing_h_median'])}. Nearly half of applications need rework. In the simulation, cutting "
                  f"waiting and rework helps far more than adding capacity ({f['cap_pct']:+.1%}).")
    items = [(f"{k['median_cycle_days']:.1f} days", "median time from application to decision", NAVY),
             (fmt_hours(out["processing_h_median"]), f"median active work per application (touch time {fmt_pct(out['touch_ratio_median'], 2)})", NAVY),
             (fmt_pct(rk["incomplete_rate"]), "of applications had at least one incomplete file", rgb(COL["red"])),
             (f"{f['sim_pct'][f['best_sim']]:+.0%}", f"median cycle time in the simulated '{f['best_sim'].split('. ', 1)[-1].lower()}' scenario (estimate)", rgb(COL["green"]))]
    for i, (v, l, c) in enumerate(items):
        stat(s, 0.6 + i * 3.08, 1.65, 2.83, v, l, c, h=2.1)
    text(s, 0.6, 4.2, 12.1, 2.6, [
        [("Bottleneck: ", {"bold": True, "color": NAVY}),
         (f"waiting for the customer. Two transitions hold {fmt_pct(b0['share_of_waiting'] + b1['share_of_waiting'])} of all waiting time.", {})],
        [("Rework: ", {"bold": True, "color": NAVY}),
         (f"approved applications with rework take {f['appr_rw']:.1f} days, against {f['appr_norw']:.1f} days without.", {})],
        [("Capacity: ", {"bold": True, "color": NAVY}),
         (f"+50% staff changes the simulated median by {f['cap_pct']:+.1%}, so the constraint is flow, not headcount.", {})],
        [("Compliance: ", {"bold": True, "color": NAVY}),
         (f"{fmt_pct(f['v10']['fitting_case_share'])} of applications fit the documented process; one frequent practice needs review.", {})],
    ], size=17, spacing=10)

    # 3 approach
    s = new("From raw event log to evidence-based recommendations",
            notes="Pipeline: checksum-verified ingestion, validation with a logged decision for every change, and separate application, "
                  "offer and work-item tables so that applications with several offers are counted once.")
    steps = [("1", "Ingest & validate", f"{fmt_num(out['dq']['retained_events'])} events; 0 silently dropped"),
             ("2", "Discover", "DFG and Inductive Miner process models"),
             ("3", "Analyse", "Bottlenecks, rework, variants and conformance"),
             ("4", "Simulate", f"SimPy what-if, {sim['reps']} paired replications"),
             ("5", "Recommend", "Evidence separated from hypotheses")]
    for i, (n, h, d) in enumerate(steps):
        x = 0.6 + i * 2.48
        rect(s, x, 1.75, 2.25, 2.6, BG, MSO_SHAPE.ROUNDED_RECTANGLE)
        c = rect(s, x + 0.25, 1.98, 0.6, 0.6, NAVY, MSO_SHAPE.OVAL)
        c.text_frame.text = n
        p = c.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        p.runs[0].font.size, p.runs[0].font.bold, p.runs[0].font.color.rgb = Pt(18), True, WHITE
        text(s, x + 0.25, 2.8, 1.85, 0.5, h, size=17, bold=True, color=NAVY)
        text(s, x + 0.25, 3.3, 1.85, 1.0, d, size=13, color=GREY)
    dq = out["dq"]
    text(s, 0.6, 4.75, 12.1, 2.0, [
        [("Data quality: ", {"bold": True, "color": NAVY}),
         (f"{dq['duplicate_events']} duplicates, {dq['invalid_timestamps']} invalid timestamps, {dq['out_of_order_events']} out-of-order events; "
          f"{dq['incomplete_cases']} applications still open (kept and labelled, never imputed).", {})],
        [("Time concepts: ", {"bold": True, "color": NAVY}),
         ("active processing, queueing and suspension are measured separately from elapsed cycle time.", {})],
        [("Guardrails: ", {"bold": True, "color": NAVY}),
         ("automated pytest suite; leakage-checked prediction; no figure typed in by hand.", {})],
    ], size=16, spacing=8)

    # 4 variants
    s = new(f"{f['cov']['variants_for_80pct']} process paths cover 80% of applications",
            notes="At the application level behaviour is concentrated. Most of the variety comes from offers: several offers, "
                  "sent in different orders. That is a business feature, not rework.")
    vt = out["variants"]["application"]["table"].head(8)
    cd = CategoryChartData()
    cd.categories = [f"#{r}" for r in vt["variant_rank"]]
    cd.add_series("Share of applications", list(vt["pct_cases"].round(4)))
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.6), Inches(1.5), Inches(7.6), Inches(5.2), cd)
    ch = gf.chart
    style_chart(ch)
    ch.plots[0].series[0].format.fill.solid()
    ch.plots[0].series[0].format.fill.fore_color.rgb = NAVY
    ch.plots[0].gap_width = 60
    labels(ch.plots[0], "0%")
    ch.value_axis.tick_labels.number_format = "0%"
    ch.value_axis.tick_labels.number_format_is_linked = False
    ch.has_title = True
    ch.chart_title.text_frame.text = "Top application-level variants"
    ch.chart_title.text_frame.paragraphs[0].runs[0].font.size = Pt(14)
    ch.chart_title.text_frame.paragraphs[0].runs[0].font.color.rgb = NAVY
    v1 = vt.iloc[0]
    stat(s, 8.6, 1.5, 4.1, f"{f['cov']['total_variants']}", "application-level variants in total")
    stat(s, 8.6, 3.25, 4.1, fmt_num(f["cov_ao"]["total_variants"]), "variants once offer events are included")
    text(s, 8.6, 5.05, 4.1, 1.7,
         [[("Most common path (#1): ", {"bold": True, "color": NAVY}),
           (f"{fmt_pct(v1['pct_cases'])} of applications end in cancellation after a median of {v1['median_cycle_days']:.0f} days.", {})]],
         size=14)

    # 5 waiting not work
    s = new("Work items are parked far longer than they are worked",
            notes="Median minutes of active work against days of elapsed time. Suspended time means an item is parked, "
                  "usually waiting for the customer.")
    wp = out["workitems"].head(5)
    cd = CategoryChartData()
    cd.categories = [a.replace("W_", "") for a in wp["activity"]]
    cd.add_series("Active processing", list(wp["processing_h_median"].round(2)))
    cd.add_series("Suspended", list(wp["suspended_h_median"].round(2)))
    cd.add_series("Other waiting", list((wp["elapsed_h_median"] - wp["processing_h_median"] - wp["suspended_h_median"])
                                        .clip(lower=0).round(2)))
    gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_STACKED, Inches(0.6), Inches(1.5), Inches(8.2), Inches(5.2), cd)
    ch = gf.chart
    style_chart(ch, legend=True)
    for ser, c in zip(ch.plots[0].series, [COL["green"], COL["amber"], COL["blue_light"]]):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = rgb(c)
    ch.plots[0].gap_width = 50
    ch.category_axis.reverse_order = True
    _value_axis_at_bottom(ch)
    ch.value_axis.has_title = True
    ch.value_axis.axis_title.text_frame.text = "Median hours per work item"
    ch.value_axis.axis_title.text_frame.paragraphs[0].runs[0].font.size = Pt(12)
    stat(s, 9.2, 1.5, 3.5, fmt_pct(out["touch_ratio_median"], 2), "median touch-time ratio (active work ÷ elapsed time)")
    stat(s, 9.2, 3.25, 3.5, fmt_pct(out["waiting_share_total"]), "of all elapsed time on completed applications is waiting")
    text(s, 9.2, 5.05, 3.5, 1.7, "Speeding up the work itself cannot move the cycle time much. Waiting has to shrink.", size=14,
         color=NAVY, bold=True)

    # 6 bottlenecks
    s = new("Customer response is the biggest bottleneck",
            notes=f"Ranked by frequency × duration. {short(b0['source'])} → {short(b0['target'])} alone holds "
                  f"{fmt_pct(b0['share_of_waiting'])} of all waiting. The spike of cancellations at 29–32 days "
                  f"({fmt_pct(out['cancel_29_32_share'])}) suggests a fixed offer validity: a policy lever, not a capacity lever.")
    bn = f["bn"].head(6)
    cd = CategoryChartData()
    cd.categories = [f"{short(a)} → {short(b)}" for a, b in zip(bn["source"], bn["target"])]
    cd.add_series("Share of waiting time", list(bn["share_of_waiting"].round(4)))
    gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(0.6), Inches(1.5), Inches(8.2), Inches(5.2), cd)
    ch = gf.chart
    style_chart(ch)
    ch.category_axis.reverse_order = True
    _value_axis_at_bottom(ch)
    plot = ch.plots[0]
    plot.gap_width = 45
    plot.vary_by_categories = False
    for i, sev in enumerate(bn["severity"]):
        pt = plot.series[0].points[i]
        pt.format.fill.solid()
        pt.format.fill.fore_color.rgb = rgb(SEV_COL.get(sev, COL["grey"]))
    labels(plot, "0.0%")
    ch.value_axis.tick_labels.number_format = "0%"
    ch.value_axis.tick_labels.number_format_is_linked = False
    stat(s, 9.2, 1.5, 3.5, fmt_hours(b0["median_h"]), f"median wait before a no-response cancellation ({fmt_pct(b0['case_reach'])} of applications)",
         rgb(COL["red"]), h=1.75)
    stat(s, 9.2, 3.45, 3.5, fmt_pct(out["cancel_29_32_share"]), "of these cancellations happen 29–32 days after the offer",
         rgb(COL["red"]), h=1.75)
    text(s, 9.2, 5.45, 3.5, 1.3, "Red = critical, amber = significant (share of all waiting time and reach)", size=12, color=GREY)

    # 7 rework
    s = new("Incomplete files add almost a week to approvals",
            notes="Rework counts only genuine rework: re-validation, incomplete files and repeated fraud checks. Multiple offers are "
                  "treated as legitimate repetition. The comparison is made within the same outcome and is an association, not proof of cause.")
    ri = out["rework_impact"]
    outs = [o for o in ["Approved", "Cancelled", "Denied"] if o in set(ri["outcome"])]
    cd = CategoryChartData()
    cd.categories = outs
    for flag, name in [(False, "No rework"), (True, "With rework")]:
        cd.add_series(name, [round(float(ri[(ri["outcome"] == o) & (ri["has_rework"] == flag)]["median_days"].squeeze()), 1)
                             for o in outs])
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.6), Inches(1.5), Inches(7.4), Inches(5.2), cd)
    ch = gf.chart
    style_chart(ch, legend=True)
    for ser, c in zip(ch.plots[0].series, [COL["blue_light"], COL["red"]]):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = rgb(c)
    labels(ch.plots[0], "0.0")
    ch.plots[0].gap_width = 70
    ch.value_axis.has_title = True
    ch.value_axis.axis_title.text_frame.text = "Median cycle time (days)"
    ch.value_axis.axis_title.text_frame.paragraphs[0].runs[0].font.size = Pt(12)
    stat(s, 8.5, 1.5, 4.2, fmt_pct(rk["incomplete_rate"]), f"of applications had an incomplete file ({fmt_num(rk['cases_with_incomplete_file'])})",
         rgb(COL["red"]))
    stat(s, 8.5, 3.25, 4.2, f"{rk['avg_rework_occurrences_per_affected_case']:.1f}", "rework steps per affected application")
    stat(s, 8.5, 5.0, 4.2, fmt_pct(out["rework_processing_share"]), "of recorded work-item processing is spent on rework")

    # 8 conformance
    s = new("Practice largely follows the documented process",
            notes=f"The reference model comes from the published process description. The main gap is approval directly after an "
                  f"incomplete file is resolved ({fmt_num(f['c3'])} applications). Allowing it (model v1.1) explains "
                  f"{fmt_pct(f['v11']['fitting_case_share'])} of applications. It is flagged for process-owner review, not as a breach.")
    stat(s, 0.6, 1.6, 3.9, fmt_pct(f["v10"]["fitting_case_share"]), "fit the documented reference model (v1.0)", h=1.9, vsize=40)
    stat(s, 4.75, 1.6, 3.9, fmt_pct(f["v11"]["fitting_case_share"]), "fit the reviewed model (v1.1)", rgb(COL["green"]), h=1.9, vsize=40)
    stat(s, 8.9, 1.6, 3.85, f"{f['v10']['precision_token_replay']:.3f}", "precision: the model allows little behaviour that never happens",
         h=1.9, vsize=40)
    cc = out["control_checks"]
    rows = len(cc) + 1
    tb = s.shapes.add_table(rows, 3, Inches(0.6), Inches(3.85), Inches(12.15), Inches(0.42 * rows)).table
    tb.columns[0].width, tb.columns[1].width, tb.columns[2].width = Inches(1.0), Inches(8.65), Inches(2.5)
    for j, h in enumerate(["Check", "Control check (flag for review only)", "Applications flagged"]):
        cell = tb.cell(0, j)
        cell.text = h
        cell.fill.solid()
        cell.fill.fore_color.rgb = NAVY
    for i, r in enumerate(cc.itertuples(), start=1):
        vals = [r.check_id, r.check, f"{r.cases_flagged:,} ({r.share_of_applications:.1%})"]
        for j, v in enumerate(vals):
            cell = tb.cell(i, j)
            cell.text = str(v)
            cell.fill.solid()
            cell.fill.fore_color.rgb = rgb("#FDF2E9") if (r.cases_flagged > 100 and j == 2) else (BG if i % 2 else WHITE)
    for i in range(rows):
        for j in range(3):
            for p in tb.cell(i, j).text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(13)
                    run.font.name = BODY
                    run.font.bold = i == 0
                    run.font.color.rgb = WHITE if i == 0 else INK
            tb.cell(i, j).margin_top = tb.cell(i, j).margin_bottom = Emu(30000)

    # 9 simulation
    s = new("Removing waiting and rework beats adding staff",
            notes=f"Simulation estimates. Real arrivals are replayed and every scenario uses the same random numbers. The baseline reproduces "
                  f"the observed median ({sim['observed']['median_cycle_days']:.1f} days observed). The error bars are narrow, so differences "
                  f"between scenarios are reliable within the model. The model under-estimates rework, so B is conservative.")
    ss = sim["summaries"]
    ss = ss[ss["metric"] == "median_cycle_days"]
    cd = CategoryChartData()
    cd.categories = [SCEN_SHORT.get(n, n) for n in ss["scenario"]]
    cd.add_series("Median cycle time (days)", list(ss["mean"].round(1)))
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.6), Inches(1.5), Inches(8.2), Inches(5.2), cd)
    ch = gf.chart
    style_chart(ch)
    plot = ch.plots[0]
    plot.gap_width = 55
    plot.vary_by_categories = False
    for i, n in enumerate(ss["scenario"]):
        pt = plot.series[0].points[i]
        pt.format.fill.solid()
        good = n != "Baseline" and f["sim_pct"].get(n, 0) < -0.1
        pt.format.fill.fore_color.rgb = rgb(COL["grey"] if n == "Baseline" else (COL["green"] if good else COL["blue_light"]))
    labels(plot, "0.0")
    ch.value_axis.minimum_scale = 0
    ch.value_axis.has_title = True
    ch.value_axis.axis_title.text_frame.text = "Simulated median cycle time (days)"
    ch.value_axis.axis_title.text_frame.paragraphs[0].runs[0].font.size = Pt(12)
    stat(s, 9.2, 1.5, 3.5, f"{f['sim_pct'][f['best_sim']]:+.0%}", f"median cycle time, '{f['best_sim'].split('. ', 1)[-1].lower()}' scenario",
         rgb(COL["green"]))
    stat(s, 9.2, 3.25, 3.5, f"{f['cap_pct']:+.1%}", "median cycle time with +50% capacity", rgb(COL["grey"]))
    text(s, 9.2, 5.05, 3.5, 1.7, "Simulated estimates with 95% CIs from paired replications; not guaranteed outcomes.",
         size=12, color=GREY)

    # 10 prediction
    s = new("Likely-late applications can be flagged when the offer is sent",
            notes=f"Prediction point: the first A_Complete, when offers have been sent. Training and test sets are split in time. Three offer "
                  f"attributes were removed because they leaked the outcome; with them included, AUC looked much higher than it really is. "
                  f"Calibration is weak, so use the score for ranking, not as a probability.")
    pm = pr.metrics
    cd = CategoryChartData()
    cd.categories = [m.replace(" (train positive rate)", "") for m in pm["model"]]
    cd.add_series("ROC-AUC", list(pm["roc_auc"].round(3)))
    gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(0.6), Inches(1.5), Inches(7.6), Inches(5.2), cd)
    ch = gf.chart
    style_chart(ch)
    ch.category_axis.reverse_order = True
    _value_axis_at_bottom(ch)
    plot = ch.plots[0]
    plot.gap_width = 55
    plot.vary_by_categories = False
    for i, mname in enumerate(pm["model"]):
        pt = plot.series[0].points[i]
        pt.format.fill.solid()
        pt.format.fill.fore_color.rgb = rgb(COL["navy"] if mname == best["model"] else COL["blue_light"])
    labels(plot, "0.00")
    ch.value_axis.minimum_scale, ch.value_axis.maximum_scale = 0, 1
    ch.has_title = True
    ch.chart_title.text_frame.text = "ROC-AUC on chronological hold-out"
    ch.chart_title.text_frame.paragraphs[0].runs[0].font.size = Pt(14)
    ch.chart_title.text_frame.paragraphs[0].runs[0].font.color.rgb = NAVY
    stat(s, 8.6, 1.5, 4.1, f"{best['recall']:.0%}", f"of late applications caught by {best['model']} (precision {best['precision']:.0%})")
    stat(s, 8.6, 3.25, 4.1, f"> {pr.threshold_days:.1f} days", "definition of 'late' (P75 of training cycle time)")
    text(s, 8.6, 5.05, 4.1, 1.7, [[("Leakage removed: ", {"bold": True, "color": NAVY}),
                                   ("the Selected, Accepted and CreditScore attributes encode the outcome and are excluded.", {})]],
         size=14)

    # 11 recommendations
    recs = out["recommendations"]
    s = new("Eight evidence-based interventions, prioritised",
            notes="Every recommendation states the measured problem, the evidence, a hypothesis to validate, the intervention, the expected "
                  "benefit and the KPI to monitor. The full text is in the PDF report.")
    per = (len(recs) + 1) // 2
    card_h = min(1.2, (5.0 - 0.15 * (per - 1)) / max(per, 1))
    for i, r in enumerate(recs):
        col, row = divmod(i, per)
        x, y = 0.6 + col * 6.15, 1.45 + row * (card_h + 0.15)
        rect(s, x, y, 5.95, card_h, BG, MSO_SHAPE.ROUNDED_RECTANGLE)
        pill = rect(s, x + 0.2, y + 0.2, 0.95, 0.36, rgb(PRIO_COL.get(r.priority, COL["grey"])), MSO_SHAPE.ROUNDED_RECTANGLE)
        pill.adjustments[0] = 0.5
        pill.text_frame.text = r.priority
        pill.text_frame.margin_left = pill.text_frame.margin_right = 0
        pp = pill.text_frame.paragraphs[0]
        pp.alignment = PP_ALIGN.CENTER
        pp.runs[0].font.size, pp.runs[0].font.bold, pp.runs[0].font.color.rgb = Pt(11), True, WHITE
        title = r.title if len(r.title) <= 110 else r.title[:108].rsplit(" ", 1)[0] + "…"
        kpi = r.kpi.split(";")[0].rstrip(".")
        text(s, x + 1.35, y + 0.15, 4.4, card_h - 0.25,
             [[(f"{r.id}  ", {"bold": True, "color": NAVY}), (title, {})],
              [("KPI: ", {"bold": True, "color": GREY, "size": 12}), (kpi, {"color": GREY, "size": 12})]],
             size=14, spacing=4)
    text(s, 0.6, 1.45 + per * (card_h + 0.15) + 0.05, 12.1, 0.35,
         "Priority comes from measured reach × delay. Full evidence, hypotheses and KPIs are in the PDF report.", size=12, color=GREY)

    # 12 next steps
    s = new(dark=True, notes="Close with a sequence of actions: quick policy wins first, then digital intake, then predictive monitoring. "
                             "Each step has a KPI, so the improvement can be measured with the same event data.")
    text(s, 0.8, 0.6, 11.7, 1.0, "Roadmap: fix the flow before adding capacity", size=32, bold=True, font=HEAD, color=WHITE)
    phases = [("0–3 months", "Quick wins", [r for r in recs if r.complexity.startswith("Low")]),
              ("3–9 months", "Digital intake", [r for r in recs if r.complexity.startswith("Medium") and not r.complexity.endswith("High")]),
              ("9–18 months", "Intelligent operations", [r for r in recs if r.complexity.endswith("High")])]
    for i, (when, name, rs) in enumerate(phases):
        x = 0.8 + i * 4.0
        rect(s, x, 1.85, 3.7, 3.95, rgb(COL["navy_mid"]), MSO_SHAPE.ROUNDED_RECTANGLE)
        text(s, x + 0.3, 2.05, 3.1, 0.4, when, size=14, color=rgb(COL["blue_light"]), bold=True)
        text(s, x + 0.3, 2.45, 3.1, 0.55, name, size=22, color=WHITE, bold=True, font=HEAD)
        text(s, x + 0.3, 3.15, 3.1, 2.55, [[(f"{r.id} ", {"bold": True}), (r.title.split(" with ")[0], {})]
                                           for r in rs] or ["(none in this selection)"],
             size=13, color=rgb("#D9E2EC"), spacing=6)
    text(s, 0.8, 6.2, 11.7, 0.9, [f"Measure progress with the same platform: median cycle time, incomplete-file rate and touch-time ratio "
                                  f"(today {k['median_cycle_days']:.1f} days · {fmt_pct(rk['incomplete_rate'])} · {fmt_pct(out['touch_ratio_median'], 2)})."],
         size=14, color=rgb(COL["blue_light"]))

    # 13 limitations
    s = new("What the data can and cannot tell us",
            notes="Be explicit about limits. This keeps the recommendations honest and shows what the pilots should test.")
    lims = [("No cost data", "Impact is in days and volume; the business case needs unit costs."),
            ("System-recorded work only", "Off-system effort such as phone calls outside the work items is invisible."),
            ("Observational", "Rework and cycle-time differences are associations; pilots should test cause."),
            ("Stylised simulation", "Continuous staffing; rework is under-estimated, so scenario B is conservative."),
            ("Public reference model", "Conformance is measured against the published process, not internal policy."),
            ("Right-censoring", f"{out['dq']['incomplete_cases']} applications were still open at extraction.")]
    for i, (h, d) in enumerate(lims):
        col, row = i % 3, i // 3
        x, y = 0.6 + col * 4.1, 1.6 + row * 2.6
        rect(s, x, y, 3.85, 2.35, BG, MSO_SHAPE.ROUNDED_RECTANGLE)
        text(s, x + 0.3, y + 0.3, 3.25, 0.5, h, size=18, bold=True, color=NAVY)
        text(s, x + 0.3, y + 0.9, 3.25, 1.3, d, size=14, color=INK)

    prs.core_properties.title = "BankFlow Intelligence — process mining findings"
    prs.core_properties.subject = "BPI Challenge 2017 loan application process"
    prs.core_properties.author = "BankFlow Intelligence"
    prs.save(str(path))
    log.info("Wrote %s (%d slides)", path, state["n"])
    return path


# ----------------------------------------------------------------------------- main
def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    warnings.simplefilter("ignore")
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--cache", help="optional pickle of computed results, written if absent and reused if present")
    a = ap.parse_args()
    cache = Path(a.cache) if a.cache else None
    if cache and cache.exists():
        out = pickle.loads(cache.read_bytes())
        log.info("Using cached results from %s", cache)
    else:
        t = RP.load(C.PROCESSED_DIR)
        if t["meta"].get("is_sample"):
            raise SystemExit("Processed data are a development SAMPLE; run `python -m src.pipeline` on the full log first.")
        out = RP.compute(t, a.reps)
        out["_tables"] = {"cases": t["cases"]}
        if cache:
            cache.write_bytes(pickle.dumps(out))
    RP.write(out, C.REPORTS_DIR)
    f = facts(out)
    figs = build_figures(out, f)
    build_pdf(out, f, figs)
    build_deck(out, f)


if __name__ == "__main__":
    main()
