import pandas as pd
import plotly.express as px
import streamlit as st

from src import config as C
from src import rework as R
from src import ui
from src.preprocessing import view
from src.visuals import RAG_SCALE, fmt_hours, fmt_num, fmt_pct, short

ui.setup_page("Rework Analysis", "Repeated work within applications — distinguishing genuine rework from legitimate repeated interactions")
path, f, d = ui.get_data()
rw = ui.a_rework(path, f)
k, summ, crw, impact = rw["kpis"], rw["summary"], rw["case"], rw["impact"]

ui.note("<b>Not every repetition is an error.</b> Multiple offers per application are a designed feature; repeated "
        "follow-up calls are customer contact effort. Only activities classified as <b>genuine rework</b> (re-validation, "
        "incomplete files, re-opened completion, repeated fraud checks) drive the rework rate. W_ work items are counted "
        "as <i>instances</i>, so suspend/resume cycles of one item are not counted as repetitions. The classification is "
        "reviewable in <code>src/config.py</code> (REPETITION_CLASSES) and shown below.")
st.write("")
ui.cards([
    ("Rework rate", fmt_pct(k["rework_rate"]), f"{fmt_num(k['cases_with_rework'])} applications with genuine rework", "bad"),
    ("Incomplete-file rate", fmt_pct(k["incomplete_rate"]), f"{fmt_num(k['cases_with_incomplete_file'])} applications", "bad"),
    ("Rework per affected application", f"{k['avg_rework_occurrences_per_affected_case']:.1f}", "genuine rework occurrences"),
    ("Multiple offers (legitimate)", fmt_pct(k["multiple_offer_rate"]), f"{fmt_num(k['cases_with_multiple_offers'])} applications — not rework", "good"),
])

tab1, tab2, tab3, tab4 = st.tabs(["Repetition frequency", "Rework heatmap", "Time impact", "Loops & case drill-down"])
cls_col = {"genuine_rework": C.COLORS["red"], "business_interaction": C.COLORS["green"], "follow_up": C.COLORS["amber"],
           "administrative": C.COLORS["grey"], "unclassified": C.COLORS["blue_light"]}
with tab1:
    s = summ[summ["extra_occurrences"] > 0].copy()
    fig = px.bar(s, y="activity", x="extra_occurrences", color="repetition_class", orientation="h",
                 color_discrete_map=cls_col, hover_data=["cases_repeated", "avg_occurrences_when_repeated", "max_per_case"],
                 title="Repeated occurrences beyond the first, by activity and classification")
    fig.update_layout(height=max(380, 28 * len(s)), yaxis=dict(autorange="reversed"), xaxis_title="extra occurrences")
    ui.show_fig(fig, "repetition_frequency")
    ui.table(summ.style.format({"repeat_rate_within_activity": "{:.1%}", "repeat_rate_all_cases": "{:.1%}",
                                    "avg_occurrences_when_repeated": "{:.2f}"}), hide_index=True, use_container_width=True)
    ui.download_csv(summ, "repetition_summary")

with tab2:
    cnt = rw["counts"]
    g = cnt[cnt["repetition_class"] == "genuine_rework"].merge(d["cases"][[C.CASE, "start_month"]], on=C.CASE)
    hm = g.assign(rep=g["occurrences"] > 1).groupby([C.ACT, "start_month"])["rep"].mean().unstack()
    fig = px.imshow(hm, aspect="auto", color_continuous_scale=RAG_SCALE, labels=dict(color="share repeated"),
                    title="Share of applications (containing the activity) where it is repeated — by start month")
    fig.update_layout(height=360)
    ui.show_fig(fig, "rework_heatmap_month")
    dist = cnt[cnt[C.ACT].isin(["A_Validating", "A_Incomplete", "O_Create Offer", "W_Call after offers"])]
    dist = dist.groupby([C.ACT, "occurrences"]).size().rename("applications").reset_index()
    fig = px.bar(dist, x="occurrences", y="applications", facet_col=C.ACT, facet_col_wrap=2,
                 color_discrete_sequence=[C.COLORS["navy"]], title="How many times per application?")
    fig.update_yaxes(matches=None)
    fig.update_layout(height=520)
    ui.show_fig(fig, "repetitions_per_case")

