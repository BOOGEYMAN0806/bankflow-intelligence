import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src import config as C
from src import simulation as S
from src import ui

ui.setup_page("What-if Simulation", "Discrete-event simulation (SimPy) calibrated on the observed log — estimates, not guarantees")
path, f, d = ui.get_data()
t = ui.load_tables(path)
ui.note("⚠ <b>Simulated estimates.</b> Results below come from a model calibrated on historical data. They show the likely "
        "direction and approximate size of effects under the stated assumptions; they are not forecasts or guaranteed outcomes. "
        "Observed historical values are always labelled <b>Observed</b>.", "sim")
st.write("")


@st.cache_resource(show_spinner="Calibrating simulation from the event log…", max_entries=2, ttl=ui.CACHE_TTL)
def calib(path, f, target_util):
    dd = ui.filtered(path, f)
    return S.calibrate(dd["events"], dd["workitems"], target_util)


with st.sidebar:
    st.markdown("#### Simulation settings")
    target_util = st.slider("Calibration: target utilisation", 0.3, 0.95, 0.65, 0.05,
                            help="Servers per pool = average busy servers ÷ this value")
cal = calib(path, f, target_util)
cases = d["cases"]
dmin, dmax = cases["start_ts"].min(), cases["start_ts"].max()
c1, c2, c3 = st.columns(3)
with c1:
    default_start = pd.Timestamp("2016-04-01").date()
    if not dmin.date() <= default_start <= dmax.date():
        default_start = dmin.date()
    w0 = st.date_input("Arrival window start", value=default_start, min_value=dmin.date(), max_value=dmax.date())
with c2:
    weeks = st.slider("Window length (weeks)", 2, 26, 13)
with c3:
    reps = st.slider("Replications", 3, 30, 10, help="Each replication uses a different random seed; scenarios share the same seeds.")
start = pd.Timestamp(w0, tz="UTC")
end = start + pd.Timedelta(weeks=weeks)
arr = S.arrivals_from_cases(cases, start, end)
MIN_ARRIVALS = 20
if len(cases) < MIN_ARRIVALS:
    st.warning(f"This selection contains only {len(cases)} applications; the simulation needs at least {MIN_ARRIVALS}. "
               "Widen the sidebar filters.")
    st.stop()
if len(arr) < MIN_ARRIVALS:
    st.warning(f"Only {len(arr)} applications arrive in the selected window; the simulation needs at least {MIN_ARRIVALS}. "
               "Move the window start earlier or lengthen the window.")
    st.stop()
st.caption(f"Trace-driven arrivals: the {len(arr):,} real application arrivals between {start:%Y-%m-%d} and {end:%Y-%m-%d} "
           "are replayed identically in every scenario.")

st.markdown("#### Scenario parameters")
preset = st.selectbox("Start from preset", list(S.PRESETS)[1:], index=len(S.PRESETS) - 2)
p = S.PRESETS[preset]
cA, cB, cC, cD = st.columns(4)
with cA:
    st.markdown("**A. Waiting time**")
    hold = st.slider("Internal hand-off/backlog delay (× baseline)", 0.2, 1.5, p.internal_hold_factor, 0.05)
    cust = st.slider("Customer turnaround (× baseline)", 0.3, 1.5, p.customer_delay_factor, 0.05)
with cB:
    st.markdown("**B. Rework**")
    rwf = st.slider("Probability of incomplete file (× baseline)", 0.0, 1.5, p.rework_factor, 0.05)
with cC:
    st.markdown("**C. Capacity**")
    capf = st.slider("Staff capacity (× baseline)", 0.5, 3.0, p.capacity_factor, 0.1)
with cD:
    st.markdown("**D. Automation**")
    procf = st.slider("Processing time (× baseline)", 0.1, 1.5, p.processing_factor, 0.05)
    auto = st.slider("Straight-through validation share", 0.0, 1.0, p.validation_automation_share, 0.05)
sc = S.Scenario("Scenario", hold, cust, rwf, capf, procf, auto)


