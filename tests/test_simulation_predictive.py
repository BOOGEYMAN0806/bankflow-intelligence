import numpy as np
import pandas as pd
import pytest

from src import simulation as S


@pytest.fixture()
def cal():
    rng = np.random.default_rng(0)
    return S.Calibration(
        s1_elapsed_h=rng.uniform(5, 30, 200), s1_proc_h=rng.uniform(0.05, 0.3, 200),
        early_exit_p=0.01, early_exit_h=np.array([10.0]), early_exit_denied_share=0.5,
        c1_return_h=rng.uniform(24, 300, 200), c1_noreturn_h=np.full(50, 720.0), no_return_p=0.3,
        no_return_denied_share=0.0, s2_elapsed_h=rng.uniform(1, 40, 200), s2_proc_h=rng.uniform(0.05, 0.3, 200),
        incomplete_p=0.5, after_val_probs={"approve": 0.8, "deny": 0.15, "cancel": 0.05},
        c2_h=rng.uniform(5, 100, 200), after_inc_probs={"revalidate": 0.7, "approve": 0.2, "deny": 0.05, "cancel": 0.05},
        call_offer_proc_h=rng.uniform(0.01, 0.1, 100), call_incomplete_proc_h=rng.uniform(0.01, 0.1, 100),
        pool_load_h_per_case={}, capacities={"Intake & offers team": 1, "Validation team": 1, "Document follow-up team": 1},
        target_utilisation=0.65, n_cases=200)


@pytest.fixture()
def arrivals():
    return np.cumsum(np.random.default_rng(1).exponential(2.0, 300))


def test_baseline_is_reproducible(cal, arrivals):
    a, _ = S.run_scenario(cal, S.Scenario(), arrivals, 3, seed=7)
    b, _ = S.run_scenario(cal, S.Scenario(), arrivals, 3, seed=7)
    pd.testing.assert_frame_equal(a, b)


def test_all_cases_finish_and_metrics_valid(cal, arrivals):
    reps, recs = S.run_scenario(cal, S.Scenario(), arrivals, 2)
    assert (reps["applications"] == len(arrivals)).all()
    assert (recs["cycle_h"] >= 0).all() and recs["outcome"].notna().all()
    util = reps[[c for c in reps if c.startswith("util_")]]
    assert ((util >= 0) & (util <= 1)).all().all()


def test_rework_reduction_lowers_rework(cal, arrivals):
    b, _ = S.run_scenario(cal, S.Scenario(), arrivals, 3)
    r, _ = S.run_scenario(cal, S.Scenario(rework_factor=0.0), arrivals, 3)
    assert r["rework_loops"].sum() == 0 < b["rework_loops"].sum()


def test_capacity_increase_does_not_raise_queueing(cal, arrivals):
    b, _ = S.run_scenario(cal, S.Scenario(), arrivals, 3)
    c, _ = S.run_scenario(cal, S.Scenario(capacity_factor=3.0), arrivals, 3)
    assert c["mean_queue_h"].mean() <= b["mean_queue_h"].mean() + 1e-9


def test_common_random_numbers_identity_scenario(cal, arrivals):
    b, _ = S.run_scenario(cal, S.Scenario(), arrivals, 3)
    same, _ = S.run_scenario(cal, S.Scenario(name="copy"), arrivals, 3)
    cmp = S.compare(b, same)
    assert np.allclose(cmp["difference"], 0)


def test_summary_ci(cal, arrivals):
    reps, _ = S.run_scenario(cal, S.Scenario(), arrivals, 4)
    s = S.summarise(reps, "Baseline").set_index("metric")
    assert (s["ci_low"] <= s["mean"]).all() and (s["mean"] <= s["ci_high"]).all()


def test_empty_arrivals_rejected(cal):
    with pytest.raises(ValueError):
        S.run_scenario(cal, S.Scenario(), np.array([]), 1)


def test_calibrate_on_synthetic(tables):
    c = S.calibrate(tables["events"], tables["workitems"])
    assert 0 <= c.incomplete_p <= 1 and 0 <= c.no_return_p <= 1
    assert all(v >= 1 for v in c.capacities.values())


def test_predictive_features_respect_prediction_point(tables):
    from src import predictive as PR

    X = PR.build_dataset(tables["events"], tables["cases"], tables["offers"], tables["events"]["timestamp"].max())
    assert (X["elapsed_to_pred_h"] >= 0).all()
    assert not (PR.LEAKAGE_RISK & set(c for c in X.columns if c not in PR.EXCLUDE))
    # C1's prefix at A_Complete has 2 offers but excludes later events like A_Pending
    c1 = X.set_index("case_id").loc["C1"]
    assert c1["n_O_Create Offer"] == 2
