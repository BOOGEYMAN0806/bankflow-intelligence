"""Headline KPI calculations (always computed from the currently selected cases)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config as C


def safe_div(num: float, den: float) -> float:
    """Division that returns NaN (not 0, not an error) when the denominator is 0 or missing."""
    try:
        if den is None or den == 0 or pd.isna(den):
            return float("nan")
        return float(num) / float(den)
    except (TypeError, ValueError):
        return float("nan")


def quantile(s: pd.Series, q: float) -> float:
    s = pd.Series(s).dropna()
    return float(s.quantile(q)) if len(s) else float("nan")


def headline_kpis(cases: pd.DataFrame, events: pd.DataFrame, offers: pd.DataFrame | None = None) -> dict:
    closed = cases[cases["is_closed"]]
    ct = closed["cycle_time_days"]
    out = {
        "applications": int(len(cases)),
        "events": int(len(events)),
        "offers": int(len(offers)) if offers is not None else None,
        "closed_applications": int(len(closed)),
        "open_applications": int((~cases["is_closed"]).sum()),
        "approved": int((cases["outcome"] == "Approved").sum()),
        "denied": int((cases["outcome"] == "Denied").sum()),
        "cancelled": int((cases["outcome"] == "Cancelled").sum()),
        "mean_cycle_days": float(ct.mean()) if len(ct) else float("nan"),
        "median_cycle_days": quantile(ct, 0.5),
        "p90_cycle_days": quantile(ct, 0.9),
        "events_per_case": safe_div(len(events), len(cases)),
        "offers_per_case": safe_div(len(offers), len(cases)) if offers is not None else float("nan"),
    }
    out["approval_rate"] = safe_div(out["approved"], out["closed_applications"])
    out["cancellation_rate"] = safe_div(out["cancelled"], out["closed_applications"])
    out["denial_rate"] = safe_div(out["denied"], out["closed_applications"])
    return out


def outcome_distribution(cases: pd.DataFrame) -> pd.DataFrame:
    t = cases["outcome"].value_counts().rename_axis("outcome").reset_index(name="applications")
    t["share"] = t["applications"] / t["applications"].sum() if len(t) else []
    return t


def throughput(cases: pd.DataFrame, freq: str = "W") -> pd.DataFrame:
    """Arrivals (new applications) and decisions (closed applications) per period."""
    arr = cases.set_index(cases["start_ts"].dt.tz_convert(None))["case_id"].resample(freq).count().rename("arrivals")
    closed = cases[cases["is_closed"]]
    dec = closed.set_index(closed["outcome_ts"].dt.tz_convert(None))["case_id"].resample(freq).count().rename("decisions")
    t = pd.concat([arr, dec], axis=1).fillna(0).astype(int)
    t["wip_change"] = t["arrivals"] - t["decisions"]
    t.index.name = "period"
    return t.reset_index()


def cycle_time_by(cases: pd.DataFrame, by: str) -> pd.DataFrame:
    closed = cases[cases["is_closed"]]
    g = closed.groupby(by, observed=True)["cycle_time_days"]
    t = pd.DataFrame({
        "applications": g.size(),
        "mean_days": g.mean(),
        "median_days": g.median(),
        "p90_days": g.quantile(0.9),
    }).reset_index()
    return t.sort_values("applications", ascending=False)


def monthly_kpis(cases: pd.DataFrame) -> pd.DataFrame:
    g = cases.groupby("start_month")
    t = pd.DataFrame({
        "applications": g.size(),
        "approval_rate": g.apply(lambda d: safe_div((d["outcome"] == "Approved").sum(), d["is_closed"].sum())),
        "median_cycle_days": g["cycle_time_days"].median(),
        "p90_cycle_days": g["cycle_time_days"].quantile(0.9),
        "open_share": g["is_closed"].apply(lambda s: 1 - s.mean()),
    }).reset_index()
    return t
