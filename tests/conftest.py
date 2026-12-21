"""Synthetic BPI-2017-shaped event log used by all tests (no dependency on the real dataset).

Case C1: approved after one incomplete-file loop, two offers (one cancelled, one accepted).
Case C2: cancelled after the customer did not return the offer.
Case C3: still open at extraction (no outcome).
Case C4: denied after validation; contains one exact duplicate event.
"""
from __future__ import annotations

import pandas as pd
import pytest

from src.ingestion import standardize
from src.preprocessing import build_cases, build_offers, build_workitems
from src.validation import validate

T0 = pd.Timestamp("2016-03-01 09:00", tz="UTC")


def ev(case, act, hours, life="complete", res="User_2", eid=None, offer=None, origin=None, **attrs):
    o = origin or {"A_": "Application", "O_": "Offer", "W_": "Workflow"}[act[:2]]
    row = {"case:concept:name": case, "concept:name": act, "time:timestamp": T0 + pd.Timedelta(hours=hours),
           "lifecycle:transition": life, "org:resource": res, "EventOrigin": o,
           "EventID": eid or f"{case}_{act}_{hours}_{life}", "Action": "x", "OfferID": offer,
           "case:LoanGoal": "Car", "case:ApplicationType": "New credit", "case:RequestedAmount": 10000.0}
    row.update(attrs)
    return row


def _rows():
    r = []
    # C1 — approved, incomplete loop, two offers
    r += [ev("C1", "A_Create Application", 0, res="User_1"), ev("C1", "A_Submitted", 0.01, res="User_1"),
          ev("C1", "W_Complete application", 0.02, "schedule"), ev("C1", "A_Concept", 0.03),
          ev("C1", "W_Complete application", 2, "start"), ev("C1", "W_Complete application", 3, "complete"),
          ev("C1", "A_Accepted", 3.1),
          ev("C1", "O_Create Offer", 3.2, eid="Offer_1", OfferedAmount=10000.0, CreditScore=0.0),
          ev("C1", "O_Created", 3.21, offer="Offer_1"), ev("C1", "O_Sent (mail and online)", 3.22, offer="Offer_1"),
          ev("C1", "O_Cancelled", 4, offer="Offer_1"),
          ev("C1", "O_Create Offer", 4.1, eid="Offer_2", OfferedAmount=9000.0, CreditScore=900.0),
          ev("C1", "O_Created", 4.11, offer="Offer_2"), ev("C1", "O_Sent (mail and online)", 4.12, offer="Offer_2"),
          ev("C1", "A_Complete", 4.2),
          ev("C1", "A_Validating", 100), ev("C1", "O_Returned", 100.01, offer="Offer_2"),
          ev("C1", "W_Validate application", 100.02, "schedule"), ev("C1", "W_Validate application", 100.03, "start"),
          ev("C1", "W_Validate application", 100.53, "suspend"),
          ev("C1", "A_Incomplete", 101), ev("C1", "W_Validate application", 101.01, "ate_abort"),
          ev("C1", "A_Validating", 150), ev("C1", "W_Validate application", 150.01, "schedule"),
          ev("C1", "W_Validate application", 150.02, "start"), ev("C1", "W_Validate application", 151.02, "complete"),
          ev("C1", "O_Accepted", 152, offer="Offer_2"), ev("C1", "A_Pending", 152.01)]
    # C2 — cancelled, no return
    r += [ev("C2", "A_Create Application", 10, res="User_1"), ev("C2", "A_Concept", 10.1), ev("C2", "A_Accepted", 12),
          ev("C2", "O_Create Offer", 12.1, eid="Offer_3", OfferedAmount=5000.0, CreditScore=0.0),
          ev("C2", "O_Created", 12.11, offer="Offer_3"), ev("C2", "O_Sent (online only)", 12.12, offer="Offer_3"),
          ev("C2", "A_Complete", 12.2), ev("C2", "A_Cancelled", 12.2 + 24 * 30), ev("C2", "O_Cancelled", 12.21 + 24 * 30, offer="Offer_3")]
    # C3 — open
    r += [ev("C3", "A_Create Application", 20, res="User_1"), ev("C3", "A_Concept", 21), ev("C3", "A_Accepted", 22),
          ev("C3", "O_Create Offer", 22.1, eid="Offer_4", OfferedAmount=7000.0, CreditScore=0.0),
          ev("C3", "O_Created", 22.11, offer="Offer_4"), ev("C3", "A_Complete", 22.2)]
    # C4 — denied, with one exact duplicate
    r += [ev("C4", "A_Create Application", 30, res="User_1"), ev("C4", "A_Concept", 31), ev("C4", "A_Accepted", 32),
          ev("C4", "O_Create Offer", 32.1, eid="Offer_5", OfferedAmount=3000.0, CreditScore=0.0),
          ev("C4", "O_Created", 32.11, offer="Offer_5"), ev("C4", "A_Complete", 32.2), ev("C4", "A_Validating", 60),
          ev("C4", "A_Denied", 61), ev("C4", "O_Refused", 61.01, offer="Offer_5")]
    dup = ev("C4", "A_Concept", 31)
    dup["EventID"] = "dup_copy"
    r.append(dup)
    return r


@pytest.fixture()
def raw_log() -> pd.DataFrame:
    return pd.DataFrame(_rows())


@pytest.fixture()
def tables(raw_log):
    std, mapping, _ = standardize(raw_log)
    events, report = validate(std, source="synthetic", extraction_end=T0 + pd.Timedelta(days=60))
    cases = build_cases(events)
    offers = build_offers(events)
    segments, workitems, diag = build_workitems(events)
    return {"events": events, "report": report, "cases": cases, "offers": offers, "segments": segments,
            "workitems": workitems, "diag": diag, "mapping": mapping}
