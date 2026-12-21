"""Module 1b — data validation and data-quality reporting.

Principles
----------
* Nothing is deleted silently.  Every exclusion is counted and described in the
  ``DataQualityReport.decisions`` list.
* Only *exact* duplicate events and events with unusable core fields (no case,
  activity or timestamp) are excluded.  All other findings (e.g. incomplete
  cases) are flagged, not removed.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime

import pandas as pd

from src import config as C

DUPLICATE_KEY = [C.CASE, C.ACT, C.LIFE, C.TS, C.RES]


@dataclass
class DataQualityReport:
    source: str
    original_events: int
    retained_events: int
    original_cases: int
    retained_cases: int
    unique_activities: int
    unique_resources: int
    first_timestamp: str | None
    last_timestamp: str | None
    missing_values: dict[str, int]
    missing_core_fields: int
    duplicate_events: int
    invalid_timestamps: int
    future_timestamps: int
    out_of_order_events: int
    cases_without_start_activity: int
    incomplete_cases: int
    excluded_events: dict[str, int]
    decisions: list[str] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, default=str)

    def summary_table(self) -> pd.DataFrame:
        rows = [
            ("Original event count", self.original_events),
            ("Retained event count", self.retained_events),
            ("Original case count", self.original_cases),
            ("Retained case count", self.retained_cases),
            ("Unique activities", self.unique_activities),
            ("Unique resources", self.unique_resources),
            ("Events with missing core fields (case/activity/timestamp)", self.missing_core_fields),
            ("Exact duplicate events", self.duplicate_events),
            ("Invalid (unparseable) timestamps", self.invalid_timestamps),
            ("Timestamps after extraction date / in the future", self.future_timestamps),
            ("Events out of chronological order within case (source order)", self.out_of_order_events),
            ("Cases not starting with the start activity", self.cases_without_start_activity),
            ("Incomplete cases (no recorded outcome)", self.incomplete_cases),
            ("Total excluded events", sum(self.excluded_events.values())),
        ]
        return pd.DataFrame(rows, columns=["Check", "Value"])


def validate(events: pd.DataFrame, source: str = "", extraction_end: pd.Timestamp | None = None
             ) -> tuple[pd.DataFrame, DataQualityReport]:
    """Validate standardised events and return (clean_events, report).

    ``clean_events`` is sorted chronologically within each case (stable sort on the
    original row order, so simultaneous events keep their recorded order) and carries
    an ``event_index`` per case.
    """
    df = events.copy()
    original_events = len(df)
    original_cases = df[C.CASE].nunique(dropna=True)
    decisions: list[str] = []
    excluded: dict[str, int] = {}

    missing = {c: int(df[c].isna().sum()) for c in df.columns}

    # 1. Core fields
    core_missing = df[C.CASE].isna() | df[C.ACT].isna() | (df[C.ACT].str.strip() == "")
    invalid_ts = df[C.TS].isna()
    n_core = int(core_missing.sum())
    n_ts = int(invalid_ts.sum())
    if n_core:
        excluded["missing case id or activity"] = n_core
        decisions.append(f"Excluded {n_core:,} events lacking a case identifier or activity name (cannot be placed in a trace).")
    if n_ts:
        excluded["invalid timestamp"] = int((invalid_ts & ~core_missing).sum())
        decisions.append(f"Excluded {excluded['invalid timestamp']:,} events with unparseable timestamps (ordering impossible).")
    df = df[~core_missing & ~invalid_ts]

    # 2. Future timestamps (flag only)
    now = pd.Timestamp.now(tz="UTC")
    ref = extraction_end if extraction_end is not None else now
    n_future = int((df[C.TS] > ref).sum())
    if n_future:
        decisions.append(f"Flagged {n_future:,} events later than the reference date {ref} (retained, reviewed manually).")

    # 3. Exact duplicates
    key = [c for c in DUPLICATE_KEY if c in df.columns]
    dup_mask = df.duplicated(subset=key, keep="first")
    n_dup = int(dup_mask.sum())
    if n_dup:
        excluded["exact duplicate"] = n_dup
        decisions.append(f"Excluded {n_dup:,} exact duplicate events (same {', '.join(key)}); first occurrence kept.")
    else:
        decisions.append(f"No exact duplicate events found on key ({', '.join(key)}).")
    df = df[~dup_mask]

    # 4. Ordering within case (as recorded in source)
    src_order = df.sort_values([C.CASE, "source_row"]) if "source_row" in df else df
    out_of_order = int((src_order.groupby(C.CASE, sort=False)[C.TS].diff().dt.total_seconds() < 0).sum())
    if out_of_order:
        decisions.append(f"{out_of_order:,} events were recorded out of chronological order; events were re-sorted by timestamp within case (stable).")
    else:
        decisions.append("Events were already in chronological order within every case; stable sort applied for safety.")
    sort_cols = [C.CASE, C.TS] + (["source_row"] if "source_row" in df else [])
    df = df.sort_values(sort_cols, kind="mergesort").reset_index(drop=True)
    df["event_index"] = df.groupby(C.CASE, sort=False).cumcount()

    # 5. Case-level checks (flag only)
    first_act = df.groupby(C.CASE, sort=False)[C.ACT].first()
    no_start = int((first_act != C.START_ACTIVITY).sum())
    has_outcome = df[df[C.ACT].isin(C.OUTCOME_ACTIVITIES.keys())][C.CASE].unique()
    n_incomplete = int(df[C.CASE].nunique() - len(has_outcome))
    decisions.append(
        f"{n_incomplete:,} cases have no outcome event (A_Pending/A_Denied/A_Cancelled) by the end of the extraction "
        "window. They are RETAINED and labelled 'Open'; they are excluded only from cycle-time statistics that require an end point."
    )
    if no_start:
        decisions.append(f"{no_start:,} cases do not begin with '{C.START_ACTIVITY}' (retained, flagged).")

    report = DataQualityReport(
        source=source,
        original_events=original_events,
        retained_events=len(df),
        original_cases=int(original_cases),
        retained_cases=int(df[C.CASE].nunique()),
        unique_activities=int(df[C.ACT].nunique()),
        unique_resources=int(df[C.RES].nunique()) if C.RES in df else 0,
        first_timestamp=str(df[C.TS].min()) if len(df) else None,
        last_timestamp=str(df[C.TS].max()) if len(df) else None,
        missing_values=missing,
        missing_core_fields=n_core,
        duplicate_events=n_dup,
        invalid_timestamps=n_ts,
        future_timestamps=n_future,
        out_of_order_events=out_of_order,
        cases_without_start_activity=no_start,
        incomplete_cases=n_incomplete,
        excluded_events=excluded,
        decisions=decisions,
    )
    return df, report


def missing_value_table(report: DataQualityReport, total: int | None = None) -> pd.DataFrame:
    total = total or report.original_events
    t = pd.DataFrame({"column": list(report.missing_values), "missing": list(report.missing_values.values())})
    t["missing_pct"] = (t["missing"] / total * 100).round(2) if total else 0.0
    t["interpretation"] = t["column"].map(_missing_interpretation).fillna("")
    return t.sort_values("missing", ascending=False).reset_index(drop=True)


def _missing_interpretation(col: str) -> str | None:
    offer_attrs = {"first_withdrawal_amount", "number_of_terms", "offer_accepted_flag", "monthly_cost",
                   "offer_selected_flag", "credit_score", "offered_amount"}
    if col in offer_attrs:
        return "Structural: recorded only on 'O_Create Offer' events (not a data-quality defect)."
    if col == C.OFFER:
        return "Structural: offer id exists only on offer-related events."
    return None
