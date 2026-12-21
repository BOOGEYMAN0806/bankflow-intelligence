"""Checks on the real processed dataset. Skipped automatically if the pipeline has not been run."""
import json

import pandas as pd
import pytest

from src import config as C

P = C.PROCESSED_DIR
pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not (P / "cases.parquet").exists(), reason="processed data not available")]


@pytest.fixture(scope="module")
def real():
    return {t: pd.read_parquet(P / f"{t}.parquet") for t in ("cases", "offers")} | \
        {"dq": json.loads((P / "data_quality.json").read_text())}


def test_no_double_counting_of_applications(real):
    cases, offers = real["cases"], real["offers"]
    assert cases[C.CASE].is_unique
    assert offers["offer_id"].is_unique
    assert cases["n_offers"].sum() == len(offers)


def test_event_accounting(real):
    dq = real["dq"]
    assert dq["original_events"] - dq["retained_events"] == sum(dq["excluded_events"].values())


def test_outcome_consistency(real):
    c = real["cases"]
    assert (c["is_closed"] == c["outcome_ts"].notna()).all()
    assert (c.loc[c["is_closed"], "cycle_time_days"] >= 0).all()
    assert c.loc[~c["is_closed"], "cycle_time_days"].isna().all()
