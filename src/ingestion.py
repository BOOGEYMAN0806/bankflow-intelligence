"""Module 1a — event-log ingestion.

Reads XES, compressed XES (.xes.gz) and CSV event logs and maps them onto the
standardised internal schema defined in :mod:`src.config`.  The source file is
only ever read, never modified.
"""
from __future__ import annotations

import hashlib
import logging
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from src import config as C

log = logging.getLogger(__name__)


@dataclass
class IngestionResult:
    events: pd.DataFrame                       # standardised events
    column_mapping: dict[str, str]             # internal name -> source column
    unmapped_columns: list[str]                # source columns not used
    source_path: str
    source_rows: int
    notes: list[str] = field(default_factory=list)


def file_md5(path: str | Path, chunk: int = 1 << 20) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def read_raw_log(path: str | Path) -> pd.DataFrame:
    """Read a raw event log into a pandas DataFrame without altering its content."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Event log not found: {path}")
    name = path.name.lower()
    if name.endswith(".xes") or name.endswith(".xes.gz"):
        from src.pm4py_setup import ensure  # imported lazily: heavy import
        pm4py = ensure()

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            df = pm4py.read_xes(str(path), return_legacy_log_object=False, show_progress_bar=False)
        return df
    if name.endswith(".csv") or name.endswith(".csv.gz"):
        return pd.read_csv(path, low_memory=False)
    if name.endswith(".parquet"):
        return pd.read_parquet(path)
    raise ValueError(f"Unsupported event-log format: {path.name} (expected .xes, .xes.gz, .csv or .parquet)")


def detect_columns(columns: list[str]) -> dict[str, str]:
    """Return mapping internal_name -> source column using the candidate lists."""
    mapping: dict[str, str] = {}
    cols = list(columns)
    for internal, candidates in C.COLUMN_CANDIDATES.items():
        for cand in candidates:
            if cand in cols:
                mapping[internal] = cand
                break
    return mapping


def _to_bool(series: pd.Series) -> pd.Series:
    """Convert true/false-like values to pandas nullable boolean (missing stays missing)."""
    if series.dtype == bool:
        return series.astype("boolean")
    m = {"true": True, "false": False, "1": True, "0": False}
    return series.map(lambda v: m.get(str(v).strip().lower()) if pd.notna(v) else pd.NA).astype("boolean")


def standardize(raw: pd.DataFrame, mapping: dict[str, str] | None = None) -> tuple[pd.DataFrame, dict[str, str], list[str]]:
    """Map a raw log onto the internal schema.

    * Required columns (case, activity, timestamp) must be found, otherwise a ValueError is raised.
    * Timestamps are parsed to timezone-aware UTC; unparseable values become NaT and are
      *reported* by validation — never silently dropped here.
    * ``source_row`` preserves the original row position for traceability.
    """
    mapping = dict(mapping) if mapping else detect_columns(list(raw.columns))
    missing = [c for c in C.REQUIRED_COLUMNS if c not in mapping]
    if missing:
        raise ValueError(f"Required columns not found: {missing}. Available: {list(raw.columns)}")

    out = pd.DataFrame(index=raw.index)
    for internal, src in mapping.items():
        out[internal] = raw[src]

    out[C.CASE] = out[C.CASE].astype("string")
    out[C.ACT] = out[C.ACT].astype("string")
    out[C.TS] = pd.to_datetime(out[C.TS], errors="coerce", utc=True)
    for col in (C.LIFE, C.RES, C.ORIGIN, C.EVENT_ID, "action", "offer_ref", "loan_goal", "application_type"):
        if col in out:
            out[col] = out[col].astype("string")
    if C.LIFE not in out:
        out[C.LIFE] = pd.Series("complete", index=out.index, dtype="string")
    if C.ORIGIN not in out:
        # Derive origin from BPI-style activity prefixes when absent
        prefix = out[C.ACT].str[:2]
        out[C.ORIGIN] = prefix.map({"A_": "Application", "O_": "Offer", "W_": "Workflow"}).fillna("Unknown").astype("string")
    for col in ("offer_accepted_flag", "offer_selected_flag"):
        if col in out:
            out[col] = _to_bool(out[col])
    for col in ("requested_amount", "first_withdrawal_amount", "number_of_terms", "monthly_cost",
                "credit_score", "offered_amount"):
        if col in out:
            out[col] = pd.to_numeric(out[col], errors="coerce")

    # Offer identifier: O_Create Offer carries the id in EventID; later offer events in OfferID.
    offer_id = pd.Series(pd.NA, index=out.index, dtype="string")
    if "offer_ref" in out:
        offer_id = out["offer_ref"].copy()
    if C.EVENT_ID in out:
        is_create = (out[C.ACT] == C.OFFER_CREATE_ACTIVITY) & out[C.EVENT_ID].str.startswith("Offer_", na=False)
        offer_id = offer_id.mask(is_create, out[C.EVENT_ID])
    out[C.OFFER] = offer_id
    out = out.drop(columns=[c for c in ["offer_ref"] if c in out])

    out.insert(0, "source_row", range(len(out)))
    unmapped = [c for c in raw.columns if c not in mapping.values()]
    return out.reset_index(drop=True), mapping, unmapped


def ingest(path: str | Path, mapping: dict[str, str] | None = None) -> IngestionResult:
    raw = read_raw_log(path)
    events, used, unmapped = standardize(raw, mapping)
    notes = [f"Read {len(raw):,} rows and {raw.shape[1]} columns from {Path(path).name}."]
    if unmapped:
        notes.append(f"Unmapped source columns retained only in raw file: {unmapped}")
    return IngestionResult(events=events, column_mapping=used, unmapped_columns=unmapped,
                           source_path=str(path), source_rows=len(raw), notes=notes)
