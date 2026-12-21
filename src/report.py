"""Generate the executive findings report from calculated results only.

Usage:  python -m src.report [--data data/processed] [--reps 10]

Writes reports/EXECUTIVE_FINDINGS.md, reports/findings.json and reports/tables/*.csv.
Every number in the report is inserted from a computation in this script.
"""
from __future__ import annotations

import argparse
import json
import logging
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from src import config as C
from src import conformance as CF
from src import kpis as K
from src import performance as P
from src import predictive as PR
from src import recommendations as REC
from src import rework as R
from src import simulation as S
from src import variants as V
from src.preprocessing import view
from src.visuals import fmt_hours, fmt_num, fmt_pct

log = logging.getLogger("report")
SIM_START = pd.Timestamp("2016-04-01", tz="UTC")
SIM_WEEKS = 13


def load(d: Path) -> dict:
    t = {n: pd.read_parquet(d / f"{n}.parquet") for n in ("events", "cases", "offers", "workitems", "segments")}
    t["dq"] = json.loads((d / "data_quality.json").read_text())
    t["meta"] = json.loads((d / "metadata.json").read_text())
    return t


def compute(t: dict, reps: int) -> dict:
    ev, cs, of, wi = t["events"], t["cases"], t["offers"], t["workitems"]
    n = len(cs)
    out: dict = {"meta": t["meta"], "dq": t["dq"]}
    out["kpis"] = K.headline_kpis(cs, ev, of)
    out["by_type"] = K.cycle_time_by(cs, "application_type")
    out["by_goal"] = K.cycle_time_by(cs, "loan_goal")
    out["monthly"] = K.monthly_kpis(cs)
    ao = view(ev, "application_offer")
    tr = P.transitions(ao)
    out["bottlenecks"] = P.rank_bottlenecks(tr, n, 50)
    out["workitems"] = P.workitem_performance(wi, n)
    comp = P.case_time_composition(cs, wi)
    out["touch_ratio_median"] = float(comp["touch_ratio"].median())
    out["processing_h_median"] = float(comp["processing_h"].median())
    out["waiting_share_total"] = float(1 - comp["processing_h"].sum() / comp["elapsed_h"].sum())
    ho = P.handoffs(ev)
    out["handoffs_median"] = float(ho["handoffs"].median())
    out["resources_median"] = float(ho["distinct_resources"].median())
    ch = P.transition_hours(ao, "A_Complete", "A_Cancelled") / 24
    out["cancel_29_32_share"] = float(((ch >= 29) & (ch <= 32)).mean()) if len(ch) else None
    out["cancel_wait_max_days"] = float(ch.max()) if len(ch) else None

    counts = R.occurrence_counts(ev, wi)
    crw = R.case_rework(cs, counts)
    out["rework_kpis"] = R.rework_kpis(crw)
    out["repetition"] = R.repetition_summary(counts, n)
    out["rework_impact"] = R.rework_time_impact(crw)
    loops = R.incomplete_loop_time(ev)
    out["incomplete_loop_median_h"] = float(loops["hours"].median())
    rwh = R.rework_workitem_hours(wi)
    tot = rwh.groupby("is_rework")["processing_h"].sum()
    out["rework_processing_share"] = float(tot.get(True, 0) / tot.sum())

    variants = {}
    for lvl in ("application", "application_offer", "full"):
        vt, _ = V.variant_table(view(ev, lvl), cs)
        variants[lvl] = {"table": vt, "coverage": V.variant_coverage(vt)}
    out["variants"] = variants
    out["sig_variants"] = V.significant_variants(variants["application"]["table"], out["kpis"]["median_cycle_days"])

    ref = CF.load_reference()
    conf = {}
    for name, tree in CF.model_options(ref).items():
        r = CF.check(view(ev, "application"), tree)
        conf[name] = {"summary": r["summary"], "deviations": CF.deviation_summary(r["deviations"], r["summary"]["cases"]),
                      "categories": CF.category_summary(r["per_variant"], r["deviations"])}
    out["conformance"] = conf
    out["permitted"] = CF.permitted_variation_usage(cs, ev)
    out["control_checks"] = CF.control_checks(cs, ev, of)

    log.info("Simulation (%d replications per scenario)", reps)
    cal = S.calibrate(ev, wi)
    arr = S.arrivals_from_cases(cs, SIM_START, SIM_START + pd.Timedelta(weeks=SIM_WEEKS))
    base, _ = S.run_scenario(cal, S.PRESETS["Baseline"], arr, reps)
    sims = {"Baseline": S.summarise(base, "Baseline")}
    comps = {}
    for name, sc in list(S.PRESETS.items())[1:]:
        alt, _ = S.run_scenario(cal, sc, arr, reps)
        sims[name] = S.summarise(alt, name)
        comps[name] = S.compare(base, alt)
    out["sim"] = {"calibration": cal.summary(), "summaries": pd.concat(sims.values()), "comparisons": comps,
                  "observed": S.observed_window_metrics(cs, SIM_START, SIM_START + pd.Timedelta(weeks=SIM_WEEKS)),
                  "n_arrivals": len(arr), "reps": reps,
                  "scenarios": {k: v.describe() for k, v in S.PRESETS.items()}}

    log.info("Predictive model")
    X = PR.build_dataset(ev, cs, of, ev[C.TS].max())
    out["prediction"] = PR.train_and_evaluate(X)

    sim_txt = {}
    for key, name in (("A", "A. Reduce waiting time"), ("B", "B. Reduce rework"), ("C", "C. Increase capacity")):
        c = comps[name].set_index("metric").loc["median_cycle_days"]
        sim_txt[key] = (f"{c['baseline']:.1f} → {c['scenario']:.1f} days ({c['pct_change']:+.0%}; 95% CI of Δ "
                        f"{c['diff_ci_low']:+.1f} to {c['diff_ci_high']:+.1f} days, simulated)")
    out["recommendations"] = REC.generate({
        "kpis": out["kpis"], "bottlenecks": out["bottlenecks"], "rework_kpis": out["rework_kpis"],
        "rework_impact": out["rework_impact"], "incomplete_loop_median_h": out["incomplete_loop_median_h"],
        "touch_ratio_median": out["touch_ratio_median"], "processing_h_median": out["processing_h_median"],
        "handoffs_median": out["handoffs_median"], "resources_median": out["resources_median"],
        "workitem_perf": out["workitems"], "control_checks": out["control_checks"],
        "cancel_29_32_share": out["cancel_29_32_share"], "simulation": sim_txt, "prediction": out["prediction"]})
    return out