@st.cache_data(show_spinner="Simulating…", max_entries=12, ttl=ui.CACHE_TTL)
def simulate(path, f, target_util, w0, weeks, reps, sc):
    c = calib(path, f, target_util)
    a = S.arrivals_from_cases(ui.filtered(path, f)["cases"], pd.Timestamp(w0, tz="UTC"),
                              pd.Timestamp(w0, tz="UTC") + pd.Timedelta(weeks=weeks))
    reps_df, recs = S.run_scenario(c, sc, a, reps)
    return reps_df, recs[["replication", "cycle_h", "processing_h", "queue_h", "rework_loops", "outcome"]]


base_reps, base_recs = simulate(path, f, target_util, w0, weeks, reps, S.PRESETS["Baseline"])
alt_reps, alt_recs = simulate(path, f, target_util, w0, weeks, reps, sc)
obs = S.observed_window_metrics(cases, start, end)
bsum = S.summarise(base_reps, "Baseline").set_index("metric")

tab1, tab2, tab3, tab4 = st.tabs(["Scenario comparison", "Distributions", "Baseline validation", "Calibration & assumptions"])
with tab1:
    cmp = S.compare(base_reps, alt_reps)
    show = {"median_cycle_days": "Median cycle time (days)", "p90_cycle_days": "P90 cycle time (days)",
            "mean_cycle_days": "Mean cycle time (days)", "mean_processing_h": "Avg processing time (h/application)",
            "mean_queue_h": "Avg queue waiting (h/application)", "throughput_per_week": "Throughput (decisions completed within the arrival window, per week)",
            "rework_loops": "Rework volume (incomplete loops)"} | \
           {c: f"Utilisation — {c[5:]}" for c in base_reps.columns if c.startswith("util_")}
    cm = cmp[cmp["metric"].isin(show)].copy()
    cm["metric"] = cm["metric"].map(show)
    cols = st.columns(4)
    for col, m in zip(cols, ["Median cycle time (days)", "P90 cycle time (days)", "Avg queue waiting (h/application)",
                             "Rework volume (incomplete loops)"]):
        r = cm[cm["metric"] == m].iloc[0]
        good = r["difference"] < 0
        col.markdown(ui.card(f"Simulated · {m}", f"{r['scenario']:,.1f}",
                             f"baseline {r['baseline']:,.1f} · Δ {r['difference']:+,.1f} ({r['pct_change']:+.0%})<br>95% CI of Δ: "
                             f"[{r['diff_ci_low']:+,.1f}, {r['diff_ci_high']:+,.1f}]", "good" if good else "warn"),
                     unsafe_allow_html=True)
    st.write("")
    ui.table(cm.style.format({"baseline": "{:,.2f}", "scenario": "{:,.2f}", "difference": "{:+,.2f}",
                                  "diff_ci_low": "{:+,.2f}", "diff_ci_high": "{:+,.2f}", "pct_change": "{:+.1%}"}),
                 hide_index=True, use_container_width=True)
    ui.download_csv(cm, "simulation_comparison")
    st.caption(f"Paired comparison over {reps} replications with common random numbers (same arrivals, same seeds). "
               "The confidence interval is for the mean difference across replications.")

    st.markdown("#### All preset scenarios (same settings)")
    if st.button("Run all presets"):
        rows = []
        for name, psc in S.PRESETS.items():
            rr, _ = simulate(path, f, target_util, w0, weeks, reps, psc)
            sm = S.summarise(rr, name)
            rows.append(sm)
        allsum = pd.concat(rows)
        st.session_state["sim_all"] = allsum
    if "sim_all" in st.session_state:
        allsum = st.session_state["sim_all"]
        m = allsum[allsum["metric"].isin(["median_cycle_days", "p90_cycle_days"])]
        fig = px.bar(m, x="scenario", y="mean", color="metric", barmode="group",
                     error_y=m["ci_high"] - m["mean"], error_y_minus=m["mean"] - m["ci_low"],
                     color_discrete_map={"median_cycle_days": C.COLORS["navy"], "p90_cycle_days": C.COLORS["red"]},
                     title="Simulated cycle time by scenario (mean across replications, 95% CI)")
        fig.update_layout(height=420, yaxis_title="days")
        ui.show_fig(fig, "simulation_all_scenarios")
        ui.download_csv(allsum, "simulation_all_scenarios")

