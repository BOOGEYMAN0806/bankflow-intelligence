"""Module 3 — performance and bottleneck analysis.

Time concepts (see docs/METHODOLOGY.md):
* **Processing time** — time a resource actively works on a work item:
  start|resume -> suspend|complete|ate_abort (only W_ work items have this information).
* **Queue time** — work item created (schedule) -> first start.
* **Suspended time** — work item parked (suspend -> resume), mostly waiting for the customer.
* **Transition (waiting) time** — elapsed time between consecutive milestone events in a case.
* **Elapsed (cycle) time** — case start -> outcome.
A_ and O_ events are instantaneous state changes, so their own "duration" is not defined:
this limitation is reported in the dashboard.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config as C
from src.kpis import safe_div

HOURS = 3600.0


def activity_frequency(events: pd.DataFrame) -> pd.DataFrame:
    n_cases = events[C.CASE].nunique()
    g = events.groupby(C.ACT)
    t = pd.DataFrame({"events": g.size(), "cases": g[C.CASE].nunique()})
    t["case_coverage"] = t["cases"] / n_cases if n_cases else np.nan
    t["events_per_case_when_present"] = t["events"] / t["cases"]
    return t.sort_values("events", ascending=False).reset_index()


def transitions(view_events: pd.DataFrame) -> pd.DataFrame:
    """Directly-follows pairs with frequency and elapsed-time statistics (hours)."""
    e = view_events[[C.CASE, C.ACT, C.TS]]
    nxt_case = e[C.CASE].shift(-1)
    same = (nxt_case == e[C.CASE]).fillna(False).to_numpy(dtype=bool)
    src = e[C.ACT].to_numpy()[same]
    dst = e[C.ACT].shift(-1).to_numpy()[same]
    dur = ((e[C.TS].shift(-1) - e[C.TS]).dt.total_seconds() / HOURS).to_numpy()[same]
    cases = e[C.CASE].to_numpy()[same]
    df = pd.DataFrame({"source": src, "target": dst, "hours": dur, C.CASE: cases})
    g = df.groupby(["source", "target"])
    t = pd.DataFrame({
        "frequency": g.size(),
        "cases": g[C.CASE].nunique(),
        "mean_h": g["hours"].mean(),
        "median_h": g["hours"].median(),
        "p90_h": g["hours"].quantile(0.9),
        "total_days": g["hours"].sum() / 24.0,
    }).reset_index()
    return t.sort_values("frequency", ascending=False).reset_index(drop=True)


def rank_bottlenecks(trans: pd.DataFrame, n_cases: int, min_frequency: int = 50) -> pd.DataFrame:
    """Rank transitions by operational significance, not by average duration alone.

    impact_days      = total elapsed days spent on the transition across all cases (frequency x mean)
    case_reach       = share of selected applications that pass through the transition
    days_per_app     = impact_days / applications in selection (average delay contribution per application)
    The ranking uses impact_days; severity labels combine reach and median delay.
    """
    t = trans[trans["frequency"] >= min_frequency].copy()
    if t.empty:
        return t
    t["case_reach"] = t["cases"] / n_cases if n_cases else np.nan
    t["days_per_app"] = t["total_days"] / n_cases if n_cases else np.nan
    total = t["total_days"].sum()
    t["share_of_waiting"] = t["total_days"] / total if total else np.nan
    t = t.sort_values("total_days", ascending=False).reset_index(drop=True)
    t["rank"] = np.arange(1, len(t) + 1)
    med_cut = t["median_h"].quantile(0.75)
    def sev(r):
        if r["share_of_waiting"] >= 0.10 or (r["case_reach"] >= 0.25 and r["median_h"] >= med_cut):
            return "Critical"
        if r["share_of_waiting"] >= 0.03:
            return "Significant"
        return "Minor"
    t["severity"] = t.apply(sev, axis=1)
    return t


def workitem_performance(workitems: pd.DataFrame, n_cases: int) -> pd.DataFrame:
    """Per W_ activity: processing vs queue vs suspended time (hours)."""
    if workitems is None or workitems.empty:
        return pd.DataFrame()
    g = workitems.groupby(C.ACT)
    t = pd.DataFrame({
        "instances": g.size(),
        "cases": g[C.CASE].nunique(),
        "sessions": g["n_sessions"].sum(),
        "processing_h_total": g["processing_h"].sum(),
        "processing_h_median": g["processing_h"].median(),
        "processing_h_mean": g["processing_h"].mean(),
        "queue_h_median": g["queue_h"].median(),
        "queue_h_mean": g["queue_h"].mean(),
        "suspended_h_median": g["suspended_h"].median(),
        "suspended_h_mean": g["suspended_h"].mean(),
        "elapsed_h_median": g["elapsed_h"].median(),
        "elapsed_h_p90": g["elapsed_h"].quantile(0.9),
        "elapsed_h_total": g["elapsed_h"].sum(),
    })
    t["case_reach"] = t["cases"] / n_cases if n_cases else np.nan
    t["touch_ratio"] = t["processing_h_total"] / t["elapsed_h_total"].where(t["elapsed_h_total"] > 0)
    t["sessions_per_instance"] = t["sessions"] / t["instances"]
    return t.sort_values("elapsed_h_total", ascending=False).reset_index()


def case_time_composition(cases: pd.DataFrame, workitems: pd.DataFrame) -> pd.DataFrame:
    """Per closed case: active processing hours vs elapsed cycle hours (touch-time ratio).

    Processing is counted only for work-item sessions that started before the decision,
    so post-decision clean-up does not inflate it.
    """
    closed = cases[cases["is_closed"]][[C.CASE, "start_ts", "outcome_ts", "cycle_time_days", "outcome"]]
    if workitems is None or workitems.empty:
        closed = closed.assign(processing_h=np.nan)
    else:
        w = workitems.merge(closed[[C.CASE, "outcome_ts"]], on=C.CASE)
        w = w[w["created_ts"] <= w["outcome_ts"]]
        proc = w.groupby(C.CASE)["processing_h"].sum()
        closed = closed.merge(proc.rename("processing_h"), left_on=C.CASE, right_index=True, how="left")
        closed["processing_h"] = closed["processing_h"].fillna(0.0)  # no work-item sessions => zero active time (documented)
    closed["elapsed_h"] = closed["cycle_time_days"] * 24
    closed["waiting_h"] = (closed["elapsed_h"] - closed["processing_h"]).clip(lower=0)
    closed["touch_ratio"] = closed["processing_h"] / closed["elapsed_h"].where(closed["elapsed_h"] > 0)
    return closed


def activity_month_heatmap(view_events: pd.DataFrame, value: str = "median_h") -> pd.DataFrame:
    """Median outgoing waiting time (hours) per activity and month — for heatmaps."""
    e = view_events[[C.CASE, C.ACT, C.TS]].copy()
    e["next_ts"] = e[C.TS].shift(-1)
    e = e[(e[C.CASE].shift(-1) == e[C.CASE]).fillna(False).astype(bool)]
    e["h"] = (e["next_ts"] - e[C.TS]).dt.total_seconds() / HOURS
    e["month"] = e[C.TS].dt.tz_convert(None).dt.to_period("M").astype(str)
    agg = "median" if value == "median_h" else "count"
    return e.pivot_table(index=C.ACT, columns="month", values="h", aggfunc=agg)


def weekday_hour_load(events: pd.DataFrame) -> pd.DataFrame:
    """Event volume by weekday x hour (UTC+1 local approximated by UTC) — workload pattern."""
    ts = events[C.TS].dt.tz_convert("Europe/Amsterdam")
    t = pd.crosstab(ts.dt.day_name(), ts.dt.hour)
    order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return t.reindex([d for d in order if d in t.index])


def resource_workload(workitems: pd.DataFrame, segments: pd.DataFrame) -> pd.DataFrame:
    if segments is None or segments.empty:
        return pd.DataFrame()
    p = segments[segments["kind"] == "processing"]
    g = p.groupby("resource_at_start")
    t = pd.DataFrame({"sessions": g.size(), "processing_h": g["duration_h"].sum(),
                      "cases": g[C.CASE].nunique(), "activities": g[C.ACT].nunique()})
    return t.sort_values("processing_h", ascending=False).reset_index().rename(columns={"resource_at_start": "resource"})


def handoffs(events: pd.DataFrame, system_resources: tuple[str, ...] = ("User_1",)) -> pd.DataFrame:
    """Per case: number of resource changes between consecutive human-performed events.

    'User_1' performs automated/system steps in BPI 2017 (e.g. application creation, lead
    withdrawal) and is excluded so that only human hand-offs are counted.
    """
    e = events[~events[C.RES].isin(system_resources)][[C.CASE, C.RES]].astype(object)
    same_case = e[C.CASE].eq(e[C.CASE].shift())
    change = same_case & e[C.RES].ne(e[C.RES].shift())
    t = pd.DataFrame({C.CASE: e[C.CASE], "handoff": change}).groupby(C.CASE).agg(
        handoffs=("handoff", "sum"))
    t["distinct_resources"] = e.groupby(C.CASE)[C.RES].nunique()
    return t.reset_index()


def transition_hours(view_events: pd.DataFrame, source: str, target: str) -> pd.Series:
    """Elapsed hours for every direct occurrence of source -> target."""
    e = view_events[[C.CASE, C.ACT, C.TS]]
    same = (e[C.CASE].shift(-1) == e[C.CASE]).fillna(False).astype(bool)
    m = same & (e[C.ACT] == source).fillna(False).astype(bool) & (e[C.ACT].shift(-1) == target).fillna(False).astype(bool)
    return ((e[C.TS].shift(-1) - e[C.TS]).dt.total_seconds() / HOURS)[m]
