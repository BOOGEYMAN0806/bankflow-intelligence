"""Headless UI test harness: runs every dashboard page through Streamlit's AppTest under many filter
scenarios and exercises the interactive controls. Used by tests/test_ui_pages.py and runnable directly
for the full matrix:

    python -m tests.ui_harness                 # all datasets, all scenarios
    python -m tests.ui_harness --dataset sample --quick
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
import traceback
from pathlib import Path

from streamlit import config as st_config
from streamlit.testing.v1 import AppTest

# The deployed config hides tracebacks from visitors; the harness needs them to report the cause of a failure.
st_config.set_option("client.showErrorDetails", True)

ROOT = Path(__file__).resolve().parents[1]
PAGES = ["Home.py"] + sorted(str(p.relative_to(ROOT)) for p in (ROOT / "pages").glob("*.py"))
DATASETS = {"full": "Full dataset (BPI Challenge 2017)", "sample": "Development sample"}

# name -> session_state presets for the sidebar filters
SCENARIOS = {
    "all": {},
    "denied_only": {"f_outcomes": ["Denied"]},
    "limit_raise_approved": {"f_types": ["Limit raise"], "f_outcomes": ["Approved"]},
    "open_only": {"f_outcomes": ["Open (no outcome by extraction)"]},
    "jan_feb": {"f_dates": (dt.date(2016, 1, 1), dt.date(2016, 2, 29))},
    "one_week": {"f_dates": (dt.date(2016, 6, 1), dt.date(2016, 6, 7))},
    "one_day": {"f_dates": (dt.date(2016, 12, 30), dt.date(2016, 12, 31))},
    "few_cases": "FEW",  # resolved per dataset: the 3 largest requested amounts
    "empty": {"f_outcomes": ["Open (no outcome by extraction)"], "f_dates": (dt.date(2016, 1, 1), dt.date(2016, 1, 2))},
}


NO_DATA = "No applications match the selected filters."


def resolve(dataset: str, scenario: str) -> dict:
    preset = SCENARIOS[scenario]
    if preset == "FEW":
        import pandas as pd
        src = "processed" if dataset == "full" else "sample"
        amt = pd.read_parquet(ROOT / "data" / src / "cases.parquet", columns=["requested_amount"])["requested_amount"]
        hi = float(amt.max())
        lo = float(amt.nlargest(3).min())
        return {"f_amt": (lo, hi)}
    return preset


def notices(at: AppTest) -> list[str]:
    return [f"warning: {w.value}" for w in at.warning] + [f"info: {i.value}" for i in at.info]


def problems(at: AppTest, allowed: tuple[str, ...] = ()) -> list[str]:
    out = [f"EXCEPTION: {e.message}\n{''.join(e.stack_trace) if e.stack_trace else ''}"[:2500] for e in at.exception]
    out += [f"ERROR: {e.value}" for e in at.error if not any(a in e.value for a in allowed)]
    return out


def run_page(page: str, dataset: str, preset: dict, timeout: int = 600, actions=None) -> tuple[list[str], float, AppTest]:
    at = AppTest.from_file(str(ROOT / page), default_timeout=timeout)
    at.session_state["source_name"] = DATASETS[dataset]
    for k, v in preset.items():
        at.session_state[k] = v
    t0 = time.time()
    at.run()
    probs = problems(at)
    stopped = any(NO_DATA in w.value or "the simulation needs at least" in w.value
                  or "Too few applications in the selection" in w.value for w in at.warning)
    if not probs and actions and not stopped:
        for item in actions:
            label, act = item[0], item[1]
            allowed = item[2] if len(item) > 2 else ()
            try:
                act(at)
                at.run()
            except Exception as e:  # harness-level failure (widget missing, etc.)
                probs.append(f"ACTION '{label}' failed: {e!r}")
                break
            p = problems(at, allowed)
            if p:
                probs += [f"after '{label}': {x}" for x in p]
                break
    return probs, time.time() - t0, at


# ---------------------------------------------------------------------------
# Interaction scripts per page (label, callable(at))
# ---------------------------------------------------------------------------
def _by_label(coll, label):
    for w in coll:
        if w.label == label:
            return w
    raise LookupError(f"widget '{label}' not found")


INTERACTIONS = {
    "Home.py": [],
    "pages/1_Executive_Overview.py": [
        ("compare by loan goal", lambda at: _by_label(at.radio, "Compare by").set_value("loan_goal")),
    ],
    "pages/2_Process_Discovery.py": [
        ("level application_offer", lambda at: _by_label(at.selectbox, "Abstraction level").set_value("application_offer")),
        ("level application", lambda at: _by_label(at.selectbox, "Abstraction level").set_value("application")),
        ("level full", lambda at: _by_label(at.selectbox, "Abstraction level").set_value("full")),
        ("min activities/paths", lambda at: (_by_label(at.slider, "Activities shown (%)").set_value(10),
                                             _by_label(at.slider, "Paths shown (%)").set_value(5))),
        ("colour by time", lambda at: _by_label(at.radio, "Colour edges by").set_value("median_h")),
        ("IM offer level, noise 0", lambda at: (_by_label(at.selectbox, "Level for Inductive Miner").set_value("application_offer"),
                                               _by_label(at.slider, "Noise threshold").set_value(0.0))),
        ("IM noise max", lambda at: _by_label(at.slider, "Noise threshold").set_value(0.5)),
    ],
    "pages/3_Bottleneck_Analysis.py": [
        ("level application", lambda at: _by_label(at.selectbox, "Abstraction level").set_value("application")),
        ("level full", lambda at: _by_label(at.selectbox, "Abstraction level").set_value("full")),
        ("min freq huge", lambda at: _by_label(at.number_input, "Minimum transition frequency").set_value(10000)),
        ("min freq 1", lambda at: _by_label(at.number_input, "Minimum transition frequency").set_value(1)),
    ],
    "pages/4_Rework_Analysis.py": [
        ("inspect last case", lambda at: at.selectbox[-1].set_value(at.selectbox[-1].options[-1])),
    ],
    "pages/5_Variant_Analysis.py": [
        ("collapse repetitions", lambda at: at.checkbox[0].check()),
        ("show 50", lambda at: _by_label(at.slider, "Variants shown").set_value(50)),
        ("level full", lambda at: _by_label(at.selectbox, "Abstraction level").set_value("full")),
        ("level application", lambda at: _by_label(at.selectbox, "Abstraction level").set_value("application")),
        ("last variant", lambda at: _by_label(at.number_input, "Show variant #").set_value(_by_label(at.number_input, "Show variant #").max)),
    ],
    "pages/6_Conformance_Checking.py": [
        ("model v1.0", lambda at: _by_label(at.selectbox, "Reference model").set_value(_by_label(at.selectbox, "Reference model").options[0])),
        ("custom tree (valid)", lambda at: (_by_label(at.selectbox, "Reference model").set_value("Custom (edit below)"),
                                            at.text_area[0].set_value("->( 'A_Create Application', 'A_Submitted' )"))),
        ("custom tree (invalid)", lambda at: at.text_area[0].set_value("->( 'A_Create Application', "), ("could not be parsed",)),
        ("custom tree (unknown activity)", lambda at: at.text_area[0].set_value("->( 'Nonexistent step' )")),
        ("custom tree (empty)", lambda at: at.text_area[0].set_value(""), ("could not be parsed", "empty", "Enter")),
    ],
    "pages/7_What_If_Simulation.py": [
        ("capacity 0.5x", lambda at: _by_label(at.slider, "Staff capacity (× baseline)").set_value(0.5)),
        ("no incomplete files", lambda at: _by_label(at.slider, "Probability of incomplete file (× baseline)").set_value(0.0)),
        ("full straight-through", lambda at: _by_label(at.slider, "Straight-through validation share").set_value(1.0)),
        ("processing 0.1x", lambda at: _by_label(at.slider, "Processing time (× baseline)").set_value(0.1)),
        ("3 replications", lambda at: _by_label(at.slider, "Replications").set_value(3)),
        ("max utilisation", lambda at: _by_label(at.slider, "Calibration: target utilisation").set_value(0.95)),
        ("window at start of data", lambda at: (lambda w: w.set_value(w.min))(_by_label(at.date_input, "Arrival window start"))),
        ("run all presets", lambda at: _by_label(at.button, "Run all presets").click()),
        ("window at end of data", lambda at: (lambda w: w.set_value(w.max))(_by_label(at.date_input, "Arrival window start"))),
    ],
    "pages/8_Managerial_Recommendations.py": [
        ("with simulation + prediction", lambda at: (at.checkbox[0].check(), at.checkbox[1].check())),
    ],
    "pages/9_Predictive_Analytics.py": [
        ("train models", lambda at: _by_label(at.button, "Train / evaluate models").click()),
    ],
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", choices=list(DATASETS) + ["both"], default="both")
    ap.add_argument("--scenario", action="append")
    ap.add_argument("--page", action="append")
    ap.add_argument("--quick", action="store_true", help="skip interactions")
    a = ap.parse_args(argv)
    ds = list(DATASETS) if a.dataset == "both" else [a.dataset]
    scen = a.scenario or list(SCENARIOS)
    pages = [p for p in PAGES if not a.page or any(s in p for s in a.page)]
    fails = 0
    for d in ds:
        for s in scen:
            for p in pages:
                acts = None if a.quick else INTERACTIONS.get(p)
                try:
                    probs, secs, at = run_page(p, d, resolve(d, s), actions=acts)
                    note = "; ".join(x[:110] for x in notices(at))[:240]
                except Exception:
                    probs, secs, note = [f"HARNESS: {traceback.format_exc()[-1500:]}"], 0, ""
                status = "OK  " if not probs else "FAIL"
                fails += bool(probs)
                print(f"{status} {d:6} {s:22} {p:40} {secs:6.1f}s  {note}", flush=True)
                for x in probs:
                    print("      " + x.replace("\n", "\n      "), flush=True)
    print(f"\n{fails} failing page runs")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
