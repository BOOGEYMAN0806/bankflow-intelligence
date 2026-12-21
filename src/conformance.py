"""Module 6 — conformance checking against a documented, reviewable reference model.

* The reference model (``assets/reference_model.json``) is a process tree written from the
  documented process description, not mined from the data, and can be edited in the dashboard.
* Fitness: optimal alignments (exact; primary metric).  Token-based replay fitness is also reported but is
  heuristic for models with silent transitions and can vary slightly between runs.
* Precision: PM4Py ETC-style token-based precision.
* Deviations: optimal alignments computed once per distinct variant and weighted by the
  number of cases following that variant (exact, and much faster than per case).
* Deviations are classified as permitted variation / operational deviation / potential
  control concern using reviewable rules.  No regulatory violation is claimed: control
  concerns are items that warrant review.
"""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import pandas as pd

from src import config as C

DEFAULT_MODEL_PATH = C.ASSETS_DIR / "reference_model.json"
OPEN_CATEGORY = "Not assessable (open at extraction)"


def load_reference(path: Path = DEFAULT_MODEL_PATH) -> dict:
    return json.loads(Path(path).read_text())


def model_options(ref: dict | None = None) -> dict[str, str]:
    """Name -> process-tree string for the documented model and reviewed alternatives."""
    ref = ref or load_reference()
    opts = {f"v{ref.get('version', '1.0')} — documented reference": ref["process_tree"]}
    for alt in ref.get("alternative_models", []):
        opts[alt["name"]] = alt["process_tree"]
    return opts


def build_model(tree_string: str):
    from src.pm4py_setup import convert_tree, ensure
    pm4py = ensure()

    tree = pm4py.parse_process_tree(tree_string)
    net, im, fm = convert_tree(tree)
    return tree, net, im, fm


def _pm(df: pd.DataFrame) -> pd.DataFrame:
    return df[[C.CASE, C.ACT, C.TS]].rename(columns={C.CASE: "case:concept:name", C.ACT: "concept:name",
                                                     C.TS: "time:timestamp"}).astype({"case:concept:name": str,
                                                                                      "concept:name": str})


