"""Module 8 — application-delay prediction (optional, advanced).

Prediction point: the moment the application reaches **A_Complete** (offers have been
prepared and sent; the bank now waits for the customer).  At that moment we predict
whether the application's total decision cycle time will exceed a threshold T.

* T = 75th percentile of decision cycle time among TRAINING applications (so the test set
  does not influence the target definition).
* Features use only events with timestamp <= the prediction point (prefix encoding) plus
  case attributes known at application time and system-wide workload at that moment.
* Chronological split on the prediction-point timestamp (first 70% train, last 30% test).
* Right-censoring: open applications are labelled positive only if they had already
  exceeded T at extraction; otherwise their label is unknown and they are excluded.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src import config as C

H = 3600.0


@dataclass
class PredictionResult:
    threshold_days: float
    n_train: int
    n_test: int
    positive_rate_train: float
    positive_rate_test: float
    split_time: str
    metrics: pd.DataFrame
    calibration: pd.DataFrame
    roc: pd.DataFrame
    importance: pd.DataFrame
    features: list
    test_predictions: pd.DataFrame
    notes: list = field(default_factory=list)


def build_dataset(events: pd.DataFrame, cases: pd.DataFrame, offers: pd.DataFrame, extraction_end) -> pd.DataFrame:
    pp = events[events[C.ACT] == "A_Complete"].groupby(C.CASE)[C.TS].min().rename("pred_ts")
    ev = events.merge(pp, left_on=C.CASE, right_index=True)
    prefix = ev[ev[C.TS] <= ev["pred_ts"]]
    g = prefix.groupby(C.CASE)
    X = pd.DataFrame({"pred_ts": pp})
    X["events_so_far"] = g.size()
    X["distinct_activities_so_far"] = g[C.ACT].nunique()
    counts = prefix[prefix[C.ORIGIN] != "Workflow"].groupby([C.CASE, C.ACT]).size().unstack(fill_value=0)
    for a in ["A_Submitted", "O_Create Offer", "O_Sent (mail and online)", "O_Sent (online only)"]:
        X[f"n_{a}"] = counts[a] if a in counts else 0
    wl = prefix[(prefix[C.ORIGIN] == "Workflow") & (prefix[C.LIFE] == "start")].groupby([C.CASE, C.ACT]).size().unstack(fill_value=0)
    for a in ["W_Complete application", "W_Handle leads", "W_Assess potential fraud"]:
        X[f"sessions_{a}"] = wl[a] if a in wl else 0
    X["distinct_resources_so_far"] = g[C.RES].nunique()
    c = cases.set_index(C.CASE)
    X = X.join(c[["start_ts", "application_type", "loan_goal", "requested_amount", "outcome", "outcome_ts",
                  "cycle_time_days", "is_closed"]])
    X["elapsed_to_pred_h"] = (X["pred_ts"] - X["start_ts"]).dt.total_seconds() / H
    X["start_weekday"] = X["start_ts"].dt.tz_convert("Europe/Amsterdam").dt.weekday
    X["start_hour"] = X["start_ts"].dt.tz_convert("Europe/Amsterdam").dt.hour
    # first-offer attributes (offer created before prediction point)
    o = offers[offers["created_ts"].notna()].merge(pp, left_on=C.CASE, right_index=True)
    o = o[o["created_ts"] <= o["pred_ts"]].sort_values("created_ts").groupby(C.CASE).head(1).set_index(C.CASE)
    for col in ["offered_amount", "monthly_cost", "number_of_terms", "first_withdrawal_amount", "credit_score"]:
        if col in o:
            X[f"offer1_{col}"] = o[col]
    for col in ["offer_selected_flag", "offer_accepted_flag"]:
        if col in o:
            X[f"offer1_{col}"] = o[col].astype("float")
    X["offer1_online_only"] = (o["sent_channel"] == "online only").astype(float) if "sent_channel" in o else np.nan
    # workload: open applications in the system at prediction time
    starts = np.sort(cases["start_ts"].astype("int64").to_numpy())
    ends = np.sort(cases.loc[cases["is_closed"], "outcome_ts"].astype("int64").to_numpy())
    t = X["pred_ts"].astype("int64").to_numpy()
    X["open_applications_at_pred"] = np.searchsorted(starts, t, side="right") - np.searchsorted(ends, t, side="right")
    X["extraction_end"] = extraction_end
    return X.reset_index()


CATEGORICAL = ["application_type", "loan_goal"]
# 'Selected'/'Accepted' are stored on the O_Create Offer event but describe the customer's later choice;
# they may be written retrospectively, so they are excluded as a leakage precaution.
# Verified on the data: CreditScore > 0 occurs on 15,256 accepted offers and only 4 others, and every
# accepted offer has Selected=True -> these attributes encode the later outcome (leakage).
LEAKAGE_RISK = {"offer1_offer_selected_flag", "offer1_offer_accepted_flag", "offer1_credit_score"}
EXCLUDE = LEAKAGE_RISK | {C.CASE, "pred_ts", "start_ts", "outcome", "outcome_ts", "cycle_time_days", "is_closed", "extraction_end",
           "label", "label_known"}


def label(X: pd.DataFrame, threshold_days: float) -> pd.DataFrame:
    X = X.copy()
    observed_until = (X["extraction_end"] - X["start_ts"]).dt.total_seconds() / 86400
    X["label"] = np.where(X["is_closed"], X["cycle_time_days"] > threshold_days, observed_until > threshold_days)
    X["label_known"] = X["is_closed"] | (observed_until > threshold_days)
    return X


def train_and_evaluate(X: pd.DataFrame, train_share: float = 0.7, threshold_quantile: float = 0.75,
                       random_state: int = 42) -> PredictionResult:
    from sklearn.calibration import calibration_curve
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.inspection import permutation_importance
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import (brier_score_loss, f1_score, precision_score, recall_score, roc_auc_score, roc_curve)
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    X = X.sort_values("pred_ts").reset_index(drop=True)
    cut = X["pred_ts"].quantile(train_share)
    train_all = X[X["pred_ts"] <= cut]
    thr = float(train_all.loc[train_all["is_closed"], "cycle_time_days"].quantile(threshold_quantile))
    X = label(X, thr)
    X = X[X["label_known"]]
    train, test = X[X["pred_ts"] <= cut], X[X["pred_ts"] > cut]
    # Training labels must be observable before the cut: drop training cases decided after the split time
    # (their outcome would not yet be known when the model is trained) — prevents temporal leakage.
    train = train[(train["outcome_ts"].notna()) & (train["outcome_ts"] <= cut)]
    feats = [c for c in X.columns if c not in EXCLUDE]
    num = [c for c in feats if c not in CATEGORICAL]
    pre_lin = ColumnTransformer([
        ("num", Pipeline([("imp", SimpleImputer(strategy="median", add_indicator=True)), ("sc", StandardScaler())]), num),
        ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL)])
    pre_tree = ColumnTransformer([
        ("num", SimpleImputer(strategy="median", add_indicator=True), num),
        ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL)])
    models = {
        "Logistic Regression": Pipeline([("pre", pre_lin), ("m", LogisticRegression(max_iter=2000, class_weight="balanced"))]),
        "Random Forest": Pipeline([("pre", pre_tree), ("m", RandomForestClassifier(n_estimators=300, min_samples_leaf=5,
                                                                                    class_weight="balanced", n_jobs=-1,
                                                                                    random_state=random_state))]),
        "Gradient Boosting": Pipeline([("pre", pre_tree), ("m", HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, class_weight="balanced", random_state=random_state))]),
    }
    ytr, yte = train["label"].astype(int), test["label"].astype(int)
    rows, cal_rows, roc_rows = [], [], []
    preds = test[[C.CASE, "pred_ts", "label", "cycle_time_days", "outcome"]].copy()
    fitted = {}
    for name, m in models.items():
        m.fit(train[feats], ytr)
        p = m.predict_proba(test[feats])[:, 1]
        yhat = (p >= 0.5).astype(int)
        fitted[name] = m
        preds[f"p_{name}"] = p
        rows.append({"model": name, "precision": precision_score(yte, yhat, zero_division=0),
                     "recall": recall_score(yte, yhat, zero_division=0), "f1": f1_score(yte, yhat, zero_division=0),
                     "roc_auc": roc_auc_score(yte, p) if yte.nunique() > 1 else np.nan,
                     "brier": brier_score_loss(yte, p)})
        fp, tp = calibration_curve(yte, p, n_bins=10, strategy="quantile")
        cal_rows.append(pd.DataFrame({"model": name, "mean_predicted": tp, "observed_rate": fp}))
        fpr, tpr, _ = roc_curve(yte, p)
        roc_rows.append(pd.DataFrame({"model": name, "fpr": fpr, "tpr": tpr}))
    # naive baseline: predict positive rate of train
    base_p = np.full(len(yte), ytr.mean())
    rows.append({"model": "Naive baseline (train positive rate)", "precision": np.nan, "recall": 0.0, "f1": 0.0,
                 "roc_auc": 0.5, "brier": brier_score_loss(yte, base_p)})
    metrics = pd.DataFrame(rows)
    best = metrics.dropna(subset=["roc_auc"]).iloc[:-1].sort_values("roc_auc", ascending=False).iloc[0]["model"]
    sub = test.sample(n=min(4000, len(test)), random_state=random_state)
    pi = permutation_importance(fitted[best], sub[feats], sub["label"].astype(int), n_repeats=5,
                                random_state=random_state, scoring="roc_auc", n_jobs=-1)
    imp = pd.DataFrame({"feature": feats, "importance": pi.importances_mean, "std": pi.importances_std}) \
        .sort_values("importance", ascending=False)
    imp["model"] = best
    return PredictionResult(
        threshold_days=thr, n_train=len(train), n_test=len(test),
        positive_rate_train=float(ytr.mean()), positive_rate_test=float(yte.mean()), split_time=str(cut),
        metrics=metrics, calibration=pd.concat(cal_rows), roc=pd.concat(roc_rows), importance=imp,
        features=feats, test_predictions=preds,
        notes=[f"Threshold T = P{int(threshold_quantile*100)} of training cycle time = {thr:.1f} days.",
               f"Chronological split at {pd.Timestamp(cut):%Y-%m-%d %H:%M} UTC: train {len(train):,} / test {len(test):,} applications.",
               "Training applications whose outcome was not yet known at the split time were dropped (no temporal leakage).",
               "Offer attributes 'Selected', 'Accepted' and 'CreditScore' excluded: on this data they encode the later offer outcome (verified leakage).",
               f"Permutation importance computed on the best model by ROC-AUC ({best}) using up to 4,000 test cases."])
