import math

import numpy as np
import pandas as pd

from src import config as C
from src import conformance as K
from src import performance as P
from src import process_discovery as D
from src import rework as R
from src import variants as V
from src.preprocessing import view


def test_rework_detection_distinguishes_offers(tables):
    counts = R.occurrence_counts(tables["events"], tables["workitems"])
    crw = R.case_rework(tables["cases"], counts).set_index(C.CASE)
    assert bool(crw.loc["C1", "has_rework"])          # incomplete file + re-validation
    assert not bool(crw.loc["C2", "has_rework"])
    # C1's second offer is a business interaction, not rework
    oc = counts[(counts[C.CASE] == "C1") & (counts[C.ACT] == "O_Create Offer")].iloc[0]
    assert oc["repetition_class"] == "business_interaction" and oc["rework_occurrences"] == 0
    k = R.rework_kpis(crw.reset_index())
    assert math.isclose(k["rework_rate"], 0.25)
    assert k["cases_with_multiple_offers"] == 1


def test_incomplete_loop_time(tables):
    loops = R.incomplete_loop_time(tables["events"])
    assert len(loops) == 1 and math.isclose(loops["hours"].iloc[0], 49.0, abs_tol=1e-6)


def test_variants(tables):
    vt, cv = V.variant_table(view(tables["events"], "application"), tables["cases"])
    assert vt["cases"].sum() == 4
    assert math.isclose(vt["pct_cases"].sum(), 1.0)
    assert vt["cum_pct_cases"].iloc[-1] == 1.0
    c1 = cv.set_index(C.CASE).loc["C1"]
    assert c1["repetitions"] == 1  # A_Validating twice
    collapsed, _ = V.variant_table(view(tables["events"], "application"), tables["cases"], collapse_repeats=True)
    assert collapsed["cases"].sum() == 4
    cov = V.variant_coverage(vt)
    assert cov["total_variants"] == len(vt)


def test_transitions_and_bottlenecks(tables):
    tr = P.transitions(view(tables["events"], "application"))
    row = tr[(tr["source"] == "A_Incomplete") & (tr["target"] == "A_Validating")].iloc[0]
    assert row["frequency"] == 1 and math.isclose(row["median_h"], 49.0, abs_tol=1e-6)
    bn = P.rank_bottlenecks(tr, n_cases=4, min_frequency=1)
    assert bn["total_days"].is_monotonic_decreasing
    assert math.isclose(bn["share_of_waiting"].sum(), 1.0)


def test_case_time_composition(tables):
    comp = P.case_time_composition(tables["cases"], tables["workitems"])
    assert (comp["waiting_h"] >= 0).all()
    assert (comp["processing_h"] <= comp["elapsed_h"]).all()


def test_dfg_and_dot_export(tables):
    dfg = D.discover_dfg(view(tables["events"], "application"))
    assert dfg.start.to_dict() == {"A_Create Application": 4}
    dot = D.dfg_to_dot(dfg)
    assert dot.startswith("digraph") and "A_Create Application" in dot


def test_inductive_miner_and_exports(tables):
    tree, net, im, fm = D.discover_inductive(view(tables["events"], "application"), 0.0)
    assert len(net.transitions) > 0
    assert D.export_pnml(net, im, fm).startswith(b"<?xml")
    assert len(D.export_ptml(tree)) > 0


def test_conformance_reference_model(tables):
    ref = K.load_reference()
    r = K.check(view(tables["events"], "application"), ref["process_tree"])
    s = r["summary"]
    assert s["cases"] == 4
    assert 0 <= s["log_fitness_alignments"] <= 1 and 0 <= s["precision_token_replay"] <= 1
    pv = r["per_variant"].set_index("rep_case")
    assert bool(pv.loc["C1", "trace_fit"])      # validating -> incomplete -> validating -> pending is permitted
    assert not bool(pv.loc["C3", "trace_fit"])  # open case: outcome missing


