"""Module 7 — what-if discrete-event simulation (SimPy).

Model (calibrated from the event log; see docs/METHODOLOGY.md §7)
-----------------------------------------------------------------
Arrivals are *trace-driven*: the real application timestamps of a chosen window are
replayed, so every scenario sees exactly the same arrival pattern.

Each application follows the stage structure observed in the application milestones:

  S1  Application completion (internal)      A_Create Application -> A_Complete
        (a small share is denied/cancelled before completion)
  C1  Customer offer turnaround (external)   A_Complete -> A_Validating  (or no return -> cancelled)
  S2  Validation (internal, may repeat)      A_Validating -> A_Incomplete | decision
  C2  Customer document turnaround (ext.)    A_Incomplete -> re-validation | decision

Internal stages consist of a *hold* (hand-off / backlog / off-hours delay, sampled from
observed elapsed time minus processing time) followed by *processing* on a finite
resource pool (queueing emerges here).  Customer stages are pure delays.  Follow-up call
work items (W_Call after offers, W_Call incomplete files) consume back-office capacity in
parallel without blocking the case.

All durations are bootstrapped from the empirical distributions; branching probabilities
are observed frequencies.  Every application has its own random stream seeded by
(replication, application index): common random numbers make scenario comparisons fair.

Simulated results are ESTIMATES under stated assumptions, not guaranteed outcomes.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, replace

import numpy as np
import pandas as pd
import simpy

from src import config as C

H = 3600.0


# ---------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------
@dataclass
class Calibration:
    s1_elapsed_h: np.ndarray
    s1_proc_h: np.ndarray
    early_exit_p: float
    early_exit_h: np.ndarray
    early_exit_denied_share: float
    c1_return_h: np.ndarray
    c1_noreturn_h: np.ndarray
    no_return_p: float
    no_return_denied_share: float
    s2_elapsed_h: np.ndarray
    s2_proc_h: np.ndarray
    incomplete_p: float
    after_val_probs: dict          # approve / deny / cancel after a complete validation
    c2_h: np.ndarray
    after_inc_probs: dict          # revalidate / approve / deny / cancel after an incomplete file
    call_offer_proc_h: np.ndarray
    call_incomplete_proc_h: np.ndarray
    pool_load_h_per_case: dict     # average processing hours per application per pool
    capacities: dict
    target_utilisation: float
    n_cases: int
    notes: list = field(default_factory=list)

    def summary(self) -> pd.DataFrame:
        rows = [
            ("S1 completion elapsed (median h)", np.median(self.s1_elapsed_h)),
            ("S1 completion processing (median h)", np.median(self.s1_proc_h)),
            ("P(decision before completion)", self.early_exit_p),
            ("C1 customer offer turnaround (median h)", np.median(self.c1_return_h)),
            ("P(customer does not return offer)", self.no_return_p),
            ("C1 no-return to cancellation (median h)", np.median(self.c1_noreturn_h)),
            ("S2 validation elapsed (median h)", np.median(self.s2_elapsed_h)),
            ("S2 validation processing (median h)", np.median(self.s2_proc_h)),
            ("P(validation finds file incomplete)", self.incomplete_p),
            ("C2 customer document turnaround (median h)", np.median(self.c2_h)),
            ("P(re-validate | incomplete)", self.after_inc_probs["revalidate"]),
            ("P(approve | incomplete)", self.after_inc_probs["approve"]),
            ("P(approve | validated)", self.after_val_probs["approve"]),
        ]
        for k, v in self.capacities.items():
            rows.append((f"Capacity — {k} (servers)", v))
        return pd.DataFrame(rows, columns=["parameter", "value"])


def calibrate(events: pd.DataFrame, workitems: pd.DataFrame, target_utilisation: float = 0.65) -> Calibration:
    a = events[events[C.ORIGIN] == "Application"][[C.CASE, C.ACT, C.TS]]
    outcomes = set(C.OUTCOME_ACTIVITIES)
    s1, early, early_den, c1r, c1n, nr_den = [], [], [], [], [], []
    s2, inc_flags = [], []
    after_val = {"approve": 0, "deny": 0, "cancel": 0}
    after_inc = {"revalidate": 0, "approve": 0, "deny": 0, "cancel": 0}
    c2 = []
    n_completed = 0
    o_map = {"A_Pending": "approve", "A_Denied": "deny", "A_Cancelled": "cancel"}
    for _, g in a.groupby(C.CASE, sort=False):
        acts = g[C.ACT].tolist()
        ts = g[C.TS].astype("int64").to_numpy() / 1e9 / H
        t0 = ts[0]
        # completion or early exit
        idx_c = next((i for i, x in enumerate(acts) if x == "A_Complete"), None)
        idx_o = next((i for i, x in enumerate(acts) if x in outcomes), None)
        if idx_o is not None and (idx_c is None or idx_o < idx_c):
            early.append(ts[idx_o] - t0)
            early_den.append(acts[idx_o] == "A_Denied")
            continue
        if idx_c is None:
            continue  # open case without completion — not used
        n_completed += 1
        s1.append(ts[idx_c] - t0)
        # after completion: first validation or outcome
        nxt = next((i for i in range(idx_c + 1, len(acts)) if acts[i] == "A_Validating" or acts[i] in outcomes), None)
        if nxt is None:
            continue
        if acts[nxt] in outcomes:
            c1n.append(ts[nxt] - ts[idx_c])
            nr_den.append(acts[nxt] == "A_Denied")
            continue
        c1r.append(ts[nxt] - ts[idx_c])
        i = nxt
        while i is not None and i < len(acts):
            # validation round starting at i
            j = next((k for k in range(i + 1, len(acts)) if acts[k] in ("A_Incomplete", "A_Validating") or acts[k] in outcomes), None)
            if j is None:
                break
            if acts[j] == "A_Validating":  # consecutive validating (rare) — treat as continuation
                i = j
                continue
            s2.append(ts[j] - ts[i])
            if acts[j] in outcomes:
                inc_flags.append(False)
                after_val[o_map[acts[j]]] += 1
                break
            inc_flags.append(True)
            k = next((m for m in range(j + 1, len(acts)) if acts[m] == "A_Validating" or acts[m] in outcomes), None)
            if k is None:
                break
            c2.append(ts[k] - ts[j])
            if acts[k] == "A_Validating":
                after_inc["revalidate"] += 1
                i = k
            else:
                after_inc[o_map[acts[k]]] += 1
                break

    def probs(d):
        tot = sum(d.values())
        return {k: (v / tot if tot else 0.0) for k, v in d.items()}

    w = workitems if workitems is not None else pd.DataFrame(columns=[C.ACT, "processing_h"])
    def proc(act, first_only=False):
        x = w[w[C.ACT] == act]
        if first_only:
            x = x.sort_values("created_ts").groupby(C.CASE).head(1)
        arr = x["processing_h"].to_numpy(dtype=float)
        return arr if len(arr) else np.array([0.0])

    s1p = proc("W_Complete application", first_only=True)
    s2p = proc("W_Validate application")
    cop = proc("W_Call after offers")
    cip = proc("W_Call incomplete files")
    n = int(a[C.CASE].nunique())
    span_h = max((events[C.TS].max() - events[C.TS].min()).total_seconds() / H, 1.0)
    loads = {
        "Intake & offers team": (w[w[C.ACT].isin(["W_Complete application", "W_Handle leads", "W_Call after offers"])]["processing_h"].sum()),
        "Validation team": w[w[C.ACT] == "W_Validate application"]["processing_h"].sum(),
        "Document follow-up team": w[w[C.ACT] == "W_Call incomplete files"]["processing_h"].sum(),
    }
    caps = {k: max(1, int(math.ceil((v / span_h) / target_utilisation))) for k, v in loads.items()}
    notes = [
        f"Calibrated on {n:,} applications spanning {span_h / 24:.0f} days.",
        f"Capacity per pool = ceil(average busy servers / target utilisation {target_utilisation:.0%}); "
        "average busy servers = total observed active processing hours / observed time span.",
        "Processing times are active (system-recorded) work only; hand-off, backlog and off-hours delays are in the hold component.",
    ]
    def nonempty(x, what):
        """A branch never observed in the selection gets a zero-duration placeholder; its probability is 0."""
        arr = np.asarray(x, dtype=float)
        if len(arr):
            return arr
        notes.append(f"No observations for '{what}' in this selection; that path is not simulated.")
        return np.array([0.0])

    return Calibration(
        s1_elapsed_h=nonempty(s1, "intake elapsed time"), s1_proc_h=s1p,
        early_exit_p=len(early) / max(len(early) + n_completed, 1), early_exit_h=np.asarray(early) if early else np.array([0.0]),
        early_exit_denied_share=float(np.mean(early_den)) if early_den else 0.0,
        c1_return_h=nonempty(c1r, "customer returns offer"), c1_noreturn_h=nonempty(c1n, "customer does not return offer"),
        no_return_p=len(c1n) / max(len(c1n) + len(c1r), 1),
        no_return_denied_share=float(np.mean(nr_den)) if nr_den else 0.0,
        s2_elapsed_h=nonempty(s2, "validation elapsed time"), s2_proc_h=s2p,
        incomplete_p=float(np.mean(inc_flags)) if inc_flags else 0.0,
        after_val_probs=probs(after_val), c2_h=np.asarray(c2) if c2 else np.array([0.0]),
        after_inc_probs=probs(after_inc),
        call_offer_proc_h=cop, call_incomplete_proc_h=cip,
        pool_load_h_per_case={k: v / n for k, v in loads.items()},
        capacities=caps, target_utilisation=target_utilisation, n_cases=n, notes=notes,
    )


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Scenario:
    name: str = "Baseline"
    internal_hold_factor: float = 1.0      # A: hand-off/backlog delays inside the bank
    customer_delay_factor: float = 1.0     # A: customer turnaround (e.g. reminders/notifications)
    rework_factor: float = 1.0             # B: multiplier on P(file incomplete)
    capacity_factor: float = 1.0           # C: multiplier on servers per pool
    processing_factor: float = 1.0         # D: multiplier on active processing time (all internal stages)
    validation_automation_share: float = 0.0  # D: share of validation rounds handled straight-through (no hold, no processing)

    def describe(self) -> dict:
        return asdict(self)


PRESETS = {
    "Baseline": Scenario(),
    "A. Reduce waiting time": Scenario("A. Reduce waiting time", internal_hold_factor=0.7, customer_delay_factor=0.85),
    "B. Reduce rework": Scenario("B. Reduce rework", rework_factor=0.6),
    "C. Increase capacity": Scenario("C. Increase capacity", capacity_factor=1.5),
    "D. Workflow automation": Scenario("D. Workflow automation", processing_factor=0.7, validation_automation_share=0.3),
    "E. Combined": Scenario("E. Combined", internal_hold_factor=0.7, customer_delay_factor=0.85, rework_factor=0.6,
                            capacity_factor=1.2, processing_factor=0.7, validation_automation_share=0.3),
}


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
MAX_VALIDATION_ROUNDS = 10


class _Model:
    def __init__(self, cal: Calibration, sc: Scenario, arrivals_h: np.ndarray, rep_seed: int):
        self.cal, self.sc = cal, sc
        self.env = simpy.Environment()
        self.pools = {k: simpy.Resource(self.env, capacity=max(1, int(round(v * sc.capacity_factor))))
                      for k, v in cal.capacities.items()}
        self.busy = {k: 0.0 for k in self.pools}
        self.records = []
        self.arrivals = arrivals_h
        self.rep_seed = rep_seed

    def _work(self, pool, hours, rec):
        hours = max(hours * self.sc.processing_factor, 0.0)
        t_req = self.env.now
        with self.pools[pool].request() as req:
            yield req
            rec["queue_h"] += self.env.now - t_req
            yield self.env.timeout(hours)
            rec["processing_h"] += hours
            self.busy[pool] += hours

    def _background(self, pool, hours):
        dummy = {"queue_h": 0.0, "processing_h": 0.0}
        yield from self._work(pool, hours, dummy)

    def case(self, idx, t_arr):
        cal, sc = self.cal, self.sc
        rng = np.random.default_rng([self.rep_seed, idx])
        u = rng.random(16)  # pre-drawn uniforms for branching -> consistent across scenarios
        pick = lambda arr: float(arr[rng.integers(len(arr))])
        rec = {"idx": idx, "arrival_h": t_arr, "queue_h": 0.0, "processing_h": 0.0, "rework_loops": 0,
               "validation_rounds": 0, "outcome": None}
        # S1
        if u[0] < cal.early_exit_p:
            yield self.env.timeout(pick(cal.early_exit_h) * sc.internal_hold_factor)
            rec["outcome"] = "Denied" if u[1] < cal.early_exit_denied_share else "Cancelled"
            rec["end_h"] = self.env.now
            self.records.append(rec)
            return
        el, p, call_h = pick(cal.s1_elapsed_h), pick(cal.s1_proc_h), pick(cal.call_offer_proc_h)
        c1_ret, c1_no = pick(cal.c1_return_h), pick(cal.c1_noreturn_h)
        yield self.env.timeout(max(el - p, 0.0) * sc.internal_hold_factor)
        yield from self._work("Intake & offers team", p, rec)
        # follow-up call after offers (parallel load)
        self.env.process(self._background("Intake & offers team", call_h))
        # C1
        if u[2] < cal.no_return_p:
            yield self.env.timeout(c1_no)  # timeout-driven cancellation: not scaled
            rec["outcome"] = "Denied" if u[3] < cal.no_return_denied_share else "Cancelled"
            rec["end_h"] = self.env.now
            self.records.append(rec)
            return
        yield self.env.timeout(c1_ret * sc.customer_delay_factor)
        # S2 / C2 loop
        p_inc = min(cal.incomplete_p * sc.rework_factor, 1.0)
        r = 0
        while True:
            r += 1
            rec["validation_rounds"] = r
            ur = rng.random(3)
            # draw every sample of the round up-front so all scenarios consume identical random numbers
            el, p = pick(cal.s2_elapsed_h), pick(cal.s2_proc_h)
            c2_h, call_h = pick(cal.c2_h), pick(cal.call_incomplete_proc_h)
            automated = ur[0] < sc.validation_automation_share
            if not automated:
                yield self.env.timeout(max(el - p, 0.0) * sc.internal_hold_factor)
                yield from self._work("Validation team", p, rec)
            if ur[1] < p_inc and r < MAX_VALIDATION_ROUNDS:
                rec["rework_loops"] += 1
                self.env.process(self._background("Document follow-up team", call_h))
                yield self.env.timeout(c2_h * sc.customer_delay_factor)
                pr = cal.after_inc_probs
                x = ur[2]
                if x < pr["revalidate"]:
                    continue
                x -= pr["revalidate"]
                rec["outcome"] = "Approved" if x < pr["approve"] else ("Denied" if x < pr["approve"] + pr["deny"] else "Cancelled")
                break
            pr = cal.after_val_probs
            x = ur[2]
            rec["outcome"] = "Approved" if x < pr["approve"] else ("Denied" if x < pr["approve"] + pr["deny"] else "Cancelled")
            break
        rec["end_h"] = self.env.now
        self.records.append(rec)

    def source(self):
        t_prev = 0.0
        for i, t in enumerate(self.arrivals):
            yield self.env.timeout(max(t - t_prev, 0.0))
            t_prev = t
            self.env.process(self.case(i, t))

    def run(self):
        self.env.process(self.source())
        self.env.run()
        return pd.DataFrame(self.records)


def arrivals_from_cases(cases: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> np.ndarray:
    s = cases[(cases["start_ts"] >= start) & (cases["start_ts"] < end)]["start_ts"].sort_values()
    if s.empty:
        return np.array([])
    return ((s - s.iloc[0]).dt.total_seconds() / H).to_numpy()


def run_scenario(cal: Calibration, sc: Scenario, arrivals_h: np.ndarray, replications: int = 10, seed: int = 2017
                 ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (per-replication metrics, per-case records of all replications)."""
    if len(arrivals_h) == 0:
        raise ValueError("No arrivals in the selected window.")
    window_h = float(arrivals_h[-1]) if arrivals_h[-1] > 0 else 1.0
    reps, all_recs = [], []
    for r in range(replications):
        m = _Model(cal, sc, arrivals_h, seed + r)
        recs = m.run()
        recs["cycle_h"] = recs["end_h"] - recs["arrival_h"]
        recs["replication"] = r
        horizon = max(recs["end_h"].max(), window_h)
        in_window = recs[recs["end_h"] <= window_h]
        reps.append({
            "replication": r,
            "applications": len(recs),
            "mean_processing_h": recs["processing_h"].mean(),
            "mean_cycle_days": recs["cycle_h"].mean() / 24,
            "median_cycle_days": recs["cycle_h"].median() / 24,
            "p90_cycle_days": recs["cycle_h"].quantile(0.9) / 24,
            "throughput_per_week": len(in_window) / (window_h / 168.0),
            "mean_queue_h": recs["queue_h"].mean(),
            "rework_loops": int(recs["rework_loops"].sum()),
            "rework_cases_share": float((recs["rework_loops"] > 0).mean()),
            "approval_rate": float((recs["outcome"] == "Approved").mean()),
            **{f"util_{k}": m.busy[k] / (m.pools[k].capacity * horizon) for k in m.pools},
        })
        all_recs.append(recs)
    return pd.DataFrame(reps), pd.concat(all_recs, ignore_index=True)