with tab2:
    a = pd.concat([base_recs.assign(scenario="Baseline (simulated)"), alt_recs.assign(scenario="Scenario (simulated)")])
    a["cycle_days"] = a["cycle_h"] / 24
    fig = px.histogram(a, x="cycle_days", color="scenario", barmode="overlay", nbins=90, opacity=0.6, histnorm="probability",
                       color_discrete_map={"Baseline (simulated)": C.COLORS["navy"], "Scenario (simulated)": C.COLORS["green"]},
                       title="Simulated cycle-time distribution (all replications)")
    fig.update_layout(height=400, xaxis_title="days")
    ui.show_fig(fig, "simulation_distribution")
    rep = pd.concat([base_reps.assign(scenario="Baseline"), alt_reps.assign(scenario="Scenario")])
    fig = px.strip(rep, x="scenario", y="median_cycle_days", color="scenario",
                   title="Median cycle time per replication (spread = simulation uncertainty)")
    fig.update_layout(height=340, showlegend=False)
    ui.show_fig(fig, "simulation_replications")

with tab3:
    v = pd.DataFrame([
        ("Median cycle time (days)", obs["median_cycle_days"], bsum.loc["median_cycle_days", "mean"],
         bsum.loc["median_cycle_days", "ci_low"], bsum.loc["median_cycle_days", "ci_high"]),
        ("P90 cycle time (days)", obs["p90_cycle_days"], bsum.loc["p90_cycle_days", "mean"],
         bsum.loc["p90_cycle_days", "ci_low"], bsum.loc["p90_cycle_days", "ci_high"]),
        ("Mean cycle time (days)", obs["mean_cycle_days"], bsum.loc["mean_cycle_days", "mean"],
         bsum.loc["mean_cycle_days", "ci_low"], bsum.loc["mean_cycle_days", "ci_high"]),
        ("Approval rate", obs["approval_rate"], bsum.loc["approval_rate", "mean"], bsum.loc["approval_rate", "ci_low"],
         bsum.loc["approval_rate", "ci_high"]),
        ("Share of applications with rework", obs["rework_cases_share"], bsum.loc["rework_cases_share", "mean"],
         bsum.loc["rework_cases_share", "ci_low"], bsum.loc["rework_cases_share", "ci_high"]),
    ], columns=["metric", "Observed (historical)", "Simulated baseline", "CI low", "CI high"])
    v["relative_gap"] = v["Simulated baseline"] / v["Observed (historical)"] - 1
    ui.table(v.style.format({"Observed (historical)": "{:.3f}", "Simulated baseline": "{:.3f}", "CI low": "{:.3f}",
                                 "CI high": "{:.3f}", "relative_gap": "{:+.1%}"}), hide_index=True, use_container_width=True)
    ui.download_csv(v, "simulation_validation")
    st.caption("Validation compares the simulated baseline with what actually happened to applications arriving in the same window. "
               "Large gaps mean the scenario results should be read with more caution.")

with tab4:
    ui.table(cal.summary().style.format({"value": "{:,.3f}"}), hide_index=True, use_container_width=True)
    st.markdown("**Assumptions**")
    for n in cal.notes + [
        "Arrivals: real timestamps of the selected window (trace-driven) — identical for every scenario.",
        "Durations are bootstrapped from the empirical distributions; branch probabilities are observed frequencies.",
        "Internal stage time = hold (elapsed − processing, sampled) + processing on a finite resource pool (FIFO queue).",
        "Customer stages are pure delays, scaled only by the 'customer turnaround' factor.",
        "Cancellation after no customer response follows the observed (~30-day) delay and is not changed by any lever.",
        "Resources are available continuously (no shift calendar), so queueing is a lower bound when working hours are restricted.",
        f"Validation rounds are capped at {S.MAX_VALIDATION_ROUNDS} per application.",
        "Each application has its own random stream (common random numbers), so scenario differences reflect the levers, not noise.",
    ]:
        st.markdown(f"- {n}")

ui.release_memory()