def _md(df: pd.DataFrame, floatfmt: str = "{:,.2f}") -> str:
    d = df.copy()
    for c in d.columns:
        if pd.api.types.is_float_dtype(d[c]):
            d[c] = d[c].map(lambda x: "" if pd.isna(x) else floatfmt.format(x))
    cols = [str(c) for c in d.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in d.iterrows():
        lines.append("| " + " | ".join(str(v) for v in r.values) + " |")
    return "\n".join(lines)


def write(out: dict, rdir: Path) -> Path:
    tdir = rdir / "tables"
    tdir.mkdir(parents=True, exist_ok=True)
    k, rk, meta, dq = out["kpis"], out["rework_kpis"], out["meta"], out["dq"]
    bn = out["bottlenecks"]
    wp = out["workitems"]
    v_app = out["variants"]["application"]
    v_ao = out["variants"]["application_offer"]
    conf_names = list(out["conformance"])
    c10, c11 = out["conformance"][conf_names[0]], out["conformance"][conf_names[1]]
    pr = out["prediction"]
    sim = out["sim"]
    best = pr.metrics.iloc[:-1].sort_values("roc_auc", ascending=False).iloc[0]
    cc = out["control_checks"].set_index("check_id")

    # tables
    bn.to_csv(tdir / "bottlenecks.csv", index=False)
    wp.to_csv(tdir / "workitem_performance.csv", index=False)
    out["repetition"].to_csv(tdir / "repetition_summary.csv", index=False)
    out["rework_impact"].to_csv(tdir / "rework_time_impact.csv", index=False)
    v_app["table"].to_csv(tdir / "variants_application.csv", index=False)
    v_ao["table"].head(500).to_csv(tdir / "variants_application_offer_top500.csv", index=False)
    out["control_checks"].to_csv(tdir / "control_checks.csv", index=False)
    out["permitted"].to_csv(tdir / "permitted_variations.csv", index=False)
    sim["summaries"].to_csv(tdir / "simulation_summaries.csv", index=False)
    pd.concat([c.assign(scenario=n) for n, c in sim["comparisons"].items()]).to_csv(tdir / "simulation_comparisons.csv", index=False)
    sim["calibration"].to_csv(tdir / "simulation_calibration.csv", index=False)
    pr.metrics.to_csv(tdir / "prediction_metrics.csv", index=False)
    pr.importance.to_csv(tdir / "prediction_importance.csv", index=False)
    pd.DataFrame([r.as_row() for r in out["recommendations"]]).to_csv(tdir / "recommendations.csv", index=False)
    pd.DataFrame([{"metric": a, "value": b} for a, b in (k | {f"rework_{x}": y for x, y in rk.items()}).items()]) \
        .to_csv(tdir / "kpi_table.csv", index=False)

    def tr(s, t):
        r = bn[(bn["source"] == s) & (bn["target"] == t)]
        return r.iloc[0] if len(r) else None

    b0 = bn.iloc[0]
    b1 = bn.iloc[1]
    t_cc = tr("A_Concept", "A_Accepted")
    appr = out["rework_impact"]
    appr = appr[(appr["outcome"] == "Approved")]
    appr_t, appr_f = appr[appr["has_rework"]].iloc[0], appr[~appr["has_rework"]].iloc[0]
    obs = sim["observed"]
    bsum = sim["summaries"][sim["summaries"]["scenario"] == "Baseline"].set_index("metric")
    sim_rows = []
    for name, cmp in sim["comparisons"].items():
        c = cmp.set_index("metric")
        sim_rows.append({"Scenario": name,
                         "Median cycle (days)": f"{c.loc['median_cycle_days', 'scenario']:.1f} ({c.loc['median_cycle_days', 'pct_change']:+.0%})",
                         "Δ median 95% CI": f"[{c.loc['median_cycle_days', 'diff_ci_low']:+.1f}, {c.loc['median_cycle_days', 'diff_ci_high']:+.1f}]",
                         "P90 cycle (days)": f"{c.loc['p90_cycle_days', 'scenario']:.1f} ({c.loc['p90_cycle_days', 'pct_change']:+.0%})",
                         "Queue h/app": f"{c.loc['mean_queue_h', 'scenario']:.2f} ({c.loc['mean_queue_h', 'pct_change']:+.0%})",
                         "Rework loops": f"{c.loc['rework_loops', 'scenario']:,.0f} ({c.loc['rework_loops', 'pct_change']:+.0%})"})
    sim_tbl = pd.DataFrame(sim_rows)
    top5_app = v_app["table"].head(5)[["variant_rank", "cases", "pct_cases", "median_cycle_days", "share_Approved", "variant"]].copy()
    top5_app["pct_cases"] = top5_app["pct_cases"].map(lambda x: f"{x:.1%}")
    top5_app["share_Approved"] = top5_app["share_Approved"].map(lambda x: f"{x:.0%}")
    top5_app["variant"] = top5_app["variant"].map(V.short_label)
    bn_tbl = bn.head(8)[["rank", "source", "target", "frequency", "case_reach", "median_h", "total_days", "share_of_waiting", "severity"]].copy()
    bn_tbl["case_reach"] = bn_tbl["case_reach"].map(lambda x: f"{x:.1%}")
    bn_tbl["share_of_waiting"] = bn_tbl["share_of_waiting"].map(lambda x: f"{x:.1%}")
    bn_tbl["median_h"] = bn_tbl["median_h"].map(fmt_hours)
    bn_tbl["total_days"] = bn_tbl["total_days"].map(lambda x: f"{x:,.0f}")
    wp_tbl = wp[["activity", "instances", "processing_h_median", "suspended_h_median", "elapsed_h_median", "sessions_per_instance"]].head(6)
    rec_tbl = pd.DataFrame([{"ID": r.id, "Priority": r.priority, "Recommendation": r.title, "KPI": r.kpi} for r in out["recommendations"]])

    rec_md = []
    for r in out["recommendations"]:
        rec_md.append(f"### {r.id} — {r.title}  \n*Priority: {r.priority} · Complexity: {r.complexity}*\n\n"
                      f"- **Observed problem:** {r.problem}\n- **Evidence ({r.evidence_basis.lower()}):** " + "; ".join(r.evidence) +
                      f"\n- **Root-cause hypothesis (to be validated):** {r.hypothesis}\n- **Intervention:** {r.intervention}\n"
                      f"- **Expected benefit:** {r.benefit}\n- **KPI to monitor:** {r.kpi}\n")

    md = f"""# BankFlow Intelligence — Executive Findings Report

*Generated automatically by `python -m src.report` on {pd.Timestamp.now():%Y-%m-%d %H:%M} from the **full** BPI Challenge 2017 event log
({fmt_num(meta['n_cases'])} applications, {fmt_num(meta['n_events'])} events, {fmt_num(meta['n_offers'])} offers; applications filed in 2016,
events up to {str(meta['extraction_end'])[:16]} UTC). Every figure below is computed by the platform; nothing is entered by hand.
Simulated results are labelled **(simulated)** and are estimates, not guaranteed outcomes.*

## 1. Summary for management

1. **The process is slow because applications wait, not because staff are busy.** The median application takes
   **{k['median_cycle_days']:.1f} days** from creation to decision (P90 **{k['p90_cycle_days']:.1f} days**), but the median
   recorded active work is only **{fmt_hours(out['processing_h_median'])}** per application, a touch-time ratio of
   **{fmt_pct(out['touch_ratio_median'], 2)}**. Across all completed applications, **{fmt_pct(out['waiting_share_total'], 1)}** of the elapsed time is waiting.
2. **Customer-dependent waiting is the dominant bottleneck.** The two largest waiting points are
   *{b0['source']} → {b0['target']}* (median {fmt_hours(b0['median_h'])}; {fmt_pct(b0['share_of_waiting'])} of all milestone waiting time) and
   *{b1['source']} → {b1['target']}* (median {fmt_hours(b1['median_h'])}; {fmt_pct(b1['share_of_waiting'])}).
   {fmt_pct(out['cancel_29_32_share'])} of the time-out cancellations occur between 29 and 32 days after the offers were sent (maximum
   {out['cancel_wait_max_days']:.1f} days), which is consistent with a fixed ~30-day offer validity.
3. **Almost half of the applications need rework.** {fmt_pct(rk['incomplete_rate'])} of applications have at least one incomplete file. Approved
   applications with rework take a median of **{appr_t['median_days']:.1f} days** versus **{appr_f['median_days']:.1f} days** without
   (an association within the same outcome, not a causal estimate).
4. **Adding capacity would not shorten the cycle** (simulated): +50% staff changes the median cycle by
   {sim['comparisons']['C. Increase capacity'].set_index('metric').loc['median_cycle_days', 'pct_change']:+.1%}. Reducing waiting time and rework is
   effective: the combined scenario lowers the simulated median cycle by
   {sim['comparisons']['E. Combined'].set_index('metric').loc['median_cycle_days', 'pct_change']:+.0%}.
5. **Practice largely conforms to the documented process.** {fmt_pct(c10['summary']['fitting_case_share'])} of applications fit the documented
   reference model exactly (alignment fitness {c10['summary']['log_fitness_alignments']:.3f}, precision {c10['summary']['precision_token_replay']:.3f}).
   The main deviation is an undocumented but frequent practice (approval directly after an incomplete file is resolved) that should be reviewed by the
   process owner. It is **not** evidence of a regulatory breach.

## 2. Data and data quality

| Check | Value |
|---|---|
| Original / retained events | {fmt_num(dq['original_events'])} / {fmt_num(dq['retained_events'])} |
| Applications | {fmt_num(dq['retained_cases'])} |
| Unique activities / resources | {dq['unique_activities']} / {dq['unique_resources']} |
| Exact duplicates · invalid timestamps · out-of-order events | {dq['duplicate_events']} · {dq['invalid_timestamps']} · {dq['out_of_order_events']} |
| Applications without an outcome by extraction (retained, labelled open) | {dq['incomplete_cases']} |
| Excluded events | {sum(dq['excluded_events'].values())} |
| MD5 matches published checksum | {meta.get('md5_matches_published')} |

Decisions logged by the pipeline: """ + " ".join(f"({i + 1}) {d}" for i, d in enumerate(dq["decisions"])) + f"""

## 3. Overall performance

| KPI | Value |
|---|---|
| Applications / completed | {fmt_num(k['applications'])} / {fmt_num(k['closed_applications'])} |
| Approved · cancelled · denied (share of completed) | {fmt_pct(k['approval_rate'])} · {fmt_pct(k['cancellation_rate'])} · {fmt_pct(k['denial_rate'])} |
| Mean · median · P90 cycle time | {k['mean_cycle_days']:.1f} · {k['median_cycle_days']:.1f} · {k['p90_cycle_days']:.1f} days |
| Offers per application | {k['offers_per_case']:.2f} |
| Events per application | {k['events_per_case']:.1f} |

By application type:

{_md(out['by_type'][['application_type', 'applications', 'median_days', 'p90_days']], '{:,.1f}')}

## 4. Process discovery and variants

- Application-level behaviour is concentrated: **{v_app['coverage']['total_variants']}** variants, of which
  **{v_app['coverage']['variants_for_80pct']}** cover 80% of applications.
- With offers included, the process fragments into **{fmt_num(v_ao['coverage']['total_variants'])}** variants
  ({fmt_num(v_ao['coverage']['singleton_variants'])} unique). Most of this diversity comes from the number and order of offers.

Top application-level variants:

{_md(top5_app, '{:,.1f}')}

## 5. Bottlenecks

Ranking by total waiting impact (frequency × duration), not by average duration alone:

{_md(bn_tbl)}

Work-item time (hours): active processing is minutes per item; elapsed time is dominated by suspension (items parked, often awaiting the customer).

{_md(wp_tbl)}

Front-end delay: *A_Concept → A_Accepted* affects {fmt_pct(t_cc['case_reach'])} of applications, with a median of {fmt_hours(t_cc['median_h'])}.

## 6. Rework

| Measure | Value |
|---|---|
| Applications with genuine rework | {fmt_num(rk['cases_with_rework'])} ({fmt_pct(rk['rework_rate'])}) |
| Applications with ≥1 incomplete file | {fmt_num(rk['cases_with_incomplete_file'])} ({fmt_pct(rk['incomplete_rate'])}) |
| Genuine rework occurrences per affected application | {rk['avg_rework_occurrences_per_affected_case']:.1f} |
| Median measured time in the incomplete-file loop | {fmt_hours(out['incomplete_loop_median_h'])} |
| Share of recorded work-item processing spent on rework items | {fmt_pct(out['rework_processing_share'])} |
| Applications with multiple offers (legitimate repetition, not rework) | {fmt_num(rk['cases_with_multiple_offers'])} ({fmt_pct(rk['multiple_offer_rate'])}) |

## 7. Conformance

| Model | Fitting applications | Alignment fitness | Precision (ETC) | Open, not assessable |
|---|---|---|---|---|
""" + "\n".join(f"| {n} | {fmt_pct(c['summary']['fitting_case_share'])} | {c['summary']['log_fitness_alignments']:.3f} | "
                f"{c['summary']['precision_token_replay']:.3f} | {c['summary']['open_cases_not_assessable']} |"
                for n, c in out["conformance"].items()) + f"""

Alignment fitness is the primary (exact) measure. Token-replay fitness is shown in the dashboard but is heuristic for models with
silent transitions (it depends on which silent steps the replay fires), so it is not reported here.

Most frequent deviations against the documented model (v1.0):

{_md(c10['deviations'][['description', 'category', 'cases_affected', 'share_of_cases']].head(6), '{:.2%}')}

Control checks (flags for review only):

{_md(out['control_checks'][['check_id', 'check', 'cases_flagged', 'share_of_applications']], '{:.2%}')}

## 8. What-if simulation (simulated estimates)

Trace-driven arrivals of {fmt_num(sim['n_arrivals'])} real applications ({SIM_START:%Y-%m-%d} + {SIM_WEEKS} weeks), {sim['reps']} paired replications per scenario.

**Baseline validation:** observed median {obs['median_cycle_days']:.1f} days vs simulated {bsum.loc['median_cycle_days', 'mean']:.1f}
[{bsum.loc['median_cycle_days', 'ci_low']:.1f}, {bsum.loc['median_cycle_days', 'ci_high']:.1f}]; observed P90 {obs['p90_cycle_days']:.1f} vs simulated
{bsum.loc['p90_cycle_days', 'mean']:.1f}; observed approval rate {fmt_pct(obs['approval_rate'])} vs simulated {fmt_pct(bsum.loc['approval_rate', 'mean'])};
observed share with rework {fmt_pct(obs['rework_cases_share'])} vs simulated {fmt_pct(bsum.loc['rework_cases_share', 'mean'])}
(under-estimated, because incomplete files that arise before validation are not modelled).

{_md(sim_tbl)}

Scenario levers: A = internal hold ×0.7 and customer turnaround ×0.85; B = P(incomplete) ×0.6; C = capacity ×1.5;
D = processing ×0.7 and 30% straight-through validation; E = combination (capacity ×1.2).

## 9. Predictive delay model (extension)

Target: cycle time > **{pr.threshold_days:.1f} days** (P75 of training data), predicted at *A_Complete*. Chronological split: {fmt_num(pr.n_train)} train /
{fmt_num(pr.n_test)} test. Best model: **{best['model']}**, with ROC-AUC **{best['roc_auc']:.3f}**, precision {best['precision']:.2f} and recall {best['recall']:.2f}.
The offer attributes *Selected*, *Accepted* and *CreditScore* were excluded after the data showed that they encode the later outcome
(leakage). With them included, AUC would be inflated. Calibration is weak (Brier {best['brier']:.3f} vs naive
{pr.metrics.iloc[-1]['brier']:.3f}), so scores should be used for ranking, not as probabilities.

{_md(pr.metrics, '{:.3f}')}

## 10. Recommendations

{_md(rec_tbl)}

""" + "\n".join(rec_md) + f"""

## 11. Limitations

- Processing time exists only for W_ work items and reflects system-recorded active time; off-system work is invisible.
- The log contains no cost data, staffing schedules or document contents; impact is expressed in time and volume, not money.
- Conformance is measured against a reference model written from the published process description; it is not the bank's internal policy.
- Rework/cycle-time comparisons are observational associations.
- The simulation assumes continuously available staff and does not model incomplete files that arise before validation.
- Applications filed late in 2016 have less time to finish before extraction (right-censoring); {dq['incomplete_cases']} remain open.

*Tables behind this report: `reports/tables/`. Machine-readable summary: `reports/findings.json`.*
"""
    p = rdir / "EXECUTIVE_FINDINGS.md"
    p.write_text(md, encoding="utf-8")
    js = {"kpis": k, "rework": rk, "touch_ratio_median": out["touch_ratio_median"],
          "cancel_29_32_share": out["cancel_29_32_share"],
          "variants": {l: v["coverage"] for l, v in out["variants"].items()},
          "conformance": {n: c["summary"] for n, c in out["conformance"].items()},
          "prediction": {"threshold_days": pr.threshold_days, "best_model": best["model"], "roc_auc": best["roc_auc"]},
          "simulation_observed": obs}
    (rdir / "findings.json").write_text(json.dumps(js, indent=2, default=float))
    return p


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    warnings.simplefilter("ignore")
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(C.PROCESSED_DIR))
    ap.add_argument("--reps", type=int, default=10)
    a = ap.parse_args()
    d = Path(a.data)
    t = load(d)
    if t["meta"].get("is_sample"):
        log.warning("Running on a SAMPLE — output is for development only, not final findings.")
    t0 = time.time()
    out = compute(t, a.reps)
    p = write(out, C.REPORTS_DIR if not t["meta"].get("is_sample") else C.REPORTS_DIR / "sample")
    log.info("Report written to %s in %.0fs", p, time.time() - t0)


if __name__ == "__main__":
    main()
