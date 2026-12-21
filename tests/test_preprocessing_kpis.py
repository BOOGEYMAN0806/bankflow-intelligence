import math

import numpy as np
import pandas as pd

from src import config as C
from src import kpis as K
from src.filters import CaseFilter, filter_cases, restrict
from src.preprocessing import view


def test_one_row_per_application_no_double_counting(tables):
    cases, offers = tables["cases"], tables["offers"]
    assert len(cases) == 4 == cases[C.CASE].nunique()
    assert len(offers) == 5  # C1 has two offers, but is still one application
    assert int(cases.loc[cases[C.CASE] == "C1", "n_offers"].iloc[0]) == 2


def test_outcomes_and_cycle_time(tables):
    c = tables["cases"].set_index(C.CASE)
    assert c.loc["C1", "outcome"] == "Approved"
    assert c.loc["C2", "outcome"] == "Cancelled"
    assert c.loc["C4", "outcome"] == "Denied"
    assert c.loc["C3", "outcome"] == C.OPEN_OUTCOME
    assert math.isclose(c.loc["C1", "cycle_time_days"], 152.01 / 24, rel_tol=1e-9)
    assert np.isnan(c.loc["C3", "cycle_time_days"])  # never imputed


def test_offer_status(tables):
    o = tables["offers"].set_index("offer_id")
    assert o.loc["Offer_1", "offer_status"] == "Cancelled"
    assert o.loc["Offer_2", "offer_status"] == "Accepted"
    assert o.loc["Offer_5", "offer_status"] == "Refused"
    assert o.loc["Offer_4", "offer_status"] == "Open"
    assert list(tables["offers"].query("case_id == 'C1'")["offer_seq"]) == [1, 2]


def test_workitem_processing_queue_suspended(tables):
    w = tables["workitems"].set_index([C.CASE, C.ACT, "instance"])
    comp = w.loc[("C1", "W_Complete application", 1)]
    assert math.isclose(comp["queue_h"], 2 - 0.02, abs_tol=1e-6)
    assert math.isclose(comp["processing_h"], 1.0, abs_tol=1e-6)
    v1 = w.loc[("C1", "W_Validate application", 1)]
    assert math.isclose(v1["processing_h"], 0.5, abs_tol=1e-6)  # start -> suspend; ate_abort after suspend adds nothing
    v2 = w.loc[("C1", "W_Validate application", 2)]
    assert math.isclose(v2["processing_h"], 1.0, abs_tol=1e-6)
    assert tables["diag"]["abort_of_suspended_items"] == 1


def test_headline_kpis(tables):
    k = K.headline_kpis(tables["cases"], tables["events"], tables["offers"])
    assert k["applications"] == 4 and k["closed_applications"] == 3 and k["open_applications"] == 1
    assert math.isclose(k["approval_rate"], 1 / 3)
    assert math.isclose(k["offers_per_case"], 5 / 4)


def test_safe_div_no_divide_by_zero():
    assert math.isnan(K.safe_div(1, 0))
    assert math.isnan(K.safe_div(1, None))
    assert K.safe_div(1, 4) == 0.25


def test_kpis_on_empty_selection(tables):
    empty = tables["cases"].iloc[0:0]
    k = K.headline_kpis(empty, tables["events"].iloc[0:0], tables["offers"].iloc[0:0])
    assert k["applications"] == 0 and math.isnan(k["approval_rate"]) and math.isnan(k["median_cycle_days"])


def test_filters(tables):
    cases = tables["cases"]
    sel = filter_cases(cases, CaseFilter(outcomes=("Approved", "Denied")))
    assert set(sel[C.CASE]) == {"C1", "C4"}
    ev = restrict(tables["events"], sel[C.CASE])
    assert set(ev[C.CASE]) == {"C1", "C4"}
    assert CaseFilter().is_empty()
    assert len(filter_cases(cases, CaseFilter(amount_min=20000))) == 0


def test_views(tables):
    ev = tables["events"]
    assert set(view(ev, "application")[C.ORIGIN]) == {"Application"}
    full = view(ev, "full")
    assert set(full[full[C.ORIGIN] == "Workflow"][C.LIFE]) == {"schedule"}


def test_throughput_counts(tables):
    tp = K.throughput(tables["cases"], "D")
    assert tp["arrivals"].sum() == 4 and tp["decisions"].sum() == 3
