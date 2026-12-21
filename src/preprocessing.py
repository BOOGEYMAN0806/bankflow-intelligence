"""Module 1c — preprocessing into analytical tables.

Three entity levels are kept separate to avoid double counting:

* ``cases``      — one row per loan application (the unit for all application KPIs)
* ``offers``     — one row per offer (an application can have several offers)
* ``workitems``  — one row per work-item *instance* (W_ events), with processing,
                   queue and suspended time derived from lifecycle transitions
* ``segments``   — the individual timed intervals behind ``workitems``
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config as C

HOURS = 3600.0
DAYS = 86400.0


# ---------------------------------------------------------------------------
# Application (case) table
# ---------------------------------------------------------------------------
def build_cases(events: pd.DataFrame) -> pd.DataFrame:
    g = events.groupby(C.CASE, sort=False)
    cases = pd.DataFrame({
        "start_ts": g[C.TS].min(),
        "end_ts": g[C.TS].max(),
        "n_events": g.size(),
        "n_activities": g[C.ACT].nunique(),
    })
    for col in ("loan_goal", "application_type", "requested_amount"):
        if col in events:
            cases[col] = g[col].first()

    # Outcome: first outcome event (outcomes are mutually exclusive in BPI 2017; verified in validation)
    out_ev = events[events[C.ACT].isin(C.OUTCOME_ACTIVITIES.keys())]
    first_out = out_ev.groupby(C.CASE, sort=False).agg(outcome_activity=(C.ACT, "first"), outcome_ts=(C.TS, "first"),
                                                       n_outcome_events=(C.ACT, "size"))
    cases = cases.join(first_out)
    cases["outcome"] = cases["outcome_activity"].map(C.OUTCOME_ACTIVITIES).fillna(C.OPEN_OUTCOME)
    cases["is_closed"] = cases["outcome_ts"].notna()

    # Durations — decision cycle time is only defined for closed cases (NaN otherwise, never imputed)
    cases["cycle_time_days"] = (cases["outcome_ts"] - cases["start_ts"]).dt.total_seconds() / DAYS
    cases["case_duration_days"] = (cases["end_ts"] - cases["start_ts"]).dt.total_seconds() / DAYS
    cases["post_decision_days"] = (cases["end_ts"] - cases["outcome_ts"]).dt.total_seconds() / DAYS

    counts = events.groupby([C.CASE, C.ACT], sort=False).size().unstack(fill_value=0)
    def cnt(a: str) -> pd.Series:
        return counts[a] if a in counts else pd.Series(0, index=counts.index)
    cases["n_offers"] = cnt(C.OFFER_CREATE_ACTIVITY).reindex(cases.index).fillna(0).astype(int)
    cases["n_incomplete"] = cnt("A_Incomplete").reindex(cases.index).fillna(0).astype(int)
    cases["n_validating"] = cnt("A_Validating").reindex(cases.index).fillna(0).astype(int)
    cases["had_fraud_check"] = (cnt("W_Assess potential fraud").reindex(cases.index).fillna(0) > 0)
    cases["submitted_online"] = (cnt("A_Submitted").reindex(cases.index).fillna(0) > 0)

    cases["start_month"] = cases["start_ts"].dt.tz_convert(None).dt.to_period("M").astype(str)
    cases["start_date"] = cases["start_ts"].dt.tz_convert(None).dt.normalize()
    cases.index.name = C.CASE
    return cases.reset_index()


# ---------------------------------------------------------------------------
# Offer table
# ---------------------------------------------------------------------------
def build_offers(events: pd.DataFrame) -> pd.DataFrame:
    ev = events[events[C.OFFER].notna()]
    if ev.empty:
        return pd.DataFrame(columns=["offer_id", C.CASE])
    create = ev[ev[C.ACT] == C.OFFER_CREATE_ACTIVITY]
    attr_cols = [c for c in ("offered_amount", "monthly_cost", "number_of_terms", "first_withdrawal_amount",
                             "credit_score", "offer_selected_flag", "offer_accepted_flag") if c in ev]
    offers = create[[C.OFFER, C.CASE, C.TS] + attr_cols].rename(columns={C.TS: "created_ts"}).set_index(C.OFFER)

    def first_ts(act):
        return ev[ev[C.ACT] == act].groupby(C.OFFER)[C.TS].min()

    offers["sent_ts"] = ev[ev[C.ACT].str.startswith("O_Sent", na=False)].groupby(C.OFFER)[C.TS].min()
    offers["sent_channel"] = ev[ev[C.ACT].str.startswith("O_Sent", na=False)].groupby(C.OFFER)[C.ACT].first() \
        .str.extract(r"\((.*)\)")[0]
    offers["returned_ts"] = first_ts("O_Returned")
    final = ev[ev[C.ACT].isin(C.OFFER_FINAL_ACTIVITIES.keys())].groupby(C.OFFER).agg(final_activity=(C.ACT, "last"),
                                                                                     final_ts=(C.TS, "last"))
    offers = offers.join(final)
    offers["offer_status"] = offers["final_activity"].map(C.OFFER_FINAL_ACTIVITIES).fillna("Open")
    offers["days_to_return"] = (offers["returned_ts"] - offers["sent_ts"]).dt.total_seconds() / DAYS
    offers["days_to_final"] = (offers["final_ts"] - offers["created_ts"]).dt.total_seconds() / DAYS
    offers = offers.reset_index().rename(columns={C.OFFER: "offer_id"})
    offers = offers.sort_values([C.CASE, "created_ts"])
    offers["offer_seq"] = offers.groupby(C.CASE).cumcount() + 1
    return offers.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Work-item lifecycle analysis
# ---------------------------------------------------------------------------
def build_workitems(events: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Derive processing / queue / suspended intervals from W_ lifecycle transitions.

    Pairing rule (within case and activity, chronological):
      * processing: start|resume  ->  suspend|complete|ate_abort|withdraw
      * queue wait: schedule      ->  start
      * suspended : suspend       ->  resume
    Instance number = count of 'schedule' events seen so far for that (case, activity).
    Returns (segments, instances, diagnostics).
    """
    w = events[(events[C.ORIGIN] == "Workflow")][[C.CASE, C.ACT, C.LIFE, C.TS, C.RES, "event_index"]].copy()
    if w.empty:
        return pd.DataFrame(), pd.DataFrame(), {"workitem_events": 0}
    w = w.sort_values([C.CASE, C.ACT, C.TS, "event_index"], kind="mergesort")
    grp = w.groupby([C.CASE, C.ACT], sort=False)
    w["instance"] = (w[C.LIFE] == C.LC_SCHEDULE).astype(int)
    w["instance"] = grp["instance"].cumsum()
    w["prev_life"] = grp[C.LIFE].shift()
    w["prev_ts"] = grp[C.TS].shift()
    w["prev_res"] = grp[C.RES].shift()

    life, prev = w[C.LIFE], w["prev_life"]
    kind = np.select(
        [life.isin(C.LC_ACTIVE_END) & prev.isin(C.LC_ACTIVE_START),
         (life == "start") & (prev == C.LC_SCHEDULE),
         (life == "resume") & (prev == "suspend")],
        ["processing", "queue", "suspended"], default="")
    w["kind"] = kind
    seg = w[w["kind"] != ""].copy()
    seg["duration_h"] = (seg[C.TS] - seg["prev_ts"]).dt.total_seconds() / HOURS
    seg = seg.rename(columns={"prev_ts": "seg_start", C.TS: "seg_end"})
    seg["resource_at_start"] = seg["prev_res"]
    segments = seg[[C.CASE, C.ACT, "instance", "kind", "seg_start", "seg_end", "duration_h", "resource_at_start"]] \
        .reset_index(drop=True)

    # Unpaired transitions (diagnostic): an active-end without an active start before it, etc.
    ends = life.isin(C.LC_ACTIVE_END - {"withdraw"}) & ~prev.isin(C.LC_ACTIVE_START)
    abort_after_suspend = int((ends & (life == "ate_abort") & (prev == "suspend")).sum())
    unpaired = int(ends.sum()) - abort_after_suspend

    piv = segments.pivot_table(index=[C.CASE, C.ACT, "instance"], columns="kind", values="duration_h",
                               aggfunc="sum", fill_value=0.0)
    for k in ("processing", "queue", "suspended"):
        if k not in piv:
            piv[k] = 0.0
    sessions = segments[segments["kind"] == "processing"].groupby([C.CASE, C.ACT, "instance"]).size()
    inst = w.groupby([C.CASE, C.ACT, "instance"]).agg(created_ts=(C.TS, "min"), end_ts=(C.TS, "max"),
                                                       end_type=(C.LIFE, "last"),
                                                       resources=(C.RES, "nunique"))
    inst = inst.join(piv[["processing", "queue", "suspended"]]).join(sessions.rename("n_sessions"))
    inst = inst.rename(columns={"processing": "processing_h", "queue": "queue_h", "suspended": "suspended_h"})
    inst[["processing_h", "queue_h", "suspended_h"]] = inst[["processing_h", "queue_h", "suspended_h"]].fillna(0.0)
    inst["n_sessions"] = inst["n_sessions"].fillna(0).astype(int)
    inst["elapsed_h"] = (inst["end_ts"] - inst["created_ts"]).dt.total_seconds() / HOURS
    inst = inst.reset_index()
    diag = {
        "workitem_events": int(len(w)),
        "processing_segments": int((segments["kind"] == "processing").sum()),
        "queue_segments": int((segments["kind"] == "queue").sum()),
        "suspended_segments": int((segments["kind"] == "suspended").sum()),
        "abort_of_suspended_items": abort_after_suspend,
        "unpaired_end_transitions": unpaired,
        "instances": int(len(inst)),
    }
    return segments, inst, diag


# ---------------------------------------------------------------------------
# Abstraction views
# ---------------------------------------------------------------------------
def view(events: pd.DataFrame, level: str = C.DEFAULT_VIEW) -> pd.DataFrame:
    """Return the events used at a given abstraction level (one event = one step).

    * application        : A_ events (all are instantaneous 'complete' state changes)
    * application_offer  : A_ and O_ events
    * full               : A_, O_ and the creation ('schedule') of each W_ work item; W_ items
                           without a schedule event are represented by their first 'start'.
    """
    origin = events[C.ORIGIN]
    if level == "application":
        return events[origin == "Application"]
    if level == "application_offer":
        return events[origin.isin(["Application", "Offer"])]
    if level == "full":
        is_w = origin == "Workflow"
        keep = ~is_w | (events[C.LIFE] == C.LC_SCHEDULE)
        return events[keep]
    raise ValueError(f"Unknown view level: {level}")
