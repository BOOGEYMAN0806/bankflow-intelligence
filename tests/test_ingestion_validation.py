import numpy as np
import pandas as pd
import pytest

from src import config as C
from src.ingestion import detect_columns, ingest, standardize
from src.validation import validate


def test_column_detection(raw_log):
    m = detect_columns(list(raw_log.columns))
    assert m[C.CASE] == "case:concept:name" and m[C.ACT] == "concept:name" and m[C.TS] == "time:timestamp"


def test_missing_required_column_raises(raw_log):
    with pytest.raises(ValueError):
        standardize(raw_log.drop(columns=["time:timestamp"]))


def test_csv_roundtrip(tmp_path, raw_log):
    p = tmp_path / "log.csv"
    raw_log.to_csv(p, index=False)
    res = ingest(p)
    assert len(res.events) == len(raw_log)
    assert str(res.events[C.TS].dt.tz) == "UTC"


def test_unsupported_format(tmp_path):
    p = tmp_path / "log.txt"
    p.write_text("x")
    with pytest.raises(ValueError):
        ingest(p)


def test_offer_id_from_create_event(tables):
    ev = tables["events"]
    create = ev[ev[C.ACT] == "O_Create Offer"]
    assert create[C.OFFER].notna().all()
    assert set(create[C.OFFER]) == {"Offer_1", "Offer_2", "Offer_3", "Offer_4", "Offer_5"}


def test_duplicate_detected_and_reported(tables, raw_log):
    rep = tables["report"]
    assert rep.duplicate_events == 1
    assert rep.retained_events == len(raw_log) - 1
    assert rep.excluded_events == {"exact duplicate": 1}
    assert any("duplicate" in d for d in rep.decisions)


def test_invalid_timestamps_reported_not_silently_dropped(raw_log):
    raw = raw_log.copy()
    raw["time:timestamp"] = raw["time:timestamp"].astype(str)
    raw.loc[0, "time:timestamp"] = "not a date"
    std, _, _ = standardize(raw)
    events, rep = validate(std)
    assert rep.invalid_timestamps == 1
    assert rep.excluded_events["invalid timestamp"] == 1
    assert rep.original_events - rep.retained_events == sum(rep.excluded_events.values())


def test_out_of_order_events_are_resorted(raw_log):
    raw = raw_log.sample(frac=1.0, random_state=1)  # shuffle source order
    std, _, _ = standardize(raw)
    events, rep = validate(std)
    assert rep.out_of_order_events > 0
    d = events.groupby(C.CASE)[C.TS].diff().dt.total_seconds()
    assert (d.dropna() >= 0).all()
    assert (events.groupby(C.CASE)["event_index"].apply(lambda s: list(s) == list(range(len(s))))).all()


def test_incomplete_cases_flagged(tables):
    assert tables["report"].incomplete_cases == 1  # C3


def test_missing_values_counted(tables):
    mv = tables["report"].missing_values
    assert mv["offered_amount"] > 0  # structural: only on O_Create Offer
    assert mv[C.CASE] == 0