def test_control_checks_are_flags(tables):
    cc = K.control_checks(tables["cases"], tables["events"], tables["offers"])
    assert (cc["cases_flagged"] >= 0).all()
    assert cc.set_index("check_id").loc["C1", "cases_flagged"] == 0


def test_handoffs_exclude_system_user(tables):
    h = P.handoffs(tables["events"]).set_index(C.CASE)
    assert h.loc["C2", "handoffs"] == 0  # all human events by User_2


def test_open_cases_not_counted_as_deviations(tables):
    ref = K.load_reference()
    r = K.check(view(tables["events"], "application"), ref["process_tree"])
    assert r["summary"]["open_cases_not_assessable"] == 1
    cat = K.category_summary(r["per_variant"], r["deviations"]).set_index("category")
    assert cat.loc[K.OPEN_CATEGORY, "cases"] == 1
    assert "Operational deviation" not in cat.index or cat.loc["Operational deviation", "cases"] == 0


def test_lever_text_lists_only_changed_levers():
    from src.deliverables import lever_text
    from src.simulation import PRESETS
    assert lever_text(PRESETS["Baseline"].describe()) == "no change"
    t = lever_text(PRESETS["C. Increase capacity"].describe())
    assert t == "capacity ×1.5"


def test_control_checks_when_activity_absent_from_selection():
    """Regression: a selection with no A_Validating events (e.g. denied-only) must not raise a tz comparison error."""
    import pandas as pd
    from src import conformance as CF
    from src import config as C
    ts = pd.to_datetime(["2016-01-01 10:00", "2016-01-02 10:00"], utc=True)
    events = pd.DataFrame({C.CASE: ["a", "a"], C.ACT: ["A_Create Application", "A_Pending"], C.TS: ts})
    cases = pd.DataFrame({C.CASE: ["a"], "n_outcome_events": [1]})
    t = CF.control_checks(cases, events, pd.DataFrame())
    assert t.set_index("check_id").loc["C1", "cases_flagged"] == 1


def test_calibration_handles_branch_never_observed(tables):
    """Regression: a selection where no customer ever fails to return an offer (e.g. approved-only) must still simulate."""
    import numpy as np
    from src import simulation as S
    from src import config as C
    approved = set(tables["cases"].loc[tables["cases"]["outcome"] == "Approved", C.CASE])
    ev = tables["events"][tables["events"][C.CASE].isin(approved)]
    wi = tables["workitems"][tables["workitems"][C.CASE].isin(approved)]
    cal = S.calibrate(ev, wi)
    assert len(cal.c1_noreturn_h) >= 1
    reps, _ = S.run_scenario(cal, S.PRESETS["Baseline"], np.array([0.0, 5.0, 10.0]), replications=2)
    assert len(reps) == 2


def test_conformance_is_identical_across_processes():
    """PM4Py iterates sets of places/transitions hashed by memory address; src.pm4py_setup makes the order
    stable. Run the check in fresh interpreters with different hash seeds and require identical results."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    if not (root / "data" / "sample" / "events.parquet").exists():
        import pytest
        pytest.skip("sample data not present")
    code = (
        "import hashlib, pandas as pd\n"
        "from src import conformance as K\n"
        "from src.preprocessing import view\n"
        "ev = pd.read_parquet('data/sample/events.parquet')\n"
        "ev = ev[ev['case_id'].isin(ev['case_id'].drop_duplicates().head(600))]\n"
        "tree = list(K.model_options(K.load_reference()).values())[0]\n"
        "r = K.check(view(ev), tree)\n"
        "pv = r['per_variant'].sort_values('rep_case').round(9).to_csv(index=False)\n"
        "dv = r['deviations'].sort_values(['rep_case', 'move', 'activity']).to_csv(index=False)\n"
        "print(hashlib.md5((pv + dv + repr(sorted(r['summary'].items()))).encode()).hexdigest())\n"
    )
    outs = set()
    for seed in ("0", "1", "2"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        res = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True,
                             timeout=300)
        assert res.returncode == 0, res.stderr[-2000:]
        outs.add(res.stdout.strip().splitlines()[-1])
    assert len(outs) == 1, outs