with tab3:
    ui.note("<b>Measured</b>: time inside the incomplete-file loop (A_Incomplete → next step). <b>Association</b>: cycle time "
            "of applications with vs. without rework, compared within the same outcome. Cancelled applications are dominated "
            "by a fixed waiting period, so rework comparisons are most meaningful for approved and denied applications.")
    loops = R.incomplete_loop_time(d["events"])
    if len(loops):
        ui.cards([("Incomplete-file loops", fmt_num(len(loops)), "A_Incomplete occurrences with a next step"),
                  ("Median loop time", fmt_hours(loops["hours"].median()), "customer document turnaround + resubmission"),
                  ("P90 loop time", fmt_hours(loops["hours"].quantile(0.9)), ""),
                  ("Total loop time", f"{loops['hours'].sum() / 24:,.0f} days", "across selected applications")])
        fig = px.histogram(loops, x=loops["hours"] / 24, nbins=60, color="next_activity",
                           title="Time from 'incomplete' to the next step (days)", range_x=[0, 30])
        fig.update_layout(height=340, xaxis_title="days")
        ui.show_fig(fig, "incomplete_loop_time")
    ui.table(impact.style.format({"median_days": "{:.1f}", "mean_days": "{:.1f}", "p90_days": "{:.1f}",
                                      "median_difference_days": "{:+.1f}"}), hide_index=True, use_container_width=True)
    ui.download_csv(impact, "rework_time_impact")
    c = crw[crw["is_closed"]].assign(Rework=lambda x: x["has_rework"].map({True: "With rework", False: "No rework"}))
    fig = px.box(c, x="outcome", y="cycle_time_days", color="Rework", points=False,
                 category_orders={"Rework": ["No rework", "With rework"]},
                 color_discrete_map={"With rework": C.COLORS["red"], "No rework": C.COLORS["blue"]},
                 title="Cycle time with vs. without genuine rework, by outcome")
    fig.update_layout(height=380)
    ui.show_fig(fig, "rework_cycle_box")
    rwh = R.rework_workitem_hours(d["workitems"])
    if not rwh.empty:
        tot = rwh.groupby("is_rework")["processing_h"].sum()
        st.markdown(f"**Active processing on rework work items:** {tot.get(True, 0):,.0f} h of {tot.sum():,.0f} h "
                    f"({fmt_pct(tot.get(True, 0) / tot.sum() if tot.sum() else float('nan'))}) of all recorded work-item processing.")
        ui.table(rwh, hide_index=True, use_container_width=True)

with tab4:
    lp = R.loop_patterns(view(d["events"], "application_offer"), top=15)
    lp["class"] = lp["pattern"].str.split(" ").str[0].map(lambda a: C.REPETITION_CLASSES.get(a, {}).get("class", "unclassified"))
    fig = px.bar(lp, x="occurrences", y="pattern", color="class", color_discrete_map=cls_col, orientation="h",
                 title="Process loops (application + offer level)")
    fig.update_layout(height=480, yaxis=dict(autorange="reversed"))
    ui.show_fig(fig, "process_loops")
    st.markdown("**Case-level repetition analysis**")
    top = crw.sort_values("rework_occurrences", ascending=False)
    ui.table(top.head(200).style.format(precision=1), hide_index=True, use_container_width=True, height=320)
    ui.download_csv(crw, "case_rework")
    cid = st.selectbox("Inspect an application", top[C.CASE].head(200))
    ev = d["events"][(d["events"][C.CASE] == cid) & (d["events"][C.ORIGIN] != "Workflow")][[C.ACT, C.TS, C.RES, C.OFFER]]
    ui.table(ev, hide_index=True, use_container_width=True)

ui.release_memory()
