"""Case-level filtering shared by all dashboard pages.

Filters are always applied at application (case) level, then propagated to
events / offers / work items by case id — so an application is either fully in
or fully out of the selection (no partial traces, no double counting).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from src import config as C


@dataclass(frozen=True)
class CaseFilter:
    start_date_from: pd.Timestamp | None = None
    start_date_to: pd.Timestamp | None = None
    application_types: tuple[str, ...] = field(default_factory=tuple)
    loan_goals: tuple[str, ...] = field(default_factory=tuple)
    outcomes: tuple[str, ...] = field(default_factory=tuple)
    amount_min: float | None = None
    amount_max: float | None = None

    def is_empty(self) -> bool:
        return self == CaseFilter()

    def describe(self) -> str:
        parts = []
        if self.start_date_from is not None or self.start_date_to is not None:
            parts.append(f"Started {self.start_date_from:%Y-%m-%d} to {self.start_date_to:%Y-%m-%d}")
        for name, val in (("Type", self.application_types), ("Goal", self.loan_goals), ("Outcome", self.outcomes)):
            if val:
                parts.append(f"{name}: {', '.join(map(str, val))}")
        if self.amount_min is not None or self.amount_max is not None:
            lo = f"€{self.amount_min:,.0f}" if self.amount_min is not None else "€0"
            hi = f"€{self.amount_max:,.0f}" if self.amount_max is not None else "max"
            parts.append(f"Amount {lo}–{hi}")
        return "; ".join(parts) if parts else "No filters (all applications)"


def filter_cases(cases: pd.DataFrame, f: CaseFilter) -> pd.DataFrame:
    m = pd.Series(True, index=cases.index)
    if f.start_date_from is not None:
        m &= cases["start_date"] >= pd.Timestamp(f.start_date_from)
    if f.start_date_to is not None:
        m &= cases["start_date"] <= pd.Timestamp(f.start_date_to)
    if f.application_types:
        m &= cases["application_type"].isin(f.application_types)
    if f.loan_goals:
        m &= cases["loan_goal"].isin(f.loan_goals)
    if f.outcomes:
        m &= cases["outcome"].isin(f.outcomes)
    if f.amount_min is not None:
        m &= cases["requested_amount"] >= f.amount_min
    if f.amount_max is not None:
        m &= cases["requested_amount"] <= f.amount_max
    return cases[m]


def restrict(df: pd.DataFrame, case_ids) -> pd.DataFrame:
    """Keep rows of any case-keyed table whose case is in ``case_ids``."""
    if df is None or df.empty:
        return df
    return df[df[C.CASE].isin(case_ids)]
