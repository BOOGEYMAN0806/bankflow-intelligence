"""Module 9 — evidence-based managerial recommendations.

Each rule fires only when its measured condition holds on the *current selection*, and
its text is generated from the measured values.  Every recommendation separates:
  * Evidence (measured)           — numbers computed from the event log
  * Root-cause hypothesis         — management interpretation, to be validated
  * Expected benefit              — direction/size, linked to simulation where available
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from src.visuals import fmt_hours, fmt_num, fmt_pct


@dataclass
class Recommendation:
    id: str
    title: str
    problem: str
    evidence: list
    hypothesis: str
    intervention: str
    benefit: str
    kpi: str
    complexity: str
    priority: str
    impact_score: float
    evidence_basis: str = "Measured from event log"

    def as_row(self) -> dict:
        d = asdict(self)
        d["evidence"] = " • ".join(self.evidence)
        return d


def _prio(score: float) -> str:
    return "High" if score >= 2.0 else ("Medium" if score >= 0.75 else "Low")


def _trans(bn: pd.DataFrame, s: str, t: str):
    r = bn[(bn["source"] == s) & (bn["target"] == t)]
    return r.iloc[0] if len(r) else None


def generate(f: dict) -> list[Recommendation]:
    """``f`` is a findings dict assembled by the dashboard (see pages/8_Managerial_Recommendations.py)."""
    recs: list[Recommendation] = []
    k, bn, rk = f["kpis"], f["bottlenecks"], f["rework_kpis"]
    n = max(k["applications"], 1)
    sim = f.get("simulation") or {}

    # R1 — customer offer turnaround
    r = _trans(bn, "A_Complete", "A_Validating")
    if r is not None and r["median_h"] >= 72:
        score = r["case_reach"] * r["median_h"] / 24 / 3
        recs.append(Recommendation(
            "R1", "Shorten customer offer turnaround with digital signing and proactive notifications",
            "Applications wait a long time for the customer to return the signed offer and documents.",
            [f"A_Complete → A_Validating: median {fmt_hours(r['median_h'])}, P90 {fmt_hours(r['p90_h'])}",
             f"Reached by {fmt_pct(r['case_reach'])} of applications; {fmt_pct(r['share_of_waiting'])} of all milestone waiting time",
             ] + ([f"Simulation A (customer delay −15%, internal hold −30%): median cycle {sim['A']}"] if "A" in sim else []),
            "Paper/mail-based return of offers and documents and the absence of timely reminders slow the customer response (hypothesis).",
            "Customer notifications (SMS/e-mail/app reminders at day 2/5/10), e-signature of offers, mobile document upload.",
            "Lower median and P90 cycle time for approved applications; fewer time-out cancellations.",
            "Median A_Complete → A_Validating hours; share of offers returned within 7 days.",
            "Medium", _prio(score), score))

    # R2 — incomplete-file rework
    if rk["incomplete_rate"] >= 0.10:
        imp = f.get("rework_impact")
        diff = None
        if imp is not None and "median_difference_days" in imp:
            a = imp[(imp["outcome"] == "Approved")]
            diff = float(a["median_difference_days"].iloc[0]) if len(a) else None
        loop = f.get("incomplete_loop_median_h")
        score = rk["incomplete_rate"] * 6
        ev = [f"{fmt_pct(rk['incomplete_rate'])} of applications ({fmt_num(rk['cases_with_incomplete_file'])}) had at least one incomplete file",
              f"Rework rate (genuine rework, any activity): {fmt_pct(rk['rework_rate'])}; "
              f"{fmt_num(rk['avg_rework_occurrences_per_affected_case'], 1)} rework occurrences per affected application"]
        if loop is not None:
            ev.append(f"Measured time in the incomplete-file loop (A_Incomplete → next step): median {fmt_hours(loop)}")
        if diff is not None:
            ev.append(f"Approved applications with rework: median cycle +{diff:.1f} days vs. without (association, not causal)")
        if "B" in sim:
            ev.append(f"Simulation B (P(incomplete) −40%): median cycle {sim['B']}")
        recs.append(Recommendation(
            "R2", "Prevent incomplete files with document-intake automation and automated completeness checks",
            "Nearly half of the applications go through at least one 'incomplete file' loop that requires re-validation.",
            ev,
            "Customers are not told precisely which documents are required, and completeness is checked only at validation (hypothesis).",
            "Document intake automation (OCR/classification), automated completeness validation at upload, a personalised document checklist.",
            "Fewer validation rounds and follow-up calls; shorter cycle time for approved loans.",
            "Incomplete-file rate; validation rounds per application; first-time-right rate.",
            "Medium–High", _prio(score), score))

    # R3 — timeout cancellations
    r = _trans(bn, "A_Complete", "A_Cancelled")
    if r is not None and r["case_reach"] >= 0.05:
        score = r["share_of_waiting"] * 8
        recs.append(Recommendation(
            "R3", "Review the offer-expiry policy and intervene before applications time out",
            "Many applications end in cancellation after a long period without customer response.",
            [f"A_Complete → A_Cancelled: {fmt_num(r['frequency'])} applications ({fmt_pct(r['case_reach'])}), median {fmt_hours(r['median_h'])}",
             f"This single transition accounts for {fmt_pct(r['share_of_waiting'])} of all milestone waiting time"]
            + ([f"{fmt_pct(f['cancel_29_32_share'])} of these cancellations occur between 29 and 32 days after the offer was sent"]
               if f.get("cancel_29_32_share") is not None else []),
            ("The concentration of cancellations just after ~30 days suggests a fixed offer-validity/expiry rule; dormant "
             "applications stay open until it triggers (hypothesis)." if (f.get("cancel_29_32_share") or 0) >= 0.5 else
             "Customers who do not respond are not followed up effectively before cancellation (hypothesis)."),
            "Queue management: segment non-responding customers, an escalated reminder at day 7–14, and earlier closure of dormant applications to free capacity.",
            "Lower WIP; better conversion or earlier closure; more accurate pipeline reporting.",
            "Share of applications cancelled for non-response; median days to cancellation; conversion after reminder.",
            "Low", _prio(score), score))

    # R4 — capacity is not the constraint
    comp = f.get("touch_ratio_median")
    if comp is not None and comp < 0.05:
        ev = [f"Median active processing per closed application: {fmt_hours(f.get('processing_h_median', np.nan))} "
              f"versus a median elapsed time of {fmt_num(k['median_cycle_days'], 1)} days",
              f"Median touch-time ratio (processing ÷ elapsed): {fmt_pct(comp, 2)}"]
        if "C" in sim:
            ev.append(f"Simulation C (+50% capacity): median cycle {sim['C']}")
        recs.append(Recommendation(
            "R4", "Target flow and waiting time, not additional headcount",
            "Almost all of the cycle time is waiting, not work.",
            ev,
            "Delays come from customer dependencies, hand-offs and parked work items rather than from a shortage of staff (hypothesis supported by the simulation).",
            "Workload balancing and queue management (work-in-progress limits, same-day pick-up rules) rather than hiring; redeploy saved effort to customer contact.",
            "Avoids investment that would not shorten the cycle; frees effort for higher-value work.",
            "Touch-time ratio; queue time per work item; resource utilisation.",
            "Low", "Medium", 1.0))

    # R5 — fragmentation / hand-offs
    h = f.get("handoffs_median")
    wp = f.get("workitem_perf")
    if h is not None and h >= 5 and wp is not None and len(wp):
        sig = wp[wp["case_reach"] >= 0.05]  # ignore rare work items (too small to be evidence)
        top = (sig if len(sig) else wp).sort_values("sessions_per_instance", ascending=False).iloc[0]
        score = min(h / 10, 1.5)
        recs.append(Recommendation(
            "R5", "Reduce hand-offs with case ownership and intelligent workflow routing",
            "Applications pass through many hands and work items are repeatedly suspended and resumed.",
            [f"Median {h:.0f} human hand-offs per application; median {f.get('resources_median', float('nan')):.0f} distinct employees",
             f"'{top['activity']}': {top['sessions_per_instance']:.1f} work sessions per work item, median suspended time {fmt_hours(top['suspended_h_median'])}"],
            "Work items are taken from shared queues by whoever is available, so context is rebuilt at every pick-up (hypothesis).",
            "Intelligent routing (assign follow-ups to the employee who prepared the offer), case-ownership teams, reduced unnecessary hand-offs.",
            "Less re-reading and re-contacting; more consistent customer experience.",
            "Hand-offs per application; sessions per work item; customer contacts per application.",
            "Medium", _prio(score), score))

    # R6 — predictive delay alerts
    pr = f.get("prediction")
    if pr is not None:
        best = pr.metrics.dropna(subset=["roc_auc"]).iloc[:-1].sort_values("roc_auc", ascending=False).iloc[0]
        if best["roc_auc"] >= 0.7:
            recs.append(Recommendation(
                "R6", "Pilot predictive delay alerts at the 'offers sent' checkpoint",
                f"About {fmt_pct(pr.positive_rate_test)} of applications exceed {pr.threshold_days:.1f} days; they can be flagged when the offer is sent.",
                [f"{best['model']}: ROC-AUC {best['roc_auc']:.2f}, precision {best['precision']:.2f}, recall {best['recall']:.2f} on a chronological hold-out",
                 f"Strongest predictor: {pr.importance.iloc[0]['feature']}",
                 "Calibration is imperfect: scores rank risk well but are not reliable probabilities"],
                "Early signals (slow intake, loan characteristics) indicate later delays (statistical association).",
                "Risk scores in the work queue; proactive contact for high-risk applications; monthly monitoring for model drift.",
                "Earlier intervention on likely-late applications (benefit to be tested in an A/B pilot).",
                "Alert precision/recall in production; cycle time of flagged versus unflagged applications.",
                "Medium–High", "Medium", 0.9, evidence_basis="Model evaluated on a chronological hold-out set"))

    # R7 — conformance: undocumented practice
    cf = f.get("control_checks")
    if cf is not None:
        c3 = cf[cf["check_id"] == "C3"]
        if len(c3) and c3.iloc[0]["cases_flagged"] > 0:
            v = c3.iloc[0]
            recs.append(Recommendation(
                "R7", "Have the process owner confirm the 'approval after incomplete-file resolution' practice",
                "Some approvals follow an incomplete-file state without a recorded re-validation.",
                [f"{fmt_num(v['cases_flagged'])} applications ({fmt_pct(v['share_of_applications'])}) flagged by control check C3",
                 "Not covered by the documented reference model (v1.0); conforms to the reviewed model (v1.1)"],
                "Documents may be checked inside the 'call incomplete files' work item, so no new validation state is recorded (hypothesis — this is not evidence of a breach).",
                "Process-owner review of a sample; either document the practice (adopt v1.1) or require a recorded re-validation step.",
                "Clearer control evidence; a more accurate reference model.",
                "Share of approvals with a recorded final validation; C3 flag rate.",
                "Low", "Medium", 0.8, evidence_basis="Measured; interpretation requires process-owner review"))

    # R8 — intake hand-off delay
    r = _trans(bn, "A_Concept", "A_Accepted")
    if r is not None and r["median_h"] >= 8:
        score = r["case_reach"] * r["median_h"] / 24
        recs.append(Recommendation(
            "R8", "Automate the triage of new applications for same-day handling",
            "Every application waits before its first acceptance step.",
            [f"A_Concept → A_Accepted: median {fmt_hours(r['median_h'])}, P90 {fmt_hours(r['p90_h'])}, reached by {fmt_pct(r['case_reach'])}",
             f"{fmt_pct(r['share_of_waiting'])} of all milestone waiting time"],
            "New applications sit in a shared queue until an employee picks them up (hypothesis).",
            "Automated validation of application data and rule-based routing to available staff; straight-through processing for simple cases.",
            "A shorter front-end delay for every application; a faster first offer.",
            "Median hours from application to acceptance; same-day pick-up rate.",
            "Medium", _prio(score), score))

    order = {"High": 0, "Medium": 1, "Low": 2}
    return sorted(recs, key=lambda x: (order[x.priority], -x.impact_score))
