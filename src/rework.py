"""Module 4 — rework and repetition analysis.

A repetition is not automatically an error.  Every repeated activity is classified
using the reviewable table ``config.REPETITION_CLASSES`` into genuine rework,
legitimate business interaction (e.g. multiple offers), customer follow-up, or
administrative events.  Only *genuine rework* drives the rework rate.

Occurrence counting:
* A_ / O_ activities: number of events per case (they are single 'complete' state changes).
* W_ activities: number of work-item *instances* per case (from the lifecycle table), so
  suspend/resume cycles of one work item are NOT counted as repetitions.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config as C
from src.kpis import safe_div

HOURS = 3600.0


def occurrence_counts(events: pd.DataFrame, workitems: pd.DataFrame | None) -> pd.DataFrame:
    ao = events[events[C.ORIGIN].isin(["Application", "Offer"])]
    c1 = ao.groupby([C.CASE, C.ACT]).size().rename("occurrences").reset_index()
    if workitems is not None and not workitems.empty:
        c2 = workitems.groupby([C.CASE, C.ACT]).size().rename("occurrences").reset_index()
        c1 = pd.concat([c1, c2], ignore_index=True)
    c1["repetition_class"] = c1[C.ACT].map(lambda a: C.REPETITION_CLASSES.get(a, {}).get("class", C.DEFAULT_REPETITION_CLASS))
    is_ind = c1[C.ACT].isin(C.REWORK_INDICATOR_ACTIVITIES)
    c1["extra_occurrences"] = (c1["occurrences"] - 1).clip(lower=0)
    c1["rework_occurrences"] = np.where(c1["repetition_class"] == "genuine_rework",
                                        np.where(is_ind, c1["occurrences"], c1["extra_occurrences"]), 0)
    return c1


def repetition_summary(counts: pd.DataFrame, n_cases: int) -> pd.DataFrame:
    g = counts.groupby(C.ACT)
    t = pd.DataFrame({
        "cases_with_activity": g.size(),
        "cases_repeated": g["occurrences"].apply(lambda s: int((s > 1).sum())),
        "total_occurrences": g["occurrences"].sum(),
        "extra_occurrences": g["extra_occurrences"].sum(),
        "rework_occurrences": g["rework_occurrences"].sum(),
        "max_per_case": g["occurrences"].max(),
    })
    rep = counts[counts["occurrences"] > 1].groupby(C.ACT)["occurrences"].mean()
    t["avg_occurrences_when_repeated"] = rep
    t["repeat_rate_within_activity"] = t["cases_repeated"] / t["cases_with_activity"]
    t["repeat_rate_all_cases"] = t["cases_repeated"] / n_cases if n_cases else np.nan
    t["repetition_class"] = t.index.map(lambda a: C.REPETITION_CLASSES.get(a, {}).get("class", C.DEFAULT_REPETITION_CLASS))
    t["rationale"] = t.index.map(lambda a: C.REPETITION_CLASSES.get(a, {}).get("rationale", "Not classified — review."))
    return t.sort_values("extra_occurrences", ascending=False).reset_index()


def case_rework(cases: pd.DataFrame, counts: pd.DataFrame) -> pd.DataFrame:
    """One row per case with rework flags and counts by repetition class."""
    piv = counts.pivot_table(index=C.CASE, columns="repetition_class", values="extra_occurrences",
                             aggfunc="sum", fill_value=0)
    rw = counts.groupby(C.CASE)["rework_occurrences"].sum().rename("rework_occurrences")
    out = cases[[C.CASE, "outcome", "is_closed", "cycle_time_days", "n_offers", "n_incomplete",
                 "application_type", "loan_goal"]].set_index(C.CASE)
    out = out.join(rw).join(piv.add_prefix("extra_"))
    out = out.fillna({c: 0 for c in out.columns if c.startswith("extra_") or c == "rework_occurrences"})
    out["has_rework"] = out["rework_occurrences"] > 0
    out["has_multiple_offers"] = out["n_offers"] > 1
    return out.reset_index()


def rework_kpis(case_rw: pd.DataFrame) -> dict:
    n = len(case_rw)
    aff = case_rw[case_rw["has_rework"]]
    return {
        "cases": n,
        "cases_with_rework": int(len(aff)),
        "rework_rate": safe_div(len(aff), n),
        "avg_rework_occurrences_per_affected_case": float(aff["rework_occurrences"].mean()) if len(aff) else float("nan"),
        "cases_with_incomplete_file": int((case_rw["n_incomplete"] > 0).sum()),
        "incomplete_rate": safe_div((case_rw["n_incomplete"] > 0).sum(), n),
        "cases_with_multiple_offers": int(case_rw["has_multiple_offers"].sum()),
        "multiple_offer_rate": safe_div(case_rw["has_multiple_offers"].sum(), n),
    }


def rework_time_impact(case_rw: pd.DataFrame) -> pd.DataFrame:
    """Cycle-time comparison of closed cases with vs. without genuine rework, within each outcome.

    This is an observational association (stratified by outcome), not a causal estimate.
    """
    c = case_rw[case_rw["is_closed"]]
    g = c.groupby(["outcome", "has_rework"])["cycle_time_days"]
    t = pd.DataFrame({"applications": g.size(), "median_days": g.median(), "mean_days": g.mean(),
                      "p90_days": g.quantile(0.9)}).reset_index()
    wide = t.pivot(index="outcome", columns="has_rework", values="median_days")
    if True in wide and False in wide:
        diff = (wide[True] - wide[False]).rename("median_difference_days")
        t = t.merge(diff, left_on="outcome", right_index=True, how="left")
    return t


def incomplete_loop_time(events: pd.DataFrame) -> pd.DataFrame:
    """Measured time inside the 'incomplete file' loop: A_Incomplete -> next A_Validating (hours).

    This is the directly measurable extra elapsed time caused by incomplete files
    (customer document turnaround + re-submission).
    """
    a = events[events[C.ACT].isin(["A_Incomplete", "A_Validating", *C.OUTCOME_ACTIVITIES.keys()])][[C.CASE, C.ACT, C.TS]]
    nxt_act = a[C.ACT].shift(-1)
    same = (a[C.CASE].shift(-1) == a[C.CASE]).fillna(False).astype(bool)
    m = (a[C.ACT] == "A_Incomplete").fillna(False).astype(bool) & same
    loops = a[m].copy()
    loops["next_activity"] = nxt_act[m]
    loops["hours"] = ((a[C.TS].shift(-1) - a[C.TS]).dt.total_seconds() / HOURS)[m]
    return loops


def rework_workitem_hours(workitems: pd.DataFrame) -> pd.DataFrame:
    """Processing hours spent on rework work-item instances (repeat instances + indicator activities)."""
    if workitems is None or workitems.empty:
        return pd.DataFrame()
    w = workitems.sort_values([C.CASE, C.ACT, "created_ts"]).copy()
    w["occ"] = w.groupby([C.CASE, C.ACT]).cumcount() + 1
    cls = w[C.ACT].map(lambda a: C.REPETITION_CLASSES.get(a, {}).get("class", C.DEFAULT_REPETITION_CLASS))
    w["is_rework"] = (cls == "genuine_rework") & ((w["occ"] > 1) | w[C.ACT].isin(C.REWORK_INDICATOR_ACTIVITIES))
    g = w.groupby([C.ACT, "is_rework"])["processing_h"].agg(["size", "sum"]).reset_index()
    return g.rename(columns={"size": "instances", "sum": "processing_h"})


def loop_patterns(view_events: pd.DataFrame, top: int = 15) -> pd.DataFrame:
    """Self-loops (a->a) and short loops (a->b->a) in milestone sequences."""
    e = view_events[[C.CASE, C.ACT]].astype(object)
    a0, a1, a2 = e[C.ACT], e[C.ACT].shift(-1), e[C.ACT].shift(-2)
    s1 = e[C.CASE].shift(-1) == e[C.CASE]
    s2 = s1 & (e[C.CASE].shift(-2) == e[C.CASE])
    self_loop = pd.DataFrame({"pattern": (a0 + " ↺")[s1 & (a0 == a1)], C.CASE: e[C.CASE][s1 & (a0 == a1)]})
    m2 = s2 & (a0 == a2) & (a0 != a1)
    short = pd.DataFrame({"pattern": (a0 + " → " + a1 + " → " + a0)[m2], C.CASE: e[C.CASE][m2]})
    allp = pd.concat([self_loop.assign(loop_type="self-loop"), short.assign(loop_type="length-2 loop")])
    t = allp.groupby(["pattern", "loop_type"]).agg(occurrences=(C.CASE, "size"), cases=(C.CASE, "nunique")).reset_index()
    return t.sort_values("occurrences", ascending=False).head(top)