def variant_log(view_events: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One representative case per variant + variant weights."""
    seq = view_events.groupby(C.CASE, sort=False)[C.ACT].agg(tuple)
    counts = seq.value_counts()
    reps = seq.reset_index().drop_duplicates(C.ACT).set_index(C.ACT)[C.CASE]
    w = pd.DataFrame({"sequence": counts.index, "cases": counts.values})
    w["rep_case"] = w["sequence"].map(reps)
    rep_events = view_events[view_events[C.CASE].isin(set(w["rep_case"]))]
    return rep_events, w


def check(view_events: pd.DataFrame, tree_string: str, rules: list[dict] | None = None) -> dict:
    from src.pm4py_setup import convert_tree, ensure
    pm4py = ensure()

    tree, net, im, fm = build_model(tree_string)
    rep_events, weights = variant_log(view_events)
    pm_rep = _pm(rep_events)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # Token-based replay per variant (weighted) -> log fitness
        # Explicit EventLog so result order is guaranteed to match trace order (and case ids).
        elog = pm4py.convert_to_event_log(pm_rep)
        case_order = [str(tr.attributes["concept:name"]) for tr in elog]
        tbr = pm4py.conformance_diagnostics_token_based_replay(elog, net, im, fm)
        aligns = pm4py.conformance_diagnostics_alignments(elog, net, im, fm)
        precision = pm4py.precision_token_based_replay(_pm(view_events), net, im, fm)
    rep_to_w = dict(zip(weights["rep_case"].astype(str), weights["cases"]))
    rows = []
    dev_rows = []
    for cid, t, a in zip(case_order, tbr, aligns):
        n = rep_to_w[cid]
        # 'trace_fit' is taken from the optimal alignment (no log/model moves on visible activities);
        # token-replay's own flag can misreport traces that need silent transitions.
        # PM4Py's token replay fires silent transitions heuristically, in an order that depends on Python's hash
        # seed, so a trace the optimal alignment proves to fit can come back with token fitness < 1 on some runs.
        # A perfectly aligned trace is replayable, so its token-replay fitness is 1 by definition.
        tok = 1.0 if a["fitness"] >= 1.0 - 1e-12 else t["trace_fitness"]
        rows.append({"rep_case": cid, "cases": n, "tbr_trace_fit": bool(t["trace_is_fit"]),
                     "token_fitness": tok, "align_fitness": a["fitness"], "align_cost": a["cost"]})
        for (log_mv, model_mv) in a["alignment"]:
            if log_mv == model_mv:
                continue
            if log_mv != ">>" and model_mv == ">>":
                dev_rows.append({"rep_case": cid, "cases": n, "move": "log", "activity": log_mv})
            elif log_mv == ">>" and model_mv is not None:
                dev_rows.append({"rep_case": cid, "cases": n, "move": "model", "activity": model_mv})
    devs_tmp = pd.DataFrame(dev_rows, columns=["rep_case", "cases", "move", "activity"])
    deviating = set(devs_tmp["rep_case"])
    rows = [dict(r, trace_fit=r["rep_case"] not in deviating) for r in rows]
    per_variant = pd.DataFrame(rows).merge(weights.assign(rep_case=weights["rep_case"].astype(str)), on=["rep_case", "cases"])
    per_variant["variant"] = per_variant["sequence"].map(lambda s: " → ".join(s))
    devs = pd.DataFrame(dev_rows, columns=["rep_case", "cases", "move", "activity"])
    devs = classify(devs, rules or load_reference()["deviation_rules"])
    # Open applications (no outcome yet at extraction) cannot be judged on their missing end: re-label those moves.
    per_variant["is_open"] = per_variant["sequence"].map(lambda s: s[-1] not in C.OUTCOME_ACTIVITIES if len(s) else True)
    open_reps = set(per_variant.loc[per_variant["is_open"], "rep_case"])
    if not devs.empty:
        m = devs["rep_case"].isin(open_reps) & (devs["move"] == "model")
        devs.loc[m, "category"] = OPEN_CATEGORY
        devs.loc[m, "note"] = "Application still open at extraction: the remaining steps have not happened yet (not a deviation)."
        # For an open case every outcome (approve, deny, cancel) completes the model at equal cost, so the optimal
        # alignment names one of them arbitrarily (it depends on PM4Py's internal set order). Report the outcome
        # generically so the table is the same on every run.
        mo = m & devs["activity"].isin(C.OUTCOME_ACTIVITIES)
        devs.loc[mo, "activity"] = "Outcome (not reached yet)"

    total = per_variant["cases"].sum()
    fit_cases = per_variant.loc[per_variant["trace_fit"], "cases"].sum()
    log_fitness = float((per_variant["token_fitness"] * per_variant["cases"]).sum() / total) if total else float("nan")
    align_fitness = float((per_variant["align_fitness"] * per_variant["cases"]).sum() / total) if total else float("nan")
    return {
        "tree": tree, "net": net, "im": im, "fm": fm,
        "per_variant": per_variant.sort_values("cases", ascending=False),
        "deviations": devs,
        "summary": {
            "cases": int(total),
            "variants": int(len(per_variant)),
            "fitting_cases": int(fit_cases),
            "fitting_case_share": float(fit_cases / total) if total else float("nan"),
            "open_cases_not_assessable": int(per_variant.loc[per_variant["is_open"], "cases"].sum()),
            "log_fitness_token_replay": log_fitness,
            "log_fitness_alignments": align_fitness,
            "precision_token_replay": float(precision),
        },
    }


def classify(devs: pd.DataFrame, rules: list[dict]) -> pd.DataFrame:
    if devs.empty:
        return devs.assign(category=pd.Series(dtype=str), note=pd.Series(dtype=str))
    def match(row):
        for r in rules:
            if r["move"] == row["move"] and r["activity"] in (row["activity"], "*"):
                return r["category"], r["note"]
        return "Operational deviation", "Unclassified deviation."
    cat = devs.apply(match, axis=1, result_type="expand")
    devs = devs.copy()
    devs["category"], devs["note"] = cat[0], cat[1]
    return devs


def deviation_summary(devs: pd.DataFrame, total_cases: int) -> pd.DataFrame:
    if devs.empty:
        return pd.DataFrame(columns=["move", "activity", "category", "cases_affected", "share_of_cases", "note"])
    d = devs.drop_duplicates(["rep_case", "move", "activity"])
    t = d.groupby(["move", "activity", "category", "note"])["cases"].sum().rename("cases_affected").reset_index()
    t["share_of_cases"] = t["cases_affected"] / total_cases if total_cases else float("nan")
    t["description"] = t.apply(lambda r: ("Unexpected (log-only) " if r["move"] == "log" else "Missing (model-only) ")
                               + r["activity"], axis=1)
    return t.sort_values("cases_affected", ascending=False)


def category_summary(per_variant: pd.DataFrame, devs: pd.DataFrame) -> pd.DataFrame:
    """Each case gets its most serious category: control concern > operational deviation > conforming."""
    sev = {"Potential control concern": 3, "Operational deviation": 2, OPEN_CATEGORY: 1}
    worst = devs.assign(s=devs["category"].map(sev).fillna(2)).groupby("rep_case")["s"].max() if not devs.empty else pd.Series(dtype=float)
    pv = per_variant.copy()
    pv["s"] = pv["rep_case"].map(worst).fillna(0)
    lab = {0: "Conforming (incl. permitted variations)", 1: OPEN_CATEGORY, 2: "Operational deviation",
           3: "Potential control concern"}
    pv["category"] = pv["s"].map(lab)
    t = pv.groupby("category")["cases"].sum().rename("cases").reset_index()
    t["share"] = t["cases"] / t["cases"].sum()
    return t


def permitted_variation_usage(cases: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """How often each documented permitted variation is used (measured directly from events)."""
    ids = cases[C.CASE]
    ev = events[events[C.CASE].isin(ids)]
    has = ev.groupby([C.CASE, C.ACT]).size().unstack(fill_value=0).reindex(ids, fill_value=0)
    def col(a):
        return has[a] if a in has else pd.Series(0, index=has.index)
    n = len(ids)
    rows = [
        ("Application not submitted online (A_Submitted skipped)", int((col("A_Submitted") == 0).sum())),
        ("Early denial or cancellation before completion", int(((col("A_Complete") == 0) & ((col("A_Denied") + col("A_Cancelled")) > 0)).sum())),
        ("Cancellation after offers without validation", int(((col("A_Complete") > 0) & (col("A_Validating") == 0) & (col("A_Cancelled") > 0)).sum())),
        ("Re-validation loop (A_Validating -> A_Incomplete -> A_Validating ...)", int((col("A_Validating") > 1).sum())),
    ]
    t = pd.DataFrame(rows, columns=["permitted_variation", "cases"])
    t["share"] = t["cases"] / n if n else float("nan")
    return t


def control_checks(cases: pd.DataFrame, events: pd.DataFrame, offers: pd.DataFrame) -> pd.DataFrame:
    """Rule-based checks that warrant REVIEW (not proof of a violation)."""
    ids = set(cases[C.CASE])
    ev = events[events[C.CASE].isin(ids)]
    first = ev.groupby([C.CASE, C.ACT])[C.TS].min().unstack()
    last = ev.groupby([C.CASE, C.ACT])[C.TS].max().unstack()
    ts_dtype = ev[C.TS].dtype  # keep the timezone so absent activities compare cleanly

    def f(a):
        return first[a] if a in first else pd.Series(pd.NaT, index=first.index, dtype=ts_dtype)

    def l(a):
        return last[a] if a in last else pd.Series(pd.NaT, index=last.index, dtype=ts_dtype)
    approved = f("A_Pending").notna()
    rows = []
    r1 = approved & (f("A_Validating").isna() | (f("A_Validating") > f("A_Pending")))
    rows.append(("C1", "Approval without prior document validation", "A_Pending occurs with no earlier A_Validating", int(r1.sum())))
    r2 = approved & (f("O_Accepted").isna())
    rows.append(("C2", "Approval without an accepted offer", "A_Pending without any O_Accepted", int(r2.sum())))
    r3 = approved & l("A_Incomplete").notna() & (l("A_Incomplete") > l("A_Validating"))
    rows.append(("C3", "Approval while file last marked incomplete", "Last A_Incomplete is after last A_Validating", int(r3.sum())))
    if offers is not None and not offers.empty:
        o = offers[offers[C.CASE].isin(ids)]
        acc_without_return = o[(o["offer_status"] == "Accepted") & o["returned_ts"].isna()]
        rows.append(("C4", "Offer accepted without being returned", "O_Accepted for an offer with no O_Returned",
                     int(acc_without_return[C.CASE].nunique())))
        multi_acc = o[o["offer_status"] == "Accepted"].groupby(C.CASE).size()
        rows.append(("C5", "More than one accepted offer per application", "Count of O_Accepted offers > 1",
                     int((multi_acc > 1).sum())))
    multi_out = cases[cases[C.CASE].isin(ids) & (cases["n_outcome_events"].fillna(0) > 1)]
    rows.append(("C6", "More than one final decision event", "Multiple A_Pending/A_Denied/A_Cancelled", int(len(multi_out))))
    t = pd.DataFrame(rows, columns=["check_id", "check", "rule", "cases_flagged"])
    t["share_of_applications"] = t["cases_flagged"] / len(ids) if ids else float("nan")
    t["interpretation"] = "Flag for review — not evidence of a regulatory breach."
    return t
