"""Module 5 — process variant analysis.

A variant is the ordered sequence of activities of a case at a chosen abstraction
level (see ``preprocessing.view``).  Optionally, immediate repetitions can be collapsed
(A,A,B -> A,B) to group cases that differ only by repeated steps.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src import config as C

SEP = " → "


def case_sequences(view_events: pd.DataFrame, collapse_repeats: bool = False) -> pd.Series:
    e = view_events[[C.CASE, C.ACT]]
    if collapse_repeats:
        keep = ~((e[C.CASE] == e[C.CASE].shift()) & (e[C.ACT] == e[C.ACT].shift())).fillna(False).astype(bool)
        e = e[keep]
    return e.groupby(C.CASE, sort=False)[C.ACT].agg(tuple)


def variant_table(view_events: pd.DataFrame, cases: pd.DataFrame, collapse_repeats: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (variants, case_variant) tables."""
    seq = case_sequences(view_events, collapse_repeats)
    cv = seq.rename("sequence").reset_index()
    cv["variant"] = cv["sequence"].map(SEP.join)
    cv = cv.merge(cases[[C.CASE, "outcome", "is_closed", "cycle_time_days"]], on=C.CASE, how="left")
    cv["length"] = cv["sequence"].map(len)
    cv["repetitions"] = cv["sequence"].map(lambda s: len(s) - len(set(s)))
    n = len(cv)
    g = cv.groupby("variant", sort=False)
    v = pd.DataFrame({
        "cases": g.size(),
        "activities": g["length"].first(),
        "distinct_activities": g["sequence"].first().map(lambda s: len(set(s))),
        "repetitions": g["repetitions"].first(),
        "mean_cycle_days": g["cycle_time_days"].mean(),
        "median_cycle_days": g["cycle_time_days"].median(),
        "p90_cycle_days": g["cycle_time_days"].quantile(0.9),
        "closed_cases": g["is_closed"].sum(),
    })
    out = pd.crosstab(cv["variant"], cv["outcome"])
    out = out.div(out.sum(axis=1), axis=0).add_prefix("share_")
    v = v.join(out)
    v["pct_cases"] = v["cases"] / n if n else np.nan
    v = v.sort_values("cases", ascending=False)
    v["cum_pct_cases"] = v["pct_cases"].cumsum()
    v.insert(0, "variant_rank", np.arange(1, len(v) + 1))
    v = v.reset_index()
    rank = dict(zip(v["variant"], v["variant_rank"]))
    cv["variant_rank"] = cv["variant"].map(rank)
    return v, cv


def variant_coverage(variants: pd.DataFrame, targets=(0.5, 0.8, 0.9)) -> dict:
    """How many variants are needed to cover x% of cases (a standard complexity indicator)."""
    out = {}
    for t in targets:
        idx = np.searchsorted(variants["cum_pct_cases"].to_numpy(), t - 1e-12)
        out[f"variants_for_{int(t*100)}pct"] = int(min(idx + 1, len(variants)))
    out["singleton_variants"] = int((variants["cases"] == 1).sum())
    out["total_variants"] = int(len(variants))
    return out


def significant_variants(variants: pd.DataFrame, overall_median: float, min_share: float = 0.01) -> pd.DataFrame:
    """Flag operationally significant variants: frequent (>= min_share) and/or slow vs overall median."""
    v = variants.copy()
    v["frequent"] = v["pct_cases"] >= min_share
    v["slow"] = v["median_cycle_days"] > overall_median * 1.25
    v["significance"] = np.select(
        [v["frequent"] & v["slow"], v["frequent"], v["slow"] & (v["cases"] >= 20)],
        ["High volume & slow", "High volume", "Low volume & slow"], default="Long tail")
    return v


def short_label(variant: str, max_len: int = 90) -> str:
    from src.visuals import short

    s = " → ".join(short(x) for x in variant.split(SEP))
    return s if len(s) <= max_len else s[: max_len - 1] + "…"