def summarise(reps: pd.DataFrame, label: str) -> pd.DataFrame:
    """Mean and 95% confidence interval (t-distribution) across replications for each metric."""
    from scipy import stats

    rows = []
    n = len(reps)
    tcrit = stats.t.ppf(0.975, n - 1) if n > 1 else float("nan")
    for col in reps.columns:
        if col in ("replication",):
            continue
        x = reps[col].astype(float)
        m, s = x.mean(), x.std(ddof=1) if n > 1 else 0.0
        half = tcrit * s / math.sqrt(n) if n > 1 else float("nan")
        rows.append({"scenario": label, "metric": col, "mean": m, "ci_low": m - half, "ci_high": m + half,
                     "min": x.min(), "max": x.max()})
    return pd.DataFrame(rows)


def compare(base: pd.DataFrame, alt: pd.DataFrame) -> pd.DataFrame:
    """Paired comparison (same arrivals and seeds): mean difference with 95% CI per metric."""
    from scipy import stats

    rows = []
    n = min(len(base), len(alt))
    tcrit = stats.t.ppf(0.975, n - 1) if n > 1 else float("nan")
    for col in base.columns:
        if col in ("replication", "applications"):
            continue
        d = alt[col].astype(float).to_numpy()[:n] - base[col].astype(float).to_numpy()[:n]
        m = d.mean()
        half = tcrit * d.std(ddof=1) / math.sqrt(n) if n > 1 else float("nan")
        b = base[col].mean()
        rows.append({"metric": col, "baseline": b, "scenario": alt[col].mean(), "difference": m,
                     "diff_ci_low": m - half, "diff_ci_high": m + half,
                     "pct_change": (m / b) if b else float("nan")})
    return pd.DataFrame(rows)


def observed_window_metrics(cases: pd.DataFrame, start, end) -> dict:
    c = cases[(cases["start_ts"] >= start) & (cases["start_ts"] < end)]
    closed = c[c["is_closed"]]
    return {"applications": len(c), "median_cycle_days": closed["cycle_time_days"].median(),
            "p90_cycle_days": closed["cycle_time_days"].quantile(0.9),
            "mean_cycle_days": closed["cycle_time_days"].mean(),
            "approval_rate": (closed["outcome"] == "Approved").mean(),
            "rework_cases_share": (c["n_incomplete"] > 0).mean()}
